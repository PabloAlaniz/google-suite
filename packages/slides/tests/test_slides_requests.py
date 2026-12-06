"""Request builders, units and parsing: pure functions, no API."""

import pytest

from gsuite_core.exceptions import ValidationError
from gsuite_slides import Box, TextStyle
from gsuite_slides import requests as rq
from gsuite_slides.parser import SlidesParser, element_box, text_of
from gsuite_slides.units import EMU_PER_PT, hex_color, rgb_color, to_points

BOX = Box(10, 20, 300, 40)


class TestUnits:
    def test_box_element_properties(self):
        assert BOX.element_properties("p1") == {
            "pageObjectId": "p1",
            "size": {
                "width": {"magnitude": 300, "unit": "PT"},
                "height": {"magnitude": 40, "unit": "PT"},
            },
            "transform": {
                "scaleX": 1,
                "scaleY": 1,
                "translateX": 10,
                "translateY": 20,
                "unit": "PT",
            },
        }

    @pytest.mark.parametrize("width", [0, -1])
    def test_box_needs_a_size(self, width):
        with pytest.raises(ValidationError):
            Box(0, 0, width, 10)

    def test_colors(self):
        assert rgb_color("#ffffff") == {"red": 1.0, "green": 1.0, "blue": 1.0}
        assert rgb_color("000") == {"red": 0.0, "green": 0.0, "blue": 0.0}
        assert hex_color(rgb_color("#1A73E8")) == "#1a73e8"
        assert hex_color({}) == "#000000"
        assert hex_color(None) is None

    @pytest.mark.parametrize("value", ["blue", "#12345", "", "#1234567"])
    def test_bad_color(self, value):
        with pytest.raises(ValidationError):
            rgb_color(value)

    def test_to_points(self):
        assert to_points({"magnitude": 2 * EMU_PER_PT, "unit": "EMU"}) == 2
        assert to_points({"magnitude": 3, "unit": "PT"}) == 3
        assert to_points({"magnitude": EMU_PER_PT}) == 1  # EMU when unset
        assert to_points(None) is None
        assert to_points({}) is None


class TestObjectIds:
    def test_new_ids_are_unique_and_valid(self):
        ids = {rq.new_object_id("slide") for _ in range(100)}
        assert len(ids) == 100
        assert all(i.startswith("slide_") for i in ids)

    @pytest.mark.parametrize("value", ["abcd", "-abcde", ":abcde", "a" * 51, "has space"])
    def test_invalid(self, value):
        with pytest.raises(ValidationError):
            rq.validate_object_id(value)

    @pytest.mark.parametrize("value", ["abcde", "_a:b-c", "a" * 50])
    def test_valid(self, value):
        assert rq.validate_object_id(value) == value


class TestSlideRequests:
    def test_create_slide_predefined(self):
        assert rq.create_slide("slide_1", "TITLE_AND_BODY", index=2) == {
            "createSlide": {
                "objectId": "slide_1",
                "slideLayoutReference": {"predefinedLayout": "TITLE_AND_BODY"},
                "insertionIndex": 2,
            }
        }

    def test_create_slide_with_layout_id_and_placeholders(self):
        req = rq.create_slide(
            "slide_1", layout_id="layout_9", placeholder_ids={"TITLE": "title_1"}
        )["createSlide"]
        assert req["slideLayoutReference"] == {"layoutId": "layout_9"}
        assert req["placeholderIdMappings"] == [
            {"layoutPlaceholder": {"type": "TITLE", "index": 0}, "objectId": "title_1"}
        ]

    def test_unknown_layout(self):
        with pytest.raises(ValidationError, match="TITLE_AND_BODY"):
            rq.create_slide("slide_1", "TWO_COLUMNS")

    def test_negative_index(self):
        with pytest.raises(ValidationError):
            rq.create_slide("slide_1", index=-1)

    def test_move_and_skip(self):
        assert rq.update_slides_position(["a", "b"], 0) == {
            "updateSlidesPosition": {"slideObjectIds": ["a", "b"], "insertionIndex": 0}
        }
        with pytest.raises(ValidationError):
            rq.update_slides_position([], 0)
        assert rq.set_skipped("s1")["updateSlideProperties"]["slideProperties"] == {
            "isSkipped": True
        }

    def test_background_color(self):
        req = rq.page_background("s1", color="#ff0000", alpha=0.5)["updatePageProperties"]
        fill = req["pageProperties"]["pageBackgroundFill"]["solidFill"]
        assert fill == {
            "color": {"rgbColor": {"red": 1.0, "green": 0.0, "blue": 0.0}},
            "alpha": 0.5,
        }
        assert req["fields"] == (
            "pageBackgroundFill.solidFill.color,pageBackgroundFill.solidFill.alpha"
        )

    def test_background_image(self):
        req = rq.page_background("s1", image_url="https://example.com/bg.png")
        body = req["updatePageProperties"]
        assert body["pageProperties"]["pageBackgroundFill"] == {
            "stretchedPictureFill": {"contentUrl": "https://example.com/bg.png"}
        }
        assert body["fields"] == "pageBackgroundFill.stretchedPictureFill.contentUrl"

    @pytest.mark.parametrize(
        "kwargs",
        [{}, {"color": "#fff", "image_url": "https://x.test/a.png"}, {"color": "#fff", "alpha": 2}],
    )
    def test_background_errors(self, kwargs):
        with pytest.raises(ValidationError):
            rq.page_background("s1", **kwargs)


