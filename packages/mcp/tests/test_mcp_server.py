"""The MCP server, through an in-memory MCP client, on mocked SDK clients."""

import json
from datetime import UTC, date, datetime
from unittest.mock import MagicMock

import pytest
from mcp.client import Client

from gsuite_analytics import Property, Report, ReportRow
from gsuite_calendar import Event
from gsuite_contacts import Contact, ContactGroup
from gsuite_core.exceptions import NotFoundError, PermissionDeniedError, ValidationError
from gsuite_drive import File, Permission
from gsuite_gmail import Draft, Label, Message, Thread
from gsuite_mcp import Services, build_server
from gsuite_mcp.serialize import to_json
from gsuite_searchconsole import SearchAnalyticsRow, Site, UrlInspection
from gsuite_tagmanager import Account
from gsuite_tasks import Task

DOC = "application/vnd.google-apps.document"
SHEET = "application/vnd.google-apps.spreadsheet"


@pytest.fixture
def auth():
    mock = MagicMock(name="auth")
    mock.is_authenticated.return_value = True
    mock.get_user_email.return_value = "me@example.com"
    mock.credentials.scopes = ["https://www.googleapis.com/auth/gmail.modify"]
    return mock


@pytest.fixture
def services(auth):
    svc = Services(auth)
    for name in (
        "gmail",
        "calendar",
        "drive",
        "sheets",
        "slides",
        "tasks",
        "contacts",
        "searchconsole",
        "analytics",
        "tagmanager",
    ):
        svc.__dict__[name] = MagicMock(name=name)  # replaces the cached_property
    return svc


@pytest.fixture
def server(services):
    return build_server(services)


async def call(server, tool, /, **arguments):
    async with Client(server) as client:
        result = await client.call_tool(tool, arguments)
    text = result.content[0].text if result.content else ""
    if result.is_error:
        return "error", text
    return "ok", json.loads(text)


def _message(**overrides):
    fields = {
        "id": "m1",
        "thread_id": "t1",
        "subject": "Invoice",
        "sender": "billing@example.com",
        "recipient": "me@example.com",
        "date": datetime(2026, 3, 1, 10, tzinfo=UTC),
        "snippet": "Your invoice",
        "plain": "Body text",
        "labels": ["INBOX"],
    }
    fields.update(overrides)
    return Message(**fields)


class TestTools:
    async def test_tools_are_annotated(self, server):
        async with Client(server) as client:
            tools = {t.name: t for t in (await client.list_tools()).tools}

        assert len(tools) == 58
        for name in ("gmail_read_thread", "gmail_list_labels", "gmail_list_drafts"):
            assert tools[name].annotations.read_only_hint is True
        for name in ("gmail_trash", "gmail_delete_draft"):
            assert tools[name].annotations.destructive_hint is True
        assert tools["gmail_modify_labels"].annotations.destructive_hint is False
        assert tools["gmail_search"].annotations.read_only_hint is True
        assert tools["gmail_send"].annotations.read_only_hint is False
        assert tools["gmail_send"].annotations.destructive_hint is False
        assert tools["calendar_delete_event"].annotations.destructive_hint is True
        assert tools["sheets_update"].annotations.destructive_hint is True
        assert all(t.description for t in tools.values())

    async def test_auth_status(self, server):
        status, body = await call(server, "auth_status")
        assert status == "ok"
        assert body["email"] == "me@example.com"


class TestAuthErrors:
    async def test_no_login_explains_how_to_log_in(self, auth):
        auth.is_authenticated.return_value = False
        auth.needs_refresh.return_value = False
        status, text = await call(build_server(Services(auth)), "gmail_search", query="x")
        assert status == "error"
        assert "gsuite auth login" in text

    async def test_expired_token_is_refreshed(self, auth, services, server):
        auth.is_authenticated.return_value = False
        auth.needs_refresh.return_value = True
        services.gmail.search.return_value = []
        assert await call(server, "auth_status") == (
            "ok",
            {"authenticated": True, "email": "me@example.com", "scopes": auth.credentials.scopes},
        )
        auth.refresh.assert_called_once()

    async def test_missing_scope_hint(self, services, server):
        services.tasks.list_tasks.side_effect = PermissionDeniedError("tasks", "list")
        status, text = await call(server, "tasks_list")
        assert status == "error"
        assert "--scopes default,tasks,contacts" in text

    async def test_other_sdk_errors(self, services, server):
        services.contacts.get.side_effect = NotFoundError("contacts", "contact", "c9")
        status, text = await call(server, "contacts_get", contact_id="c9")
        assert status == "error"
        assert "NotFoundError" in text


