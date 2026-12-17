"""A login from a refresh token the app keeps itself, and the in-memory token store."""

from unittest.mock import patch

import pytest

from gsuite_core import GoogleAuth, MemoryTokenStore, Settings
from gsuite_core.exceptions import ValidationError

SCOPES = ["https://www.googleapis.com/auth/contacts"]


@pytest.fixture(autouse=True)
def settings():
    s = Settings(_env_file=None)
    with patch("gsuite_core.auth.oauth.get_settings", return_value=s):
        yield s


class TestMemoryTokenStore:
    def test_save_get_and_delete(self):
        store = MemoryTokenStore()

        store.save_token({"refresh_token": "r"}, "work")

        assert store.exists("work")
        assert store.get_token("work") == {"refresh_token": "r"}
        assert store.delete_token("work") is True
        assert store.delete_token("work") is False
        assert store.get_token("work") is None
        assert not store.exists("work")

    def test_accounts_are_listed_sorted(self):
        store = MemoryTokenStore({"work": {"token": "a"}, "home": {"token": "b"}})

        assert store.list_users() == ["home", "work"]
        assert store.get_token("default") is None

    def test_changing_what_it_returned_does_not_change_the_stored_token(self):
        given = {"token": "a"}
        store = MemoryTokenStore({"default": given})

        given["token"] = "changed outside"
        store.get_token()["token"] = "changed too"

        assert store.get_token() == {"token": "a"}


class TestFromRefreshToken:
    def test_credentials_carry_the_refresh_token_and_the_client(self):
        auth = GoogleAuth.from_refresh_token("id", "secret", "refresh-1", scopes=SCOPES)

        credentials = auth.credentials
        assert credentials.refresh_token == "refresh-1"
        assert (credentials.client_id, credentials.client_secret) == ("id", "secret")
        assert credentials.token_uri == "https://oauth2.googleapis.com/token"
        # Only the scopes granted: Google rejects a refresh that asks for more
        assert list(credentials.scopes) == SCOPES
        # No access token yet: the first request gets one
        assert credentials.token is None

    def test_nothing_is_written_to_disk(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)

        auth = GoogleAuth.from_refresh_token("id", "secret", "refresh-1", scopes=SCOPES)

        assert isinstance(auth.token_store, MemoryTokenStore)
        assert auth.token_store.get_token(auth.user_id)["refresh_token"] == "refresh-1"
        assert list(tmp_path.iterdir()) == []

    def test_the_client_can_start_a_new_login(self):
        auth = GoogleAuth.from_refresh_token("id", "secret", "refresh-1", scopes=SCOPES)

        assert auth.client_config()["installed"]["client_id"] == "id"

    def test_an_empty_refresh_token_is_rejected(self):
        with pytest.raises(ValidationError, match="refresh_token"):
            GoogleAuth.from_refresh_token("id", "secret", "")

    def test_revoke_forgets_it(self):
        auth = GoogleAuth.from_refresh_token("id", "secret", "refresh-1", scopes=SCOPES)

        assert auth.revoke(remote=False) is True
        assert auth.credentials is None
