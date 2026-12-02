"""Slides client and Batch against a mocked Slides API service."""

from unittest.mock import MagicMock, Mock, patch

import pytest
from googleapiclient.errors import HttpError

from gsuite_core.exceptions import NotFoundError, ValidationError
from gsuite_slides import Box, Slides, TextStyle

PRESENTATION = {
    "presentationId": "deck1",
    "title": "Quarterly report",
    "revisionId": "rev-1",
    "locale": "en",
    "pageSize": {
        "width": {"magnitude": 9144000, "unit": "EMU"},
        "height": {"magnitude": 5143500, "unit": "EMU"},
    },
    "layouts": [
        {
            "objectId": "layout_tb",
            "layoutProperties": {"name": "TITLE_AND_BODY", "displayName": "Title and body"},
        }
    ],
    "slides": [
        {
            "objectId": "s1",
            "slideProperties": {
                "layoutObjectId": "layout_tb",
                "notesPage": {
                    "notesProperties": {"speakerNotesObjectId": "notes_1"},
                    "pageElements": [
                        {
                            "objectId": "notes_1",
                            "shape": {
                                "text": {"textElements": [{"textRun": {"content": "Say hi\n"}}]}
                            },
                        }
                    ],
                },
            },
            "pageElements": [
                {
                    "objectId": "title_1",
                    "size": {
                        "width": {"magnitude": 3000000, "unit": "EMU"},
                        "height": {"magnitude": 500000, "unit": "EMU"},
                    },
                    "transform": {
                        "scaleX": 1,
                        "scaleY": 1,
                        "translateX": 0,
                        "translateY": 0,
                        "unit": "EMU",
                    },
                    "shape": {
                        "shapeType": "TEXT_BOX",
                        "placeholder": {"type": "TITLE"},
                        "text": {"textElements": [{"textRun": {"content": "Highlights\n"}}]},
                    },
                },
                {
                    "objectId": "img_1",
                    "title": "Logo",
                    "image": {"sourceUrl": "https://x.test/a.png"},
                },
            ],
        },
        {
            "objectId": "s2",
            "slideProperties": {"isSkipped": True, "notesPage": {"notesProperties": {}}},
        },
    ],
}


def http_error(status: int) -> HttpError:
    return HttpError(Mock(status=status, reason="x"), b'{"error": {"message": "nope"}}')


@pytest.fixture
def service():
    with patch("gsuite_core.service.build") as build:
        svc = MagicMock()
        build.return_value = svc
        yield svc


@pytest.fixture
def drive():
    return MagicMock(name="drive")


@pytest.fixture
def slides(service, drive):
    client = Slides(Mock())
    client.drive = drive
    return client


def sent_requests(service):
    return service.presentations().batchUpdate.call_args.kwargs["body"]["requests"]


class TestService:
    def test_lazy_build(self):
        auth = Mock()
        with patch("gsuite_core.service.build") as build:
            client = Slides(auth)
            build.assert_not_called()
            assert client.service is build.return_value
        assert build.call_args.args == ("slides", "v1")

    def test_drive_is_built_on_demand(self):
        with patch("gsuite_drive.Drive") as drive_cls:
            client = Slides(Mock())
            assert client.drive is drive_cls.return_value
            assert client.drive is drive_cls.return_value
        drive_cls.assert_called_once_with(client.auth)


class TestRead:
    def test_get_parses_everything(self, slides, service):
        service.presentations().get().execute.return_value = PRESENTATION

        deck = slides.get("deck1")

        assert deck.id == "deck1"
        assert deck.url == "https://docs.google.com/presentation/d/deck1/edit"
        assert (deck.page_width, deck.page_height) == (720, 405)
        assert deck.layout("Title and body").id == "layout_tb"
        assert deck.layout("TITLE_AND_BODY").id == "layout_tb"
        assert deck.layout("nope") is None

        first, second = deck.slides
        assert (first.index, first.layout_id, first.notes, first.notes_id) == (
            0,
            "layout_tb",
            "Say hi",
            "notes_1",
        )
        assert first.placeholder("TITLE").text == "Highlights"
        assert first.placeholder("BODY") is None
        assert first.text == "Highlights"
        title = first.elements[0]
        assert (title.kind, title.shape_type, title.box.width) == (
            "shape",
            "TEXT_BOX",
            3000000 / 12700,
        )
        image = first.elements[1]
        assert (image.kind, image.title, image.box) == ("image", "Logo", None)
        assert second.skipped
        assert second.notes_id is None
        assert deck.slide("s2") is second
        assert deck.slide("zz") is None

    def test_get_missing(self, slides, service):
        service.presentations().get().execute.side_effect = http_error(404)
        assert slides.get("nope") is None

    def test_thumbnail(self, slides, service):
        thumbnails = service.presentations().pages().getThumbnail
        thumbnails().execute.return_value = {"contentUrl": "https://t", "width": 800, "height": 450}

        thumb = slides.thumbnail("deck1", "s1", size="LARGE")

        assert (thumb.url, thumb.width, thumb.height) == ("https://t", 800, 450)
        assert thumbnails.call_args.kwargs == {
            "presentationId": "deck1",
            "pageObjectId": "s1",
            "thumbnailProperties_thumbnailSize": "LARGE",
        }