class TestElementRequests:
    def test_create_image(self):
        req = rq.create_image("img_1", "s1", "https://example.com/a.png", BOX)["createImage"]
        assert req["url"] == "https://example.com/a.png"
        assert req["elementProperties"]["pageObjectId"] == "s1"

    @pytest.mark.parametrize("url", ["/tmp/a.png", "ftp://x/a.png", "https://x/" + "a" * 2100])
    def test_image_url_must_be_http(self, url):
        with pytest.raises(ValidationError):
            rq.create_image("img_1", "s1", url, BOX)

    def test_create_table(self):
        req = rq.create_table("table_1", "s1", 2, 3)["createTable"]
        assert req == {
            "objectId": "table_1",
            "rows": 2,
            "columns": 3,
            "elementProperties": {"pageObjectId": "s1"},
        }
        with pytest.raises(ValidationError):
            rq.create_table("table_1", "s1", 0, 3)

    def test_create_sheets_chart(self):
        req = rq.create_sheets_chart("chart_1", "s1", "sheet-id", 42, BOX)["createSheetsChart"]
        assert req["linkingMode"] == "LINKED"
        assert req["chartId"] == 42
        static = rq.create_sheets_chart("chart_1", "s1", "sheet-id", 42, BOX, linked=False)
        assert static["createSheetsChart"]["linkingMode"] == "NOT_LINKED_IMAGE"
        assert rq.refresh_sheets_chart("chart_1") == {"refreshSheetsChart": {"objectId": "chart_1"}}

    def test_shape_fill(self):
        req = rq.shape_fill("shape_1", "#000000")["updateShapeProperties"]
        assert req["fields"] == (
            "shapeBackgroundFill.solidFill.color,shapeBackgroundFill.solidFill.alpha"
        )
        with pytest.raises(ValidationError):
            rq.shape_fill("shape_1", "#000000", alpha=-0.1)

    def test_alt_text(self):
        assert rq.alt_text("img_1", description="A chart") == {
            "updatePageElementAltText": {"objectId": "img_1", "description": "A chart"}
        }
        with pytest.raises(ValidationError):
            rq.alt_text("img_1")

    def test_duplicate_and_delete(self):
        assert rq.duplicate_object("s1", {"s1": "copy_1"}) == {
            "duplicateObject": {"objectId": "s1", "objectIds": {"s1": "copy_1"}}
        }
        assert rq.duplicate_object("s1") == {"duplicateObject": {"objectId": "s1"}}
        assert rq.delete_object("s1") == {"deleteObject": {"objectId": "s1"}}


