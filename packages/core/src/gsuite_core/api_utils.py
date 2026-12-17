"""Executing Google API requests: retries, error mapping, pagination, timeouts.

Every client call goes through `execute()` (one request) or `paginate()`
(a list endpoint). Retrying happens per request, so a rate limit on the
twentieth call of a listing retries that call, not the whole listing.
"""

import json
import logging
import math
import random
import time
from collections.abc import Callable, Iterator
from functools import wraps
from http import HTTPStatus
from typing import Any, TypeVar

import google_auth_httplib2
import httplib2
from googleapiclient.errors import HttpError

from gsuite_core.exceptions import (
    APIError,
    GSuiteError,
    InsufficientScopeError,
    NotFoundError,
    PermissionDeniedError,
    PreconditionFailedError,
    QuotaExceededError,
    RateLimitError,
    SyncTokenExpiredError,
)
from gsuite_core.rate_limit import get_rate_limiter

logger = logging.getLogger(__name__)

T = TypeVar("T")

# Google reports per-user/per-project throttling as 403 with these reasons
RATE_LIMIT_REASONS = frozenset({"rateLimitExceeded", "userRateLimitExceeded"})
QUOTA_REASONS = frozenset({"quotaExceeded", "dailyLimitExceeded"})
# A 403 a new login with more scopes fixes (classic reason / newer ErrorInfo reason)
SCOPE_REASONS = frozenset({"insufficientPermissions", "ACCESS_TOKEN_SCOPE_INSUFFICIENT"})
# An incremental sync must start over: People API (400) and Calendar (410)
SYNC_EXPIRED_REASONS = frozenset({"EXPIRED_SYNC_TOKEN", "fullSyncRequired"})
# A write refused because the resource changed (stale etag): Drive and
# Calendar answer 412 conditionNotMet, the People API 400 FAILED_PRECONDITION
PRECONDITION_REASONS = frozenset({"conditionNotMet", "failedPrecondition"})
PRECONDITION_RPC_STATUS = "FAILED_PRECONDITION"
RETRYABLE_STATUSES = frozenset({500, 502, 503, 504})
# Safe to repeat if the first attempt may have reached the server
IDEMPOTENT_METHODS = frozenset({"GET", "HEAD", "PUT", "DELETE", "OPTIONS"})

MAX_BACKOFF = 32.0
MAX_RETRY_AFTER = 60.0
# Google error bodies are a few hundred bytes; anything far larger is not one
MAX_ERROR_BODY = 64 * 1024


# ---- Status-based policy, shared by the sync (googleapiclient) and async (httpx) paths ----


def parse_error_body(body: bytes | str | None) -> Any:
    """Decode a JSON error body; ``None`` if it is not one. Never raises.

    The body comes from the server (or a proxy in between), so it may be
    anything: oversized, invalid UTF-8, or nested deep enough to exhaust the
    JSON decoder's recursion limit.
    """
    if not body or len(body) > MAX_ERROR_BODY:
        return None
    try:
        return json.loads(body)
    except (ValueError, TypeError, RecursionError):
        return None


def reason_from_body(body: bytes | str | None) -> str | None:
    """The ``reason`` of a Google error body, if any.

    The first entry of ``errors`` (the classic format), or else of ``details``
    (the newer ``google.rpc.ErrorInfo``, e.g. People API errors).
    """
    try:
        error = parse_error_body(body)["error"]
    except (KeyError, TypeError):
        return None
    for key in ("errors", "details"):
        try:
            reason = next(e["reason"] for e in error[key] if isinstance(e, dict) and "reason" in e)
        except (KeyError, TypeError, StopIteration):
            continue
        return str(reason)
    return None


def rpc_status_from_body(body: bytes | str | None) -> str | None:
    """The ``status`` of a Google error body ("FAILED_PRECONDITION", ...), if any.

    Newer APIs (the People API) say what went wrong only there, with no
    ``reason``.
    """
    try:
        status = parse_error_body(body)["error"]["status"]
    except (KeyError, TypeError):
        return None
    return status if isinstance(status, str) else None


def parse_retry_after(value: Any) -> int | None:
    """Seconds from a Retry-After header (the HTTP-date form falls back to backoff).

    ``None`` for anything that is not a finite, non-negative number of seconds.
    """
    if value is None:
        return None
    try:
        # int() raises ValueError for nan, OverflowError for +-inf
        seconds = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return seconds if seconds >= 0 else None


