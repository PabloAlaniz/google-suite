"""Google Suite Core - Shared auth, config, and utilities."""

from gsuite_core._version import __version__
from gsuite_core.api_utils import (
    api_call,
    api_call_optional,
    authorized_http,
    drive_query_literal,
    execute,
    execute_batch,
    map_http_error,
    paginate,
)
from gsuite_core.auth.oauth import AuthorizationRequest, GoogleAuth
from gsuite_core.auth.scopes import Scopes
from gsuite_core.channels import Channel
from gsuite_core.config import Settings, get_settings
from gsuite_core.exceptions import (
    APIError,
    AuthenticationError,
    ConfigurationError,
    CredentialsNotFoundError,
    GSuiteError,
    InsufficientScopeError,
    NotAuthenticatedError,
    NotFoundError,
    PermissionDeniedError,
    PreconditionFailedError,
    QuotaExceededError,
    RateLimitError,
    SyncTokenExpiredError,
    TokenExpiredError,
    TokenRefreshError,
    ValidationError,
)
from gsuite_core.service import GoogleService
from gsuite_core.storage import MemoryTokenStore, SQLiteTokenStore, TokenStore, create_token_store

__all__ = [  # noqa: RUF022 - grouped by area, not alphabetical
    "__version__",
    # Auth
    "GoogleAuth",
    "AuthorizationRequest",
    "Scopes",
    # Config
    "Settings",
    "get_settings",
    # API Utils
    "api_call",
    "api_call_optional",
    "map_http_error",
    "execute",
    "execute_batch",
    "paginate",
    "authorized_http",
    "drive_query_literal",
    "GoogleService",
    "Channel",
    # Storage
    "TokenStore",
    "SQLiteTokenStore",
    "MemoryTokenStore",
    "create_token_store",
    # Exceptions
    "GSuiteError",
    "AuthenticationError",
    "CredentialsNotFoundError",
    "TokenExpiredError",
    "TokenRefreshError",
    "NotAuthenticatedError",
    "APIError",
    "RateLimitError",
    "QuotaExceededError",
    "NotFoundError",
    "PermissionDeniedError",
    "SyncTokenExpiredError",
    "PreconditionFailedError",
    "InsufficientScopeError",
    "ValidationError",
    "ConfigurationError",
]

# Conditionally export SecretManagerTokenStore
try:
    # Redundant alias marks an explicit re-export of the optional backend.
    from gsuite_core.storage import SecretManagerTokenStore as SecretManagerTokenStore

    __all__.append("SecretManagerTokenStore")
except ImportError:
    pass

try:
    from gsuite_core.storage import KeyringTokenStore as KeyringTokenStore

    __all__.append("KeyringTokenStore")
except ImportError:
    pass