class TestGmail:
    async def test_search_returns_summaries(self, services, server):
        services.gmail.search.return_value = [_message()]

        status, body = await call(server, "gmail_search", query="is:unread", max_results=5)

        assert status == "ok"
        assert body["count"] == 1
        assert body["results"] == [
            {
                "id": "m1",
                "thread_id": "t1",
                "subject": "Invoice",
                "sender": "billing@example.com",
                "date": "2026-03-01T10:00:00+00:00",
                "snippet": "Your invoice",
                "labels": ["INBOX"],
                "attachments": [],
            }
        ]
        services.gmail.search.assert_called_once_with("is:unread", max_results=5)

    async def test_read(self, services, server):
        services.gmail.get_message.return_value = _message()
        status, body = await call(server, "gmail_read", message_id="m1")
        assert status == "ok"
        assert body["body"] == "Body text"

    async def test_read_missing(self, services, server):
        services.gmail.get_message.return_value = None
        assert (await call(server, "gmail_read", message_id="x"))[0] == "error"

    async def test_send_and_reply(self, services, server):
        services.gmail.send.return_value = _message(id="s1")
        services.gmail.get_message.return_value = _message()
        services.gmail.reply.return_value = _message(id="r1")

        assert (await call(server, "gmail_send", to=["a@b.c"], subject="Hi", body="x"))[1] == {
            "id": "s1",
            "thread_id": "t1",
        }
        assert services.gmail.send.call_args.kwargs["to"] == ["a@b.c"]
        await call(server, "gmail_reply", message_id="m1", body="Thanks", reply_all=True)
        services.gmail.reply.assert_called_once_with(
            services.gmail.get_message.return_value, "Thanks", reply_all=True
        )

    async def test_draft(self, services, server):
        services.gmail.create_draft.return_value = MagicMock(id="d1")
        status, body = await call(server, "gmail_create_draft", to=["a@b.c"], subject="S", body="B")
        assert status == "ok"
        assert body == {"draft_id": "d1"}
        assert services.gmail.create_draft.call_args.kwargs["html"] is False

    async def test_read_thread(self, services, server):
        services.gmail.get_thread.return_value = Thread(
            id="t1",
            messages=[_message(), _message(id="m2", sender="me@example.com")],
        )
        status, body = await call(server, "gmail_read_thread", thread_id="t1")
        assert status == "ok"
        assert body["subject"] == "Invoice"
        assert body["message_count"] == 2
        assert [m["id"] for m in body["messages"]] == ["m1", "m2"]
        assert body["messages"][0]["body"] == "Body text"
        assert body["participants"] == ["billing@example.com", "me@example.com"]

    async def test_read_thread_missing(self, services, server):
        services.gmail.get_thread.return_value = None
        assert (await call(server, "gmail_read_thread", thread_id="x"))[0] == "error"

    async def test_list_labels(self, services, server):
        services.gmail.get_labels.return_value = [
            Label(id="Label_1", name="Work", messages_unread=3)
        ]
        status, body = await call(server, "gmail_list_labels")
        assert status == "ok"
        assert body["count"] == 1
        assert body["results"][0]["name"] == "Work"
        assert body["results"][0]["type"] == "user"
        assert body["results"][0]["messages_unread"] == 3

    async def test_list_drafts(self, services, server):
        services.gmail.list_drafts.return_value = [Draft(id="d1", message=_message())]
        status, body = await call(server, "gmail_list_drafts", max_results=5)
        assert status == "ok"
        assert body["results"][0]["draft_id"] == "d1"
        assert body["results"][0]["subject"] == "Invoice"
        services.gmail.list_drafts.assert_called_once_with(max_results=5)

    async def test_modify_labels(self, services, server):
        services.gmail.batch_modify.return_value = 2
        status, body = await call(
            server, "gmail_modify_labels", message_ids=["m1", "m2"], remove=["INBOX", "UNREAD"]
        )
        assert (status, body) == ("ok", {"modified": 2})
        services.gmail.batch_modify.assert_called_once_with(
            ["m1", "m2"], add_labels=None, remove_labels=["INBOX", "UNREAD"]
        )

    async def test_modify_labels_needs_labels(self, services, server):
        assert (await call(server, "gmail_modify_labels", message_ids=["m1"]))[0] == "error"
        services.gmail.batch_modify.assert_not_called()

    async def test_modify_labels_unknown_label(self, services, server):
        services.gmail.batch_modify.side_effect = ValidationError("labels", "unknown label 'Nope'")
        status, text = await call(server, "gmail_modify_labels", message_ids=["m1"], add=["Nope"])
        assert status == "error"
        assert "Nope" in text

    async def test_forward(self, services, server):
        services.gmail.get_message.return_value = _message()
        services.gmail.forward.return_value = _message(id="f1", thread_id="t2")
        status, body = await call(
            server, "gmail_forward", message_id="m1", to=["x@y.z"], body="FYI"
        )
        assert (status, body) == ("ok", {"id": "f1", "thread_id": "t2"})
        services.gmail.forward.assert_called_once_with(
            services.gmail.get_message.return_value,
            to=["x@y.z"],
            body="FYI",
            include_attachments=True,
        )

    async def test_forward_missing(self, services, server):
        services.gmail.get_message.return_value = None
        assert (await call(server, "gmail_forward", message_id="x", to=["a@b.c"]))[0] == "error"
        services.gmail.forward.assert_not_called()

    async def test_send_and_delete_draft(self, services, server):
        services.gmail.send_draft.return_value = _message(id="s1")
        assert (await call(server, "gmail_send_draft", draft_id="d1"))[1] == {
            "id": "s1",
            "thread_id": "t1",
        }
        services.gmail.delete_draft.return_value = True
        assert (await call(server, "gmail_delete_draft", draft_id="d1"))[1] == {"deleted": "d1"}
        services.gmail.delete_draft.return_value = False
        assert (await call(server, "gmail_delete_draft", draft_id="d2"))[0] == "error"

    async def test_create_label(self, services, server):
        services.gmail.create_label.return_value = Label(id="Label_9", name="Clients/Acme")
        status, body = await call(server, "gmail_create_label", name="Clients/Acme")
        assert status == "ok"
        assert body["id"] == "Label_9"
        services.gmail.create_label.assert_called_once_with("Clients/Acme")

    async def test_trash(self, services, server):
        found = MagicMock()
        services.gmail.get_message.side_effect = lambda mid: found if mid == "m1" else None
        status, body = await call(server, "gmail_trash", message_ids=["m1", "gone"])
        assert (status, body) == ("ok", {"trashed": ["m1"], "missing": ["gone"]})
        found.trash.assert_called_once_with()