class TestTextRequests:
    def test_insert_text_in_cell(self):
        assert rq.insert_text("t1", "Hi", cell=(1, 2)) == {
            "insertText": {
                "objectId": "t1",
                "text": "Hi",
                "insertionIndex": 0,
                "cellLocation": {"rowIndex": 1, "columnIndex": 2},
            }
        }

    def test_delete_all_text(self):
        assert rq.delete_all_text("t1") == {
            "deleteText": {"objectId": "t1", "textRange": {"type": "ALL"}}
        }

    def test_text_style_fields(self):
        style = TextStyle(
            font_family="Roboto",
            font_size=18,
            bold=True,
            color="#202124",
            link="https://example.com",
        )
        body, fields = style.to_api()
        assert fields == "fontFamily,fontSize,bold,foregroundColor,link"
        assert body["fontSize"] == {"magnitude": 18, "unit": "PT"}
        assert body["link"] == {"url": "https://example.com"}

    def test_false_is_sent(self):
        body, fields = TextStyle(bold=False, italic=False).to_api()
        assert body == {"bold": False, "italic": False}
        assert fields == "bold,italic"

    def test_empty_style_is_rejected(self):
        with pytest.raises(ValidationError):
            rq.update_text_style("t1", TextStyle())
        with pytest.raises(ValidationError):
            TextStyle(font_size=0).to_api()

    def test_alignment_and_bullets(self):
        assert rq.paragraph_alignment("t1", "CENTER")["updateParagraphStyle"]["fields"] == (
            "alignment"
        )
        cell = rq.paragraph_alignment("t1", "END", cell=(0, 0))["updateParagraphStyle"]
        assert cell["cellLocation"] == {"rowIndex": 0, "columnIndex": 0}
        assert rq.create_bullets("t1")["createParagraphBullets"]["bulletPreset"] == (
            "BULLET_DISC_CIRCLE_SQUARE"
        )

    def test_replace_all_text(self):
        req = rq.replace_all_text("{{name}}", "Ada", page_ids=["s1"])["replaceAllText"]
        assert req == {
            "containsText": {"text": "{{name}}", "matchCase": True, "searchByRegex": False},
            "replaceText": "Ada",
            "pageObjectIds": ["s1"],
        }
        with pytest.raises(ValidationError):
            rq.replace_all_text("", "x")

    def test_replace_shapes_with_image_uses_current_field(self):
        req = rq.replace_shapes_with_image(
            "{{logo}}", "https://example.com/l.png", fit="CENTER_CROP"
        )
        body = req["replaceAllShapesWithImage"]
        # replaceMethod is deprecated in favor of imageReplaceMethod
        assert body["imageReplaceMethod"] == "CENTER_CROP"
        assert "replaceMethod" not in body
        with pytest.raises(ValidationError):
            rq.replace_shapes_with_image("", "https://example.com/l.png")


class TestParsing:
    def test_text_of(self):
        content = {
            "textElements": [
                {"paragraphMarker": {}},
                {"textRun": {"content": "Hello "}},
                {"textRun": {"content": "world\n"}},
            ]
        }
        assert text_of(content) == "Hello world"
        assert text_of(None) == ""
        assert text_of({"textElements": "bad"}) == ""

    def test_element_box_scales_and_converts(self):
        box = element_box(
            {
                "size": {
                    "width": {"magnitude": 100 * EMU_PER_PT, "unit": "EMU"},
                    "height": {"magnitude": 50 * EMU_PER_PT, "unit": "EMU"},
                },
                "transform": {
                    "scaleX": 2,
                    "scaleY": 0.5,
                    "translateX": 10 * EMU_PER_PT,
                    "translateY": 5 * EMU_PER_PT,
                    "unit": "EMU",
                },
            }
        )
        assert box == Box(10, 5, 200, 25)

    def test_line_without_height_has_no_box(self):
        line = {
            "size": {
                "width": {"magnitude": 100, "unit": "PT"},
                "height": {"magnitude": 0, "unit": "PT"},
            }
        }
        assert element_box(line) is None
        assert element_box({}) is None

    def test_table_text(self):
        cell = lambda t: {"text": {"textElements": [{"textRun": {"content": t + "\n"}}]}}  # noqa: E731
        element = SlidesParser.parse_element(
            {
                "objectId": "table_1",
                "table": {
                    "tableRows": [
                        {"tableCells": [cell("a"), cell("b")]},
                        {"tableCells": [cell("c"), {}]},
                    ]
                },
            }
        )
        assert element.kind == "table"
        assert element.text == "a\tb\nc"

    def test_unknown_element(self):
        element = SlidesParser.parse_element({"objectId": "x1", "somethingNew": {}})
        assert element.kind == "unknown"
        assert element.box is None