class TestCreate:
    def test_create(self, slides, service):
        service.presentations().create().execute.return_value = {
            "presentationId": "new",
            "title": "Deck",
        }
        deck = slides.create("Deck")
        assert deck.id == "new"
        assert service.presentations().create.call_args.kwargs == {"body": {"title": "Deck"}}

    def test_create_needs_a_title(self, slides):
        with pytest.raises(ValidationError):
            slides.create("  ")


class TestBatch:
    def test_context_manager_sends_once(self, slides, service):
        service.presentations().batchUpdate().execute.return_value = {
            "presentationId": "deck1",
            "replies": [{}, {}],
            "writeControl": {"requiredRevisionId": "rev-2"},
        }
        service.presentations().batchUpdate.reset_mock()

        with slides.batch("deck1", required_revision_id="rev-1") as b:
            slide_id = b.add_slide(
                "TITLE_AND_BODY", placeholders={"TITLE": "Highlights", "BODY": ""}
            )

        assert service.presentations().batchUpdate.call_count == 1
        call = service.presentations().batchUpdate.call_args.kwargs
        assert call["presentationId"] == "deck1"
        assert call["body"]["writeControl"] == {"requiredRevisionId": "rev-1"}
        create, insert = call["body"]["requests"]  # the empty BODY gets no insertText
        mappings = create["createSlide"]["placeholderIdMappings"]
        assert create["createSlide"]["objectId"] == slide_id
        assert [m["layoutPlaceholder"]["type"] for m in mappings] == ["TITLE", "BODY"]
        assert insert["insertText"]["objectId"] == mappings[0]["objectId"]
        assert b.result.revision_id == "rev-2"

    def test_exception_discards_the_batch(self, slides, service):
        service.presentations().batchUpdate.reset_mock()

        def edit_then_fail():
            with slides.batch("deck1") as b:
                b.add_slide()
                raise RuntimeError("boom")

        with pytest.raises(RuntimeError):
            edit_then_fail()
        service.presentations().batchUpdate.assert_not_called()

    def test_empty_batch_makes_no_call(self, slides, service):
        service.presentations().batchUpdate.reset_mock()
        result = slides.batch("deck1").execute()
        assert result.replies == []
        service.presentations().batchUpdate.assert_not_called()

    def test_cannot_execute_twice(self, slides, service):
        batch = slides.batch("deck1")
        batch.execute()
        with pytest.raises(ValidationError):
            batch.execute()

    def test_add_text_with_style_alignment_and_bullets(self, slides, service):
        batch = slides.batch("deck1")
        text_id = batch.add_text(
            "s1",
            "One\nTwo",
            Box(10, 10, 200, 80),
            style=TextStyle(font_size=14, color="#333333"),
            align="CENTER",
            bullets=True,
        )
        kinds = [next(iter(r)) for r in batch.requests]
        assert kinds == [
            "createShape",
            "insertText",
            "updateTextStyle",
            "updateParagraphStyle",
            "createParagraphBullets",
        ]
        assert all(next(iter(r.values()))["objectId"] == text_id for r in batch.requests)
        assert len(batch) == 5

    def test_add_text_without_text_only_creates_the_box(self, slides):
        batch = slides.batch("deck1")
        batch.add_text("s1", "", Box(0, 0, 10, 10), style=TextStyle(bold=True))
        assert [next(iter(r)) for r in batch.requests] == ["createShape"]

    def test_add_shape_with_fill_and_text(self, slides):
        batch = slides.batch("deck1")
        batch.add_shape("s1", Box(0, 0, 50, 50), "ELLIPSE", fill="#1a73e8", text="1")
        assert [next(iter(r)) for r in batch.requests] == [
            "createShape",
            "updateShapeProperties",
            "insertText",
        ]
        assert batch.requests[0]["createShape"]["shapeType"] == "ELLIPSE"

    def test_add_image_with_alt_text(self, slides):
        batch = slides.batch("deck1")
        image_id = batch.add_image("s1", "https://x.test/a.png", Box(0, 0, 10, 10), alt_text="A")
        assert batch.requests[1] == {
            "updatePageElementAltText": {"objectId": image_id, "description": "A"}
        }

    def test_add_table(self, slides):
        batch = slides.batch("deck1")
        batch.add_table(
            "s1",
            [["Region", "Sales"], ["North", ""], ["South", 12]],
            header_style=TextStyle(bold=True),
        )
        create = batch.requests[0]["createTable"]
        assert (create["rows"], create["columns"]) == (3, 2)
        inserts = [r["insertText"] for r in batch.requests if "insertText" in r]
        assert [(i["text"], i["cellLocation"]) for i in inserts] == [
            ("Region", {"rowIndex": 0, "columnIndex": 0}),
            ("Sales", {"rowIndex": 0, "columnIndex": 1}),
            ("North", {"rowIndex": 1, "columnIndex": 0}),
            ("South", {"rowIndex": 2, "columnIndex": 0}),
            ("12", {"rowIndex": 2, "columnIndex": 1}),
        ]
        styled = [r for r in batch.requests if "updateTextStyle" in r]
        assert len(styled) == 2  # header cells only

    def test_add_table_needs_cells(self, slides):
        with pytest.raises(ValidationError):
            slides.batch("deck1").add_table("s1", [[]])

    def test_slide_operations(self, slides):
        batch = slides.batch("deck1")
        copy_id = batch.duplicate("s1")
        batch.move_slides([copy_id], 0)
        batch.skip_slide("s1")
        batch.set_background("s1", color="#ffffff")
        chart = batch.add_chart("s1", "sheet1", 7, Box(0, 0, 300, 200), linked=False)
        batch.refresh_chart(chart)
        batch.set_alt_text(chart, title="Sales")
        batch.set_text("title_1", "New title", style=TextStyle(italic=True), align="START")
        batch.replace_text("{{year}}", "2026", slide_ids=["s1"])
        batch.replace_shapes_with_image("{{logo}}", "https://x.test/l.png", fit="CENTER_CROP")
        batch.delete("s2")
        assert [next(iter(r)) for r in batch.requests] == [
            "duplicateObject",
            "updateSlidesPosition",
            "updateSlideProperties",
            "updatePageProperties",
            "createSheetsChart",
            "refreshSheetsChart",
            "updatePageElementAltText",
            "deleteText",
            "insertText",
            "updateTextStyle",
            "updateParagraphStyle",
            "replaceAllText",
            "replaceAllShapesWithImage",
            "deleteObject",
        ]
        assert batch.requests[0]["duplicateObject"]["objectIds"] == {"s1": copy_id}

    def test_set_text_without_clearing(self, slides):
        batch = slides.batch("deck1")
        batch.set_text("title_1", "Hi", clear=False)
        assert [next(iter(r)) for r in batch.requests] == ["insertText"]

    def test_custom_slide_id(self, slides):
        batch = slides.batch("deck1")
        assert batch.add_slide(slide_id="intro_slide") == "intro_slide"
        with pytest.raises(ValidationError):
            batch.add_slide(slide_id="bad")

    def test_batch_update_rejects_empty(self, slides):
        with pytest.raises(ValidationError):
            slides.batch_update("deck1", [])

    def test_batch_update_maps_errors(self, slides, service):
        service.presentations().batchUpdate().execute.side_effect = http_error(404)
        with pytest.raises(NotFoundError):
            slides.batch_update("deck1", [{"deleteObject": {"objectId": "x"}}])