class TestCalendar:
    async def test_list(self, services, server):
        services.calendar.get_upcoming.return_value = [
            Event(id="e1", summary="Sync", start=datetime(2026, 3, 2, 10, tzinfo=UTC))
        ]
        status, body = await call(server, "calendar_list_events", days=2)
        assert status == "ok"
        (event,) = body["results"]
        assert event["summary"] == "Sync"
        assert event["start"] == "2026-03-02T10:00:00+00:00"
        assert "raw" not in event

    async def test_create_timed_and_all_day(self, services, server):
        services.calendar.create_event.return_value = Event(id="e1", summary="x")

        await call(
            server,
            "calendar_create_event",
            summary="Sync",
            start="2026-03-02T10:00",
            meet=True,
            send_updates="all",
        )
        kwargs = services.calendar.create_event.call_args.kwargs
        assert kwargs["start"] == datetime(2026, 3, 2, 10)
        assert kwargs["all_day"] is False
        assert (kwargs["meet"], kwargs["send_updates"]) == (True, "all")

        await call(server, "calendar_create_event", summary="Holiday", start="2026-03-24")
        kwargs = services.calendar.create_event.call_args.kwargs
        assert kwargs["start"] == date(2026, 3, 24)
        assert kwargs["all_day"] is True

    async def test_bad_date(self, server):
        status, text = await call(server, "calendar_create_event", summary="x", start="tomorrow")
        assert status == "error"
        assert "ISO" in text

    async def test_delete_missing(self, services, server):
        services.calendar.delete_event.return_value = False
        assert (await call(server, "calendar_delete_event", event_id="e9"))[0] == "error"

    async def test_free_busy_needs_times(self, services, server):
        status, _ = await call(
            server, "calendar_free_busy", time_min="2026-03-02", time_max="2026-03-03"
        )
        assert status == "error"
        services.calendar.get_free_busy.return_value = {"primary": []}
        status, body = await call(
            server, "calendar_free_busy", time_min="2026-03-02T09:00", time_max="2026-03-02T18:00"
        )
        assert body == {"primary": []}


