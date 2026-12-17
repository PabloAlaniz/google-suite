"""A write refused because the resource changed (stale etag) is a PreconditionFailedError."""

import json
from unittest.mock import Mock, patch

import httplib2
import httpx
import pytest
from googleapiclient.errors import HttpError

from gsuite_core import Settings, execute
from gsuite_core.aio import AsyncGoogleClient
from gsuite_core.api_utils import error_for_status, rpc_status_from_body
from gsuite_core.exceptions import APIError, PreconditionFailedError, SyncTokenExpiredError

# What the People API answers to an update whose etag is no longer current
STALE_ETAG = {
    "error": {
        "code": 400,
        "message": "Request person.etag is different than the current person.etag.",
        "status": "FAILED_PRECONDITION",
    }
}
# Drive and Calendar, for an If-Match that no longer matches
CONDITION_NOT_MET = {
    "error": {
        "code": 412,
        "message": "Precondition Failed",
        "errors": [{"reason": "conditionNotMet"}],
    }
}
EXPIRED_SYNC_TOKEN = {
    "error": {
        "code": 400,
        "message": "Sync token is expired.",
        "status": "FAILED_PRECONDITION",
        "details": [{"reason": "EXPIRED_SYNC_TOKEN"}],
    }
}
BAD_REQUEST = {"error": {"code": 400, "message": "Invalid value", "status": "INVALID_ARGUMENT"}}


@pytest.fixture(autouse=True)
def no_retries():
    settings = Settings(max_retries=0, _env_file=None)
    with patch("gsuite_core.config.get_settings", return_value=settings):
        yield


def http_error(body: dict) -> HttpError:
    status = str(body["error"]["code"])
    return HttpError(httplib2.Response({"status": status}), json.dumps(body).encode())


class TestRpcStatus:
    def test_status_of_an_error_body(self):
        assert rpc_status_from_body(json.dumps(STALE_ETAG)) == "FAILED_PRECONDITION"

    @pytest.mark.parametrize(
        "body", [None, b"", b"not json", b"[]", b'{"error": "text"}', b'{"error": {"status": 7}}']
    )
    def test_anything_else_has_none(self, body):
        assert rpc_status_from_body(body) is None


class TestMapping:
    def test_412_is_a_failed_precondition(self):
        error = error_for_status(412, None, "Precondition Failed", "drive")

        assert type(error) is PreconditionFailedError
        assert (error.status_code, error.service) == (412, "drive")

    @pytest.mark.parametrize("reason", ["conditionNotMet", "failedPrecondition"])
    def test_reasons_that_mean_it(self, reason):
        assert type(error_for_status(400, reason, "nope", "calendar")) is PreconditionFailedError

    def test_rpc_status_alone_means_it(self):
        error = error_for_status(400, None, "etag", "contacts", rpc_status="FAILED_PRECONDITION")

        assert type(error) is PreconditionFailedError
        assert error.status_code == 400

    def test_an_expired_sync_token_stays_its_own_error(self):
        error = error_for_status(
            400, "EXPIRED_SYNC_TOKEN", "expired", "contacts", rpc_status="FAILED_PRECONDITION"
        )

        assert type(error) is SyncTokenExpiredError

    def test_other_bad_requests_stay_plain_api_errors(self):
        error = error_for_status(400, None, "Invalid", "contacts", rpc_status="INVALID_ARGUMENT")

        assert type(error) is APIError


class TestSync:
    @pytest.mark.parametrize("body", [STALE_ETAG, CONDITION_NOT_MET])
    def test_a_stale_etag_raises_it_with_googles_message(self, body):
        request = Mock(method="PATCH", execute=Mock(side_effect=http_error(body)))

        with pytest.raises(PreconditionFailedError) as raised:
            execute(request, "contacts")

        assert raised.value.status_code == body["error"]["code"]
        assert body["error"]["message"] in raised.value.message
        assert isinstance(raised.value.cause, HttpError)

    def test_expired_sync_token_and_bad_request_are_not_it(self):
        expired = Mock(method="GET", execute=Mock(side_effect=http_error(EXPIRED_SYNC_TOKEN)))
        invalid = Mock(method="GET", execute=Mock(side_effect=http_error(BAD_REQUEST)))

        with pytest.raises(SyncTokenExpiredError):
            execute(expired, "contacts")
        with pytest.raises(APIError) as raised:
            execute(invalid, "contacts")
        assert type(raised.value) is APIError


class FakeCredentials:
    valid = True

    def apply(self, headers):
        headers["authorization"] = "Bearer t"


class TestAsync:
    @pytest.mark.parametrize("body", [STALE_ETAG, CONDITION_NOT_MET])
    async def test_a_stale_etag_raises_it(self, body):
        transport = httpx.MockTransport(
            lambda request: httpx.Response(body["error"]["code"], json=body)
        )

        async with AsyncGoogleClient(FakeCredentials(), transport=transport) as client:
            with pytest.raises(PreconditionFailedError) as raised:
                await client.request(
                    "PATCH", "https://people.googleapis.com/v1/people/c1", service="contacts"
                )

        assert raised.value.status_code == body["error"]["code"]