class TestTemplates:
    def test_copy_from_template(self, slides, service, drive):
        drive.copy.return_value = Mock(id="copy1")
        service.presentations().batchUpdate().execute.return_value = {
            "replies": [{"replaceAllText": {"occurrencesChanged": 2}}, {}]
        }
        service.presentations().get().execute.return_value = {
            "presentationId": "copy1",
            "title": "Report for Example Corp",
        }
        service.presentations().batchUpdate.reset_mock()

        deck = slides.copy_from_template(
            "tpl",
            "Report for Example Corp",
            replacements={"{{client}}": "Example Corp"},
            images={"{{logo}}": "https://x.test/logo.png"},
            folder_id="folder1",
        )

        drive.copy.assert_called_once_with(
            "tpl", name="Report for Example Corp", parent_id="folder1"
        )
        assert deck.id == "copy1"
        reqs = sent_requests(service)
        assert reqs[0]["replaceAllText"]["replaceText"] == "Example Corp"
        assert reqs[1]["replaceAllShapesWithImage"]["imageUrl"] == "https://x.test/logo.png"

    def test_copy_without_replacements_makes_no_update(self, slides, service, drive):
        drive.copy.return_value = Mock(id="copy1")
        service.presentations().get().execute.return_value = {"presentationId": "copy1"}
        service.presentations().batchUpdate.reset_mock()
        slides.copy_from_template("tpl", "Copy")
        service.presentations().batchUpdate.assert_not_called()

    def test_occurrences_changed(self):
        from gsuite_slides.parser import SlidesParser

        result = SlidesParser.parse_batch(
            {
                "replies": [
                    {"replaceAllText": {"occurrencesChanged": 2}},
                    {},
                    {"replaceAllText": {}},
                ]
            },
            "deck1",
        )
        assert result.presentation_id == "deck1"
        assert result.occurrences_changed == 2