class TestDrive:
    async def test_search_by_name_or_query(self, services, server):
        services.drive.search.return_value = [
            File(id="f1", name="a.pdf", mime_type="application/pdf")
        ]
        status, body = await call(server, "drive_search", name="a")
        assert status == "ok"
        assert body["results"][0]["id"] == "f1"
        services.drive.list_files.return_value = []
        await call(server, "drive_search", query="trashed = false", max_results=5)
        services.drive.list_files.assert_called_once_with(query="trashed = false", max_results=5)

    @pytest.mark.parametrize(
        ("mime", "export"),
        [(DOC, "txt"), (SHEET, "csv"), ("application/vnd.google-apps.presentation", "txt")],
    )
    async def test_read_google_files_as_text(self, services, server, mime, export):
        services.drive.get.return_value = File(id="f1", name="Doc", mime_type=mime)
        services.drive.export.return_value = b"hello"
        status, body = await call(server, "drive_read_file", file_id="f1")
        assert status == "ok"
        assert body["text"] == "hello"
        services.drive.export.assert_called_once_with("f1", export)

    async def test_read_text_file_and_truncate(self, services, server):
        services.drive.get.return_value = File(id="f1", name="a.txt", mime_type="text/plain")
        services.drive.get_content.return_value = b"0123456789"
        status, body = await call(server, "drive_read_file", file_id="f1", max_chars=4)
        assert status == "ok"
        assert (body["text"], body["truncated"]) == ("0123", True)

    async def test_binary_refused(self, services, server):
        services.drive.get.return_value = File(id="f1", name="a.pdf", mime_type="application/pdf")
        status, text = await call(server, "drive_read_file", file_id="f1")
        assert status == "error"
        assert "gsuite drive download f1" in text

    async def test_share(self, services, server):
        assert (await call(server, "drive_share", file_id="f1"))[0] == "error"
        services.drive.add_permission.return_value = Permission(
            id="p1", type="anyone", role="reader"
        )
        status, body = await call(server, "drive_share", file_id="f1", anyone=True)
        assert status == "ok"
        assert body["type"] == "anyone"
        assert services.drive.add_permission.call_args.kwargs["type"] == "anyone"


class TestSheets:
    @pytest.mark.parametrize(
        ("spreadsheet", "method"),
        [
            ("https://docs.google.com/spreadsheets/d/abc/edit", "open_by_url"),
            ("1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789", "open_by_key"),
            ("Budget", "open"),
        ],
    )
    async def test_resolves_url_id_or_title(self, services, server, spreadsheet, method):
        ws = getattr(services.sheets, method).return_value.sheet1
        ws.title = "Data"
        ws.get.return_value = [["a", "b"]]

        status, body = await call(server, "sheets_read", spreadsheet=spreadsheet, range="A1:B1")
        assert status == "ok"

        assert body == {"sheet": "Data", "range": "A1:B1", "values": [["a", "b"]]}

    async def test_missing_tab(self, services, server):
        services.sheets.open.return_value.worksheet.return_value = None
        status, _ = await call(server, "sheets_read", spreadsheet="Budget", sheet="Nope")
        assert status == "error"

    async def test_title_not_found(self, services, server):
        services.sheets.open.side_effect = ValueError("Spreadsheet not found: Budget")
        status, text = await call(server, "sheets_read", spreadsheet="Budget")
        assert (status, text.endswith("Spreadsheet not found: Budget")) == ("error", True)

    async def test_writes(self, services, server):
        ws = services.sheets.open.return_value.sheet1
        ws.title = "Data"
        ws.upsert.return_value = {"updated": 1, "appended": 0}

        assert (await call(server, "sheets_append", spreadsheet="B", rows=[["x", 1]]))[1][
            "appended"
        ] == 1
        ws.append_rows.assert_called_once_with([["x", 1]])
        await call(server, "sheets_update", spreadsheet="B", range="B2", values=[[5]])
        ws.update.assert_called_once_with("B2", [[5]])
        status, body = await call(
            server, "sheets_upsert", spreadsheet="B", rows=[{"name": "Ana"}], key="name"
        )
        assert status == "ok"
        assert body == {"updated": 1, "appended": 0}