def is_rate_limited(status: int, reason: str | None) -> bool:
    """Google throttling: 429, or 403 with a rate-limit reason."""
    return status == HTTPStatus.TOO_MANY_REQUESTS or (
        status == HTTPStatus.FORBIDDEN and reason in RATE_LIMIT_REASONS
    )


def should_retry_status(
    status: int | None, reason: str | None, method: str, retry_on_rate_limit: bool
) -> bool:
    """Retry decision for an HTTP status (``None`` = network failure, no response)."""
    if status is not None and is_rate_limited(status, reason):
        return retry_on_rate_limit
    if status is None:
        # The request may or may not have been applied
        return method in IDEMPOTENT_METHODS
    return status in RETRYABLE_STATUSES and method in IDEMPOTENT_METHODS


def error_for_status(
    status: int,
    reason: str | None,
    message: str,
    service: str,
    resource_type: str = "resource",
    resource_id: str = "unknown",
    retry_after: int | None = None,
    cause: Exception | None = None,
    rpc_status: str | None = None,
) -> APIError:
    """The GSuiteError subclass for a failed Google API response.

    ``rpc_status`` is the error body's ``status`` (``rpc_status_from_body``).
    """
    if reason in SYNC_EXPIRED_REASONS or status == HTTPStatus.GONE:
        return SyncTokenExpiredError(service)
    if status == HTTPStatus.NOT_FOUND:
        return NotFoundError(service, resource_type, resource_id)
    if is_rate_limited(status, reason):
        return RateLimitError(service, retry_after)
    if status == HTTPStatus.FORBIDDEN:
        return _forbidden(reason, message, service)
    if (
        status == HTTPStatus.PRECONDITION_FAILED
        or reason in PRECONDITION_REASONS
        or rpc_status == PRECONDITION_RPC_STATUS
    ):
        return PreconditionFailedError(message, service, status, cause=cause)
    return APIError(message, service, status, cause=cause)


def _forbidden(reason: str | None, message: str, service: str) -> APIError:
    """A 403 that is not a rate limit: API quota, missing scope, or no permission."""
    # Match API quota by reason; the message is only a fallback when Google
    # sent none. "storageQuotaExceeded" (the user's Drive is full) is not an
    # API quota and must not look retryable later.
    if reason in QUOTA_REASONS or (reason is None and "quota" in message.lower()):
        return QuotaExceededError(service)
    if reason in SCOPE_REASONS:
        return InsufficientScopeError(service)
    return PermissionDeniedError(service, "operation")


# ---- googleapiclient HttpError wrappers ----


def _error_reason(error: HttpError) -> str | None:
    """The `reason` of the first error in a Google error body, if any."""
    return reason_from_body(getattr(error, "content", b"") or b"")


def _retry_after(error: HttpError) -> int | None:
    return parse_retry_after(error.resp.get("retry-after"))


def _is_rate_limit(error: HttpError) -> bool:
    return is_rate_limited(error.resp.status, _error_reason(error))


def map_http_error(
    error: HttpError,
    service: str,
    resource_type: str = "resource",
    resource_id: str = "unknown",
) -> APIError:
    """Map Google API HttpError to domain exception.

    Args:
        error: The HttpError from Google API
        service: Service name (gmail, calendar, drive, sheets)
        resource_type: Type of resource for NotFoundError
        resource_id: ID of the resource for NotFoundError

    Returns:
        Appropriate GSuiteError subclass
    """
    return error_for_status(
        error.resp.status,
        _error_reason(error),
        str(error),
        service,
        resource_type,
        resource_id,
        retry_after=_retry_after(error),
        cause=error,
        rpc_status=rpc_status_from_body(getattr(error, "content", b"") or b""),
    )


def _backoff(attempt: int, base: float, retry_after: int | None = None) -> float:
    """Seconds to wait before retry number `attempt` (0-based).

    Full jitter (random between 0 and base * 2^attempt, capped) spreads out
    clients that failed together. A server-sent Retry-After wins, capped so a
    bad header can't park a request for an hour.
    """
    if retry_after is not None and not math.isnan(retry_after):
        # Clamp to [0, cap]: a negative or absurd value must not reach time.sleep
        return float(min(max(retry_after, 0), MAX_RETRY_AFTER))
    # Backoff jitter, not security-sensitive.
    return random.uniform(0, min(MAX_BACKOFF, base * 2**attempt))  # noqa: S311


def _should_retry(error: Exception, method: str, retry_on_rate_limit: bool) -> bool:
    if isinstance(error, HttpError):
        return should_retry_status(
            error.resp.status, _error_reason(error), method, retry_on_rate_limit
        )
    return should_retry_status(None, None, method, retry_on_rate_limit)