class TestSpeakerNotes:
    def test_replace_existing_notes(self, slides, service):
        service.presentations().get().execute.return_value = PRESENTATION
        service.presentations().batchUpdate.reset_mock()

        slides.set_speaker_notes("deck1", "s1", "New notes")

        call = service.presentations().batchUpdate.call_args.kwargs
        assert call["body"]["writeControl"] == {"requiredRevisionId": "rev-1"}
        assert call["body"]["requests"] == [
            {"deleteText": {"objectId": "notes_1", "textRange": {"type": "ALL"}}},
            {"insertText": {"objectId": "notes_1", "text": "New notes", "insertionIndex": 0}},
        ]

    def test_slide_without_notes_shape(self, slides, service):
        service.presentations().get().execute.return_value = PRESENTATION
        with pytest.raises(NotFoundError):
            slides.set_speaker_notes("deck1", "s2", "x")
        with pytest.raises(NotFoundError):
            slides.set_speaker_notes("deck1", "missing", "x")

    def test_missing_presentation(self, slides, service):
        service.presentations().get().execute.side_effect = http_error(404)
        with pytest.raises(NotFoundError):
            slides.set_speaker_notes("nope", "s1", "x")


class TestDriveOperations:
    def test_export_share_delete(self, slides, drive):
        drive.export.return_value = b"%PDF"
        assert slides.export("deck1") == b"%PDF"
        drive.export.assert_called_once_with("deck1", "pdf")

        slides.share("deck1", "someone@example.com", role="writer", notify=False)
        drive.share.assert_called_once_with(
            "deck1", "someone@example.com", role="writer", notify=False
        )

        drive.trash.return_value = True
        assert slides.delete("deck1") is True
        drive.trash.assert_called_once_with("deck1")


class TestAddSlideShortcuts:
    def mappings(self, batch):
        create = batch.requests[0]["createSlide"]
        return [m["layoutPlaceholder"]["type"] for m in create.get("placeholderIdMappings", [])]

    def test_title_layout_uses_centered_title_and_subtitle(self, slides):
        batch = slides.batch("deck1")
        batch.add_slide("TITLE", title="Quarterly report", body="Q3")
        assert self.mappings(batch) == ["CENTERED_TITLE", "SUBTITLE"]

    def test_other_layouts_use_title_and_body(self, slides):
        batch = slides.batch("deck1")
        batch.add_slide("TITLE_AND_BODY", title="Highlights", body="Revenue up")
        assert self.mappings(batch) == ["TITLE", "BODY"]

    def test_custom_layout_uses_title_and_body(self, slides):
        batch = slides.batch("deck1")
        batch.add_slide(layout_id="layout_9", title="Intro")
        assert self.mappings(batch) == ["TITLE"]

    def test_blank_has_no_placeholders(self, slides):
        with pytest.raises(ValidationError):
            slides.batch("deck1").add_slide("BLANK", title="x")


class TestSetNotes:
    def test_several_slides_in_one_update(self, slides, service):
        deck = dict(PRESENTATION)
        deck["slides"] = [
            PRESENTATION["slides"][0],
            {
                "objectId": "s3",
                "slideProperties": {
                    "notesPage": {"notesProperties": {"speakerNotesObjectId": "n3"}}
                },
            },
        ]
        service.presentations().get().execute.return_value = deck
        service.presentations().batchUpdate.reset_mock()

        slides.set_notes("deck1", {"s1": "", "s3": "Fresh"})

        assert service.presentations().batchUpdate.call_count == 1
        assert sent_requests(service) == [
            {"deleteText": {"objectId": "notes_1", "textRange": {"type": "ALL"}}},
            {"insertText": {"objectId": "n3", "text": "Fresh", "insertionIndex": 0}},
        ]