class TestTasksAndContacts:
    async def test_tasks(self, services, server):
        services.tasks.list_tasks.return_value = [
            Task(id="t1", title="Pay", tasklist_id="@default", due=date(2026, 3, 1))
        ]
        status, body = await call(server, "tasks_list", due_before="2026-03-31")
        assert status == "ok"
        assert body["results"][0]["due"] == "2026-03-01"
        assert services.tasks.list_tasks.call_args.kwargs["due_max"] == date(2026, 3, 31)

        services.tasks.create_task.return_value = Task(id="t2", title="New", tasklist_id="@default")
        await call(server, "tasks_add", title="New", due="2026-04-01T09:00")
        assert services.tasks.create_task.call_args.kwargs["due"] == date(2026, 4, 1)

        services.tasks.complete_task.return_value = Task(
            id="t2", title="New", tasklist_id="@default", status="completed"
        )
        assert (await call(server, "tasks_complete", task_id="t2"))[1]["status"] == "completed"

    async def test_contacts(self, services, server):
        services.contacts.search.return_value = [
            Contact(resource_name="people/c1", display_name="Ana", emails=["a@x.com"])
        ]
        status, body = await call(server, "contacts_search", query="ana")
        assert status == "ok"
        assert body["results"][0]["emails"] == ["a@x.com"]
        services.contacts.get.return_value = None
        assert (await call(server, "contacts_get", contact_id="c9"))[0] == "error"

    async def test_contact_groups(self, services, server):
        services.contacts.list_groups.return_value = [
            ContactGroup(resource_name="contactGroups/a1", name="Family", member_count=2)
        ]
        services.contacts.group_members.return_value = ["people/c1"]
        services.contacts.get_many.return_value = [
            Contact(resource_name="people/c1", display_name="Ana")
        ]
        services.contacts.modify_group.return_value = []
        services.contacts.delete_group.return_value = False

        status, body = await call(server, "contacts_list_groups")
        assert (status, body["results"][0]["name"]) == ("ok", "Family")
        _, body = await call(server, "contacts_group_members", group_id="a1")
        assert body["results"][0]["display_name"] == "Ana"
        services.contacts.get_many.assert_called_once_with(["people/c1"])
        assert (await call(server, "contacts_modify_group", group_id="a1", add=["c2"]))[1] == {
            "skipped": []
        }
        assert (await call(server, "contacts_modify_group", group_id="a1"))[0] == "error"
        assert (await call(server, "contacts_delete_group", group_id="zz"))[0] == "error"

    async def test_contact_group_annotations(self, server):
        async with Client(server) as client:
            tools = {t.name: t for t in (await client.list_tools()).tools}

        assert tools["contacts_list_groups"].annotations.read_only_hint is True
        assert tools["contacts_modify_group"].annotations.destructive_hint is False
        assert tools["contacts_delete_group"].annotations.destructive_hint is True


def test_to_json_skips_raw_and_private_fields():
    message = _message()
    data = to_json(message)
    assert "raw" not in data
    assert "_gmail" not in data
    assert "plain" not in data
    assert data["date"] == "2026-03-01T10:00:00+00:00"