def execute(
    request: Any,
    service: str,
    resource_type: str = "resource",
    resource_id: str = "unknown",
) -> Any:
    """Execute a googleapiclient request with retries and mapped errors.

    Retries rate limits (429, or 403 rateLimitExceeded) on any method, and
    server errors (5xx) and network failures only on idempotent methods: a
    POST that timed out may already have sent the email.

    Raises:
        GSuiteError subclass for HTTP errors; the original network error
        once retries are exhausted.
    """
    from gsuite_core.config import get_settings

    settings = get_settings()
    method = str(getattr(request, "method", "GET")).upper()

    limiter = get_rate_limiter()

    for attempt in range(settings.max_retries + 1):
        if limiter is not None:
            limiter.acquire()
        try:
            return request.execute()
        except (HttpError, TimeoutError, ConnectionError) as error:
            last_attempt = attempt == settings.max_retries
            if last_attempt or not _should_retry(error, method, settings.retry_on_rate_limit):
                if isinstance(error, HttpError):
                    raise map_http_error(error, service, resource_type, resource_id) from error
                raise

            retry_after = _retry_after(error) if isinstance(error, HttpError) else None
            wait = _backoff(attempt, settings.retry_delay, retry_after)
            logger.warning(
                "%s: %s, retrying in %.1fs (attempt %d/%d)",
                service,
                f"HTTP {error.resp.status}"
                if isinstance(error, HttpError)
                else type(error).__name__,
                wait,
                attempt + 1,
                settings.max_retries,
            )
            time.sleep(wait)

    raise AssertionError("unreachable")  # the loop always returns or raises


def execute_batch(
    service_obj: Any,
    requests: list[Any],
    service: str,
    resource_type: str = "resource",
    batch_size: int = 50,
) -> list[Any]:
    """Run many read requests as HTTP batches (one round trip per `batch_size`).

    Only for idempotent requests (gets): items that fail with a rate limit
    or a 5xx are retried one by one through execute(), with backoff.

    Args:
        service_obj: The googleapiclient service the requests belong to
        requests: Request objects (not executed)
        batch_size: Items per batch; Gmail recommends at most 50

    Returns:
        One entry per request, in order: the response, or the GSuiteError
        it failed with (the caller decides, e.g. skipping NotFoundError).
    """
    from gsuite_core.config import get_settings

    retry_on_rate_limit = get_settings().retry_on_rate_limit
    results: list[Any] = [None] * len(requests)
    retry: list[int] = []

    for start in range(0, len(requests), batch_size):
        chunk = range(start, min(start + batch_size, len(requests)))

        def callback(request_id: str, response: Any, exception: Exception | None) -> None:
            index = int(request_id)
            if exception is None:
                results[index] = response
            elif isinstance(exception, HttpError) and _should_retry(
                exception, "GET", retry_on_rate_limit
            ):
                retry.append(index)
            elif isinstance(exception, HttpError):
                results[index] = map_http_error(exception, service, resource_type)
            else:
                results[index] = exception

        batch = service_obj.new_batch_http_request(callback=callback)
        for index in chunk:
            batch.add(requests[index], request_id=str(index))
        # The batch envelope itself (auth, network) is retried like a GET
        execute(batch, service, resource_type)

    for index in retry:
        try:
            results[index] = execute(requests[index], service, resource_type)
        except GSuiteError as error:
            results[index] = error

    return results


def paginate(
    list_method: Callable[..., Any],
    items_key: str,
    service: str,
    max_items: int | None = None,
    page_size_param: str | None = "maxResults",
    max_page_size: int = 100,
    resource_type: str = "resource",
    resource_id: str = "unknown",
    **params: Any,
) -> Iterator[dict[str, Any]]:
    """Yield items from a list endpoint, following nextPageToken.

    Args:
        list_method: The bound list method, e.g. service.users().messages().list
        items_key: Key holding the items in each response ("messages", "files")
        service: Service name for error messages
        max_items: Stop after this many items (None = everything)
        page_size_param: Name of the page size parameter ("maxResults", "pageSize"),
            or None for endpoints that take none (the server picks the page size)
        max_page_size: Largest page the endpoint accepts
        resource_type: What is listed, for error messages (see ``execute``)
        resource_id: The parent being listed, for error messages
        **params: Other request parameters

    Example:
        for ref in paginate(svc.users().messages().list, "messages", "gmail",
                            max_items=1000, userId="me", q="is:unread"):
            ...
    """
    yielded = 0
    page_token: str | None = None

    while max_items is None or yielded < max_items:
        remaining = max_page_size if max_items is None else max_items - yielded
        page_params = dict(params)
        if page_size_param:
            page_params[page_size_param] = min(remaining, max_page_size)
        if page_token:
            page_params["pageToken"] = page_token

        response = execute(list_method(**page_params), service, resource_type, resource_id)

        for item in response.get(items_key, []):
            yield item
            yielded += 1
            if max_items is not None and yielded >= max_items:
                return

        page_token = response.get("nextPageToken")
        if not page_token:
            return


