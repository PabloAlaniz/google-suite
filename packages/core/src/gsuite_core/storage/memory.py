"""In-memory token store."""

from typing import Any

from gsuite_core.storage.base import TokenStore


class MemoryTokenStore(TokenStore):
    """Tokens kept in this process only: nothing is written anywhere.

    For an app that keeps the refresh token in its own database (see
    ``GoogleAuth.from_refresh_token``), for a login that shouldn't outlive
    the process, and for tests.
    """

    def __init__(self, tokens: dict[str, dict[str, Any]] | None = None):
        """Start empty, or with ``tokens`` (user ID to token data)."""
        self._tokens = {user_id: dict(data) for user_id, data in (tokens or {}).items()}

    def get_token(self, user_id: str = "default") -> dict[str, Any] | None:
        """Retrieve stored token data."""
        token_data = self._tokens.get(user_id)
        return dict(token_data) if token_data is not None else None

    def save_token(self, token_data: dict[str, Any], user_id: str = "default") -> None:
        """Store token data."""
        self._tokens[user_id] = dict(token_data)

    def delete_token(self, user_id: str = "default") -> bool:
        """Delete stored token."""
        return self._tokens.pop(user_id, None) is not None

    def exists(self, user_id: str = "default") -> bool:
        """Check if token exists."""
        return user_id in self._tokens

    def list_users(self) -> list[str]:
        """The user IDs (accounts) that have a stored token, sorted."""
        return sorted(self._tokens)