class TestMarketingTools:
    async def test_marketing_tools_are_read_only(self, server):
        async with Client(server) as client:
            tools = {t.name: t for t in (await client.list_tools()).tools}
        marketing = [
            n for n in tools if n.split("_")[0] in {"searchconsole", "analytics", "tagmanager"}
        ]
        assert len(marketing) == 15
        assert all(tools[n].annotations.read_only_hint is True for n in marketing)

    async def test_searchconsole_query(self, server, services):
        services.searchconsole.query.return_value = [SearchAnalyticsRow({"query": "x"}, clicks=1)]
        status, body = await call(
            server,
            "searchconsole_query",
            site_url="sc-domain:example.com",
            start_date="2026-09-01",
            end_date="2026-09-30",
            dimensions=["query"],
            filters=[{"dimension": "query", "operator": "contains", "expression": "x"}],
        )
        assert status == "ok"
        assert body["count"] == 1
        assert body["results"][0]["keys"] == {"query": "x"}
        assert "raw" not in body["results"][0]
        kwargs = services.searchconsole.query.call_args.kwargs
        assert kwargs["dimensions"] == ["query"]
        assert kwargs["row_limit"] == 100

    async def test_searchconsole_rejects_unknown_dimension(self, server):
        status, _ = await call(
            server,
            "searchconsole_query",
            site_url="s",
            start_date="2026-09-01",
            end_date="2026-09-30",
            dimensions=["browser"],
        )
        assert status == "error"

    async def test_searchconsole_other_tools(self, server, services):
        services.searchconsole.list_sites.return_value = [Site("sc-domain:a.com", "siteOwner")]
        services.searchconsole.list_sitemaps.return_value = []
        raw = {"indexStatusResult": {"verdict": "PASS"}}
        services.searchconsole.inspect_url.return_value = UrlInspection(
            "u", verdict="PASS", last_crawl_time=datetime(2026, 9, 1, tzinfo=UTC), raw=raw
        )
        _status, body = await call(server, "searchconsole_list_sites")
        assert body["results"] == [{"site_url": "sc-domain:a.com", "permission_level": "siteOwner"}]
        assert (await call(server, "searchconsole_list_sitemaps", site_url="s"))[1]["count"] == 0
        _status, body = await call(server, "searchconsole_inspect_url", site_url="s", url="u")
        assert body["verdict"] == "PASS"
        assert body["last_crawl_time"] == "2026-09-01T00:00:00+00:00"
        assert body["raw"] == raw

    async def test_analytics_run_report(self, server, services):
        services.analytics.run_report.return_value = Report(
            ["date"], ["activeUsers"], [ReportRow({"date": "20260901"}, {"activeUsers": 7})], 1
        )
        status, body = await call(
            server,
            "analytics_run_report",
            property_id="123",
            metrics=["activeUsers"],
            dimensions=["date"],
            date_ranges=[["2026-09-01", "2026-09-30"], ["2025-09-01", "2025-09-30"]],
        )
        assert status == "ok"
        assert body["rows"] == [{"dimensions": {"date": "20260901"}, "metrics": {"activeUsers": 7}}]
        assert "raw" not in body
        args = services.analytics.run_report.call_args
        assert args.args == ("123", ["date"], ["activeUsers"])
        assert args.kwargs["date_ranges"] == [
            ("2026-09-01", "2026-09-30"),
            ("2025-09-01", "2025-09-30"),
        ]

    async def test_analytics_bad_date_range(self, server):
        status, text = await call(
            server, "analytics_run_report", property_id="1", metrics=["x"], date_ranges=[["a"]]
        )
        assert status == "error"
        assert "[start, end]" in text

    async def test_analytics_scope_error_mentions_marketing(self, server, services):
        services.analytics.account_summaries.side_effect = PermissionDeniedError(
            "analytics", "accountSummaries"
        )
        status, text = await call(server, "analytics_account_summaries")
        assert status == "error"
        assert "marketing" in text

    async def test_analytics_realtime_defaults(self, server, services):
        services.analytics.run_realtime_report.return_value = Report([], ["activeUsers"], [], 0)
        services.analytics.list_properties.return_value = [Property("properties/1")]
        await call(server, "analytics_run_realtime_report", property_id="1")
        assert services.analytics.run_realtime_report.call_args.args[2] == ["activeUsers"]
        assert (await call(server, "analytics_list_properties", account_id="1"))[1]["count"] == 1

    @pytest.mark.parametrize(
        ("tool", "method", "arg"),
        [
            ("tagmanager_list_accounts", "list_accounts", {}),
            ("tagmanager_list_containers", "list_containers", {"account_path": "accounts/1"}),
            (
                "tagmanager_list_workspaces",
                "list_workspaces",
                {"container_path": "accounts/1/containers/2"},
            ),
            (
                "tagmanager_list_versions",
                "list_versions",
                {"container_path": "accounts/1/containers/2"},
            ),
            ("tagmanager_list_tags", "list_tags", {"workspace_path": "w"}),
            ("tagmanager_list_triggers", "list_triggers", {"workspace_path": "w"}),
            ("tagmanager_list_variables", "list_variables", {"workspace_path": "w"}),
        ],
    )
    async def test_tagmanager_tools(self, server, services, tool, method, arg):
        getattr(services.tagmanager, method).return_value = [Account("p", "1", raw={"x": 1})]
        status, body = await call(server, tool, **arg)
        assert status == "ok"
        assert body == {
            "count": 1,
            "results": [{"path": "p", "account_id": "1", "name": "", "tag_manager_url": None}],
        }


