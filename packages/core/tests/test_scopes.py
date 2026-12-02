"""Tests for OAuth scopes."""

from gsuite_core.auth.scopes import Scopes


class TestScopes:
    """Test Scopes class."""

    def test_gmail_scopes(self):
        """Gmail scopes should include read, send, modify, labels."""
        scopes = Scopes.gmail()
        assert len(scopes) == 4
        assert Scopes.GMAIL_READONLY in scopes
        assert Scopes.GMAIL_SEND in scopes
        assert Scopes.GMAIL_MODIFY in scopes
        assert Scopes.GMAIL_LABELS in scopes

    def test_calendar_scopes(self):
        """Calendar scopes should include full and events."""
        scopes = Scopes.calendar()
        assert Scopes.CALENDAR_FULL in scopes
        assert Scopes.CALENDAR_EVENTS in scopes

    def test_default_scopes(self):
        """Default scopes cover every service the SDK ships, Drive included."""
        scopes = Scopes.default()
        for service_scopes in (Scopes.gmail(), Scopes.calendar(), Scopes.drive(), Scopes.sheets()):
            assert all(s in scopes for s in service_scopes)

    def test_all_scopes(self):
        """All scopes should include everything."""
        scopes = Scopes.all()
        assert all(s in scopes for s in Scopes.gmail())
        assert all(s in scopes for s in Scopes.calendar())
        assert all(s in scopes for s in Scopes.drive())
        assert all(s in scopes for s in Scopes.sheets())

    def test_tasks_and_contacts_only_in_all(self):
        """Tasks and Contacts are opt-in: contacts is a sensitive scope."""
        assert Scopes.tasks() == [Scopes.TASKS_FULL]
        assert Scopes.contacts() == [Scopes.CONTACTS_FULL]
        for scope in Scopes.tasks() + Scopes.contacts():
            assert scope in Scopes.all()
            assert scope not in Scopes.default()
        assert len(Scopes.all()) == len(set(Scopes.all()))

    def test_slides_covered_by_the_drive_scope(self):
        """Slides needs no extra consent: the Drive scope in default() covers its API."""
        assert Scopes.slides() == [Scopes.SLIDES_FULL]
        assert Scopes.DRIVE_FULL in Scopes.default()
        assert Scopes.SLIDES_FULL not in Scopes.default()