def drive_query_literal(value: str) -> str:
    """Quote a value for a Drive search query (q=...).

    Drive string literals are single-quoted with backslash escapes; an
    unescaped quote in a file name breaks the query or changes its meaning.
    """
    escaped = value.replace("\\", "\\\\").replace("'", "\\'")
    return f"'{escaped}'"


def authorized_http(credentials: Any, timeout: float | None = None) -> Any:
    """HTTP transport for googleapiclient with a request timeout.

    googleapiclient's default transport has no timeout, so a stalled
    connection hangs forever. Pass the result as `build(..., http=...)`.
    """
    from gsuite_core.config import get_settings

    timeout = timeout if timeout is not None else get_settings().request_timeout
    return google_auth_httplib2.AuthorizedHttp(credentials, http=httplib2.Http(timeout=timeout))


def api_call(
    service: str,
    resource_type: str = "resource",
    retry_on_rate_limit: bool | None = None,
    max_retries: int | None = None,
    retry_delay: float | None = None,
) -> Callable[[Callable[..., T]], Callable[..., T]]:
    """Decorator for API calls with consistent error handling and retry logic.

    Retries the whole decorated function. Prefer `execute()` around each
    request inside a function that makes several calls.

    Args:
        service: Service name for error messages
        resource_type: Resource type for NotFoundError
        retry_on_rate_limit: Whether to retry on 429 errors
        max_retries: Maximum retry attempts
        retry_delay: Base delay between retries (exponential backoff)

    Example:
        @api_call("gmail", "message")
        def get_message(self, message_id: str) -> Message:
            ...
    """

    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        """Apply retry logic and error mapping to the decorated function."""

        @wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> T:
            """Execute the function with retry and error handling."""
            from gsuite_core.config import get_settings

            settings = get_settings()
            _retry_on_rate_limit = (
                retry_on_rate_limit
                if retry_on_rate_limit is not None
                else settings.retry_on_rate_limit
            )
            _max_retries = max_retries if max_retries is not None else settings.max_retries
            _retry_delay = retry_delay if retry_delay is not None else settings.retry_delay

            for attempt in range(_max_retries + 1):
                try:
                    return func(*args, **kwargs)
                except HttpError as e:
                    # The wrapped function's HTTP method is unknown; treat it
                    # as idempotent as this decorator always has.
                    retryable = _should_retry(e, "GET", _retry_on_rate_limit)
                    if attempt == _max_retries or not retryable:
                        raise map_http_error(e, service, resource_type) from e
                    wait = _backoff(attempt, _retry_delay, _retry_after(e))
                    logger.warning(
                        "%s: HTTP %s, retrying in %.1fs (attempt %d/%d)",
                        service,
                        e.resp.status,
                        wait,
                        attempt + 1,
                        _max_retries,
                    )
                    time.sleep(wait)

            raise AssertionError("unreachable")

        return wrapper

    return decorator


def api_call_optional(
    service: str,
    resource_type: str = "resource",
) -> Callable[[Callable[..., T | None]], Callable[..., T | None]]:
    """Decorator for API calls that return None on 404 instead of raising.

    Use for get-by-id operations where not-found is expected.

    Example:
        @api_call_optional("drive", "file")
        def get(self, file_id: str) -> File | None:
            ...
    """

    def decorator(func: Callable[..., T | None]) -> Callable[..., T | None]:
        """Apply optional error handling to the decorated function."""

        @wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> T | None:
            """Execute the function, returning None on 404 errors."""
            try:
                return func(*args, **kwargs)
            except NotFoundError:
                logger.debug("%s: %s not found", service, resource_type)
                return None
            except HttpError as e:
                if e.resp.status == HTTPStatus.NOT_FOUND:
                    logger.debug("%s: %s not found", service, resource_type)
                    return None
                raise map_http_error(e, service, resource_type) from e

        return wrapper

    return decorator
