"""Fetching several messages by ID (Gmail.get_many), sync and async."""

from unittest.mock import MagicMock, Mock, patch

import httpx
import pytest

from gsuite_core import Settings
from gsuite_core.exceptions import APIError, ValidationError
from gsuite_gmail import AsyncGmail, Gmail


def _raw(message_id: str) -> dict:
    return {
        "id": message_id,
        "threadId": "t1",
        "labelIds": ["INBOX"],
        "payload": {"headers": [{"name": "Subject", "value": f"Subject {message_id}"}]},
    }


@pytest.fixture(autouse=True)
def no_retries():
    settings = Settings(max_retries=0, _env_file=None)
    with patch("gsuite_core.config.get_settings", return_value=settings):
        yield


class TestSync:
    @pytest.fixture
    def service(self, batching):
        with patch("gsuite_core.service.build") as build:
            svc = batching(MagicMock())
            build.return_value = svc
            yield svc

    @pytest.fixture
    def getter(self, service, http_error):
        """messages.get answers by ID: "gone" is a 404, "boom" a 400."""
        failures = {"gone": http_error(404), "boom": http_error(400)}

        def get(**kwargs):
            error = failures.get(kwargs["id"])
            execute = Mock(side_effect=error) if error else Mock(return_value=_raw(kwargs["id"]))
            return Mock(method="GET", execute=execute)

        getter = service.users().messages().get
        getter.side_effect = get
        return getter

    def test_messages_come_in_the_order_given(self, service, getter):
        messages = Gmail(Mock()).get_many(["m2", "m1", "m3"])

        assert [m.id for m in messages] == ["m2", "m1", "m3"]
        assert messages[0].subject == "Subject m2"
        assert messages[0].raw["labelIds"] == ["INBOX"]
        assert {c.kwargs["format"] for c in getter.call_args_list} == {"full"}

    def test_one_http_batch_per_50_messages(self, service, getter):
        ids = [f"m{i}" for i in range(120)]

        messages = Gmail(Mock()).get_many(ids)

        assert [m.id for m in messages] == ids
        assert service.new_batch_http_request.call_count == 3

    def test_missing_messages_are_left_out(self, service, getter):
        messages = Gmail(Mock()).get_many(["m1", "gone", "m2"])

        assert [m.id for m in messages] == ["m1", "m2"]

    def test_other_errors_are_raised(self, service, getter):
        with pytest.raises(APIError) as raised:
            Gmail(Mock()).get_many(["m1", "boom"])

        assert raised.value.status_code == 400

    def test_only_the_headers_asked_for(self, service, getter):
        messages = Gmail(Mock()).get_many(["m1"], format="metadata", headers=["Subject"])

        assert messages[0].subject == "Subject m1"
        assert getter.call_args.kwargs["format"] == "metadata"
        assert getter.call_args.kwargs["metadataHeaders"] == ["Subject"]

    def test_no_ids_makes_no_request(self, service, getter):
        assert Gmail(Mock()).get_many([]) == []
        service.new_batch_http_request.assert_not_called()

    def test_headers_need_metadata_format(self, service, getter):
        with pytest.raises(ValidationError, match="metadata"):
            Gmail(Mock()).get_many(["m1"], headers=["From"])

        getter.assert_not_called()


class FakeCredentials:
    valid = True

    def apply(self, headers):
        headers["authorization"] = "Bearer t"


class TestAsync:
    @pytest.fixture
    def calls(self):
        return []

    @pytest.fixture
    async def gmail(self, calls):
        def handler(request: httpx.Request) -> httpx.Response:
            message_id = request.url.path.removeprefix("/gmail/v1/users/me/messages/")
            calls.append((message_id, request.url.params))
            if message_id == "gone":
                return httpx.Response(404, json={"error": {"code": 404, "message": "x"}})
            if message_id == "boom":
                return httpx.Response(400, json={"error": {"code": 400, "message": "x"}})
            return httpx.Response(200, json=_raw(message_id))

        async with AsyncGmail(FakeCredentials(), transport=httpx.MockTransport(handler)) as g:
            yield g

    async def test_messages_come_in_the_order_given(self, gmail, calls):
        messages = await gmail.get_many(["m2", "gone", "m1"])

        assert [m.id for m in messages] == ["m2", "m1"]
        assert messages[0].subject == "Subject m2"
        assert {params["format"] for _, params in calls} == {"full"}

    async def test_only_the_headers_asked_for(self, gmail, calls):
        messages = await gmail.get_many(["m1"], format="metadata", headers=["Subject"])

        assert messages[0].subject == "Subject m1"
        assert calls[0][1]["format"] == "metadata"
        assert calls[0][1].get_list("metadataHeaders") == ["Subject"]

    async def test_other_errors_are_raised(self, gmail):
        with pytest.raises(APIError) as raised:
            await gmail.get_many(["m1", "boom"])

        assert raised.value.status_code == 400

    async def test_headers_need_metadata_format(self, gmail, calls):
        with pytest.raises(ValidationError, match="metadata"):
            await gmail.get_many(["m1"], headers=["From"])

        assert calls == []