class TestSlides:
    @pytest.fixture
    def deck(self):
        from gsuite_slides import PageElement, Presentation, Slide

        return Presentation(
            id="deck1",
            title="Quarterly report",
            slides=[
                Slide(
                    id="s1",
                    index=0,
                    elements=[
                        PageElement(id="t", kind="shape", text="Highlights", placeholder="TITLE")
                    ],
                    notes="Say hi",
                )
            ],
        )

    @pytest.fixture
    def batches(self, services):
        from gsuite_slides import Batch, BatchResult

        made = []

        def batch(presentation_id, *args):
            b = Batch(
                lambda reqs, rev: BatchResult(
                    presentation_id,
                    replies=[
                        {"replaceAllText": {"occurrencesChanged": 3}}
                        if "replaceAllText" in r
                        else {}
                        for r in reqs
                    ],
                ),
                presentation_id,
            )
            made.append(b)
            return b

        services.slides.batch.side_effect = batch
        return made

    async def test_get(self, services, server, deck):
        services.slides.get.return_value = deck
        status, body = await call(server, "slides_get", presentation_id="deck1")
        assert status == "ok"
        assert body["url"] == deck.url
        assert body["slides"] == [
            {"id": "s1", "index": 0, "title": "Highlights", "text": "Highlights", "notes": "Say hi"}
        ]
        services.slides.get.return_value = None
        assert (await call(server, "slides_get", presentation_id="nope"))[0] == "error"

    async def test_create_with_slides_replaces_the_empty_one(self, services, server, deck, batches):
        services.slides.create.return_value = deck
        services.slides.get.return_value = deck

        status, _ = await call(
            server,
            "slides_create",
            title="Quarterly report",
            slides=[
                {"title": "Q3", "layout": "TITLE"},
                {"title": "Highlights", "body": "One\nTwo", "notes": "Pause"},
            ],
        )

        assert status == "ok"
        added, cleanup = batches
        kinds = [next(iter(r)) for r in added.requests]
        assert kinds == ["createSlide", "insertText", "createSlide", "insertText", "insertText"]
        layouts = [
            r["createSlide"]["slideLayoutReference"]["predefinedLayout"]
            for r in added.requests
            if "createSlide" in r
        ]
        assert layouts == ["TITLE", "TITLE_AND_BODY"]
        assert cleanup.requests == [{"deleteObject": {"objectId": "s1"}}]
        (notes,) = services.slides.set_notes.call_args.args[1].values()
        assert notes == "Pause"

    async def test_add_at_index(self, services, server, deck, batches):
        services.slides.get.return_value = deck
        await call(
            server,
            "slides_add",
            presentation_id="deck1",
            slides=[{"title": "A"}, {"title": "B"}],
            index=1,
        )
        indexes = [
            r["createSlide"]["insertionIndex"] for r in batches[0].requests if "createSlide" in r
        ]
        assert indexes == [1, 2]
        services.slides.set_notes.assert_not_called()
        assert (await call(server, "slides_add", presentation_id="deck1", slides=[]))[0] == "error"

    async def test_from_template_and_replace(self, services, server, deck, batches):
        services.slides.copy_from_template.return_value = deck
        status, body = await call(
            server,
            "slides_from_template",
            template_id="tpl",
            title="Copy",
            replacements={"{{client}}": "Example Corp"},
        )
        assert status == "ok"
        assert body["id"] == "deck1"
        services.slides.copy_from_template.assert_called_once_with(
            "tpl", "Copy", replacements={"{{client}}": "Example Corp"}, images=None, folder_id=None
        )

        status, body = await call(
            server, "slides_replace_text", presentation_id="deck1", replacements={"2025": "2026"}
        )
        assert body == {"occurrences_changed": 3}

    async def test_thumbnail(self, services, server):
        from gsuite_slides import Thumbnail

        services.slides.thumbnail.return_value = Thumbnail("https://t", 800, 450)
        _, body = await call(server, "slides_thumbnail", presentation_id="deck1", slide_id="s1")
        assert body == {"url": "https://t", "width": 800, "height": 450}

    async def test_annotations(self, server):
        async with Client(server) as client:
            tools = {t.name: t for t in (await client.list_tools()).tools}
        assert tools["slides_get"].annotations.read_only_hint is True
        assert tools["slides_replace_text"].annotations.destructive_hint is True
        assert tools["slides_create"].annotations.destructive_hint is False
