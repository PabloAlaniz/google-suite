"""Builders for ``presentations.batchUpdate`` requests.

Pure functions: each returns one ``Request`` dict and touches no network, so
they can be tested and combined freely. :class:`gsuite_slides.Batch` is the
friendly layer on top; reach for these to build requests it doesn't cover.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import Any, Literal

from gsuite_core.exceptions import ValidationError
from gsuite_slides.units import Box, opaque_color

# IDs the API accepts: start with [a-zA-Z0-9_], then [a-zA-Z0-9_-:], 5-50 chars
_OBJECT_ID = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9_\-:]{4,49}")

PREDEFINED_LAYOUTS = (
    "BLANK",
    "CAPTION_ONLY",
    "TITLE",
    "TITLE_AND_BODY",
    "TITLE_AND_TWO_COLUMNS",
    "TITLE_ONLY",
    "SECTION_HEADER",
    "SECTION_TITLE_AND_DESCRIPTION",
    "ONE_COLUMN_TEXT",
    "MAIN_POINT",
    "BIG_NUMBER",
)

Alignment = Literal["START", "CENTER", "END", "JUSTIFIED"]
ImageFit = Literal["CENTER_INSIDE", "CENTER_CROP"]


def new_object_id(prefix: str = "obj") -> str:
    """A fresh object ID the API accepts (``prefix_`` + 20 hex chars).

    Generating IDs on the client lets one batch create an element and then
    write into it, without a round trip to learn the ID.
    """
    object_id = f"{prefix}_{uuid.uuid4().hex[:20]}"
    validate_object_id(object_id)
    return object_id


def validate_object_id(object_id: str) -> str:
    """Return ``object_id`` if the API would accept it as a user-supplied ID.

    Raises:
        ValidationError: Wrong length (5-50) or characters.
    """
    if not isinstance(object_id, str) or _OBJECT_ID.fullmatch(object_id) is None:
        raise ValidationError(
            "object_id",
            f"{object_id!r} is not a valid object ID: 5-50 characters, letters, digits, "
            "'_', '-' or ':', not starting with '-' or ':'",
        )
    return object_id


# ========== Text style ==========


@dataclass(frozen=True)
class TextStyle:
    """Character formatting; only the fields you set are changed.

    Args:
        font_family: Any font from the Slides font menu or Google Fonts.
        font_size: In points.
        color: Hex color of the text, e.g. ``"#202124"``.
        background: Hex highlight color.
        link: URL the text links to.
    """

    font_family: str | None = None
    font_size: float | None = None
    bold: bool | None = None
    italic: bool | None = None
    underline: bool | None = None
    strikethrough: bool | None = None
    color: str | None = None
    background: str | None = None
    link: str | None = None

    def to_api(self) -> tuple[dict[str, Any], str]:
        """The ``TextStyle`` body and the ``fields`` mask naming what it sets."""
        style: dict[str, Any] = {}
        if self.font_family is not None:
            style["fontFamily"] = self.font_family
        if self.font_size is not None:
            if not self.font_size > 0:
                raise ValidationError("font_size", "must be positive")
            style["fontSize"] = {"magnitude": self.font_size, "unit": "PT"}
        flags = {
            "bold": self.bold,
            "italic": self.italic,
            "underline": self.underline,
            "strikethrough": self.strikethrough,
        }
        style.update({key: value for key, value in flags.items() if value is not None})
        if self.color is not None:
            style["foregroundColor"] = {"opaqueColor": opaque_color(self.color)}
        if self.background is not None:
            style["backgroundColor"] = {"opaqueColor": opaque_color(self.background)}
        if self.link is not None:
            style["link"] = {"url": self.link}
        return style, ",".join(style)


# ========== Slides ==========


def create_slide(
    object_id: str,
    layout: str | None = "BLANK",
    *,
    layout_id: str | None = None,
    index: int | None = None,
    placeholder_ids: dict[str, str] | None = None,
) -> dict[str, Any]:
    """``createSlide``.

    Args:
        object_id: ID for the new slide.
        layout: A predefined layout (see ``PREDEFINED_LAYOUTS``); ignored when
            ``layout_id`` is given.
        layout_id: Object ID of one of the presentation's own layouts.
        index: Zero-based position (default: at the end).
        placeholder_ids: Placeholder type on the layout (``"TITLE"``,
            ``"BODY"``, ``"CENTERED_TITLE"``, ``"SUBTITLE"``...) -> the ID to
            give the placeholder created on the slide, so the same batch can
            write into it.
    """
    if layout_id is not None:
        reference: dict[str, Any] = {"layoutId": layout_id}
    else:
        if layout not in PREDEFINED_LAYOUTS:
            raise ValidationError(
                "layout", f"{layout!r} is not one of {', '.join(PREDEFINED_LAYOUTS)}"
            )
        reference = {"predefinedLayout": layout}
    body: dict[str, Any] = {
        "objectId": validate_object_id(object_id),
        "slideLayoutReference": reference,
    }
    if index is not None:
        body["insertionIndex"] = _non_negative("index", index)
    if placeholder_ids:
        body["placeholderIdMappings"] = [
            {
                "layoutPlaceholder": {"type": kind, "index": 0},
                "objectId": validate_object_id(pid),
            }
            for kind, pid in placeholder_ids.items()
        ]
    return {"createSlide": body}


def update_slides_position(slide_ids: list[str], index: int) -> dict[str, Any]:
    """``updateSlidesPosition``: move slides (in their current order) to ``index``."""
    if not slide_ids:
        raise ValidationError("slide_ids", "at least one slide to move")
    return {
        "updateSlidesPosition": {
            "slideObjectIds": list(slide_ids),
            "insertionIndex": _non_negative("index", index),
        }
    }


def set_skipped(slide_id: str, skipped: bool = True) -> dict[str, Any]:
    """``updateSlideProperties``: skip (or stop skipping) a slide when presenting."""
    return {
        "updateSlideProperties": {
            "objectId": slide_id,
            "slideProperties": {"isSkipped": skipped},
            "fields": "isSkipped",
        }
    }


def page_background(
    page_id: str, *, color: str | None = None, image_url: str | None = None, alpha: float = 1.0
) -> dict[str, Any]:
    """``updatePageProperties`` setting a solid color or a stretched picture background."""
    if (color is None) == (image_url is None):
        raise ValidationError("background", "give exactly one of color or image_url")
    if color is not None:
        if not 0.0 <= alpha <= 1.0:
            raise ValidationError("alpha", "must be between 0 and 1")
        fill: dict[str, Any] = {"solidFill": {"color": opaque_color(color), "alpha": alpha}}
        fields = "pageBackgroundFill.solidFill.color,pageBackgroundFill.solidFill.alpha"
    else:
        fill = {"stretchedPictureFill": {"contentUrl": image_url}}
        fields = "pageBackgroundFill.stretchedPictureFill.contentUrl"
    return {
        "updatePageProperties": {
            "objectId": page_id,
            "pageProperties": {"pageBackgroundFill": fill},
            "fields": fields,
        }
    }


# ========== Page elements ==========


def create_shape(
    object_id: str, page_id: str, box: Box, shape_type: str = "TEXT_BOX"
) -> dict[str, Any]:
    """``createShape`` (``TEXT_BOX``, ``RECTANGLE``, ``ROUND_RECTANGLE``, ``ELLIPSE``...)."""
    return {
        "createShape": {
            "objectId": validate_object_id(object_id),
            "shapeType": shape_type,
            "elementProperties": box.element_properties(page_id),
        }
    }


def shape_fill(object_id: str, color: str, alpha: float = 1.0) -> dict[str, Any]:
    """``updateShapeProperties`` with a solid background fill."""
    if not 0.0 <= alpha <= 1.0:
        raise ValidationError("alpha", "must be between 0 and 1")
    return {
        "updateShapeProperties": {
            "objectId": object_id,
            "shapeProperties": {
                "shapeBackgroundFill": {"solidFill": {"color": opaque_color(color), "alpha": alpha}}
            },
            "fields": "shapeBackgroundFill.solidFill.color,shapeBackgroundFill.solidFill.alpha",
        }
    }


def create_image(object_id: str, page_id: str, url: str, box: Box) -> dict[str, Any]:
    """``createImage``. The URL must be public, PNG/JPEG/GIF, under 50 MB and 25 MP."""
    return {
        "createImage": {
            "objectId": validate_object_id(object_id),
            "url": _url(url),
            "elementProperties": box.element_properties(page_id),
        }
    }


def create_table(
    object_id: str, page_id: str, rows: int, columns: int, box: Box | None = None
) -> dict[str, Any]:
    """``createTable``. Without a box the API centers it on the page."""
    if rows < 1 or columns < 1:
        raise ValidationError("table", "a table needs at least one row and one column")
    properties = box.element_properties(page_id) if box else {"pageObjectId": page_id}
    return {
        "createTable": {
            "objectId": validate_object_id(object_id),
            "rows": rows,
            "columns": columns,
            "elementProperties": properties,
        }
    }


def create_sheets_chart(
    object_id: str,
    page_id: str,
    spreadsheet_id: str,
    chart_id: int,
    box: Box,
    linked: bool = True,
) -> dict[str, Any]:
    """``createSheetsChart``: embed a chart from a spreadsheet.

    Args:
        object_id: ID for the chart element.
        page_id: Slide to put it on.
        spreadsheet_id: Spreadsheet that holds the chart.
        chart_id: The chart's ID in that spreadsheet.
        box: Position and size, in points.
        linked: Keep it linked to the spreadsheet (refreshable with
            ``refresh_sheets_chart``); False embeds a static image.
    """
    return {
        "createSheetsChart": {
            "objectId": validate_object_id(object_id),
            "spreadsheetId": spreadsheet_id,
            "chartId": chart_id,
            "linkingMode": "LINKED" if linked else "NOT_LINKED_IMAGE",
            "elementProperties": box.element_properties(page_id),
        }
    }


def refresh_sheets_chart(object_id: str) -> dict[str, Any]:
    """``refreshSheetsChart``: pull the current data of a linked chart."""
    return {"refreshSheetsChart": {"objectId": object_id}}


def alt_text(
    object_id: str, title: str | None = None, description: str | None = None
) -> dict[str, Any]:
    """``updatePageElementAltText``: what screen readers announce for an element."""
    if title is None and description is None:
        raise ValidationError("alt_text", "give a title, a description or both")
    body: dict[str, Any] = {"objectId": object_id}
    if title is not None:
        body["title"] = title
    if description is not None:
        body["description"] = description
    return {"updatePageElementAltText": body}


def duplicate_object(object_id: str, id_map: dict[str, str] | None = None) -> dict[str, Any]:
    """``duplicateObject``. ``id_map`` names the copies (original ID -> new ID)."""
    body: dict[str, Any] = {"objectId": object_id}
    if id_map:
        body["objectIds"] = {old: validate_object_id(new) for old, new in id_map.items()}
    return {"duplicateObject": body}


def delete_object(object_id: str) -> dict[str, Any]:
    """``deleteObject``: a slide or a page element."""
    return {"deleteObject": {"objectId": object_id}}


# ========== Text ==========


def insert_text(
    object_id: str, text: str, index: int = 0, cell: tuple[int, int] | None = None
) -> dict[str, Any]:
    """``insertText`` into a shape or, with ``cell=(row, column)``, a table cell."""
    body: dict[str, Any] = {
        "objectId": object_id,
        "text": text,
        "insertionIndex": _non_negative("index", index),
    }
    if cell is not None:
        body["cellLocation"] = _cell(cell)
    return {"insertText": body}


def delete_all_text(object_id: str, cell: tuple[int, int] | None = None) -> dict[str, Any]:
    """``deleteText`` of everything in a shape or table cell.

    The API rejects it on an empty shape, so only send it when there is text.
    """
    body: dict[str, Any] = {"objectId": object_id, "textRange": {"type": "ALL"}}
    if cell is not None:
        body["cellLocation"] = _cell(cell)
    return {"deleteText": body}


def update_text_style(
    object_id: str, style: TextStyle, cell: tuple[int, int] | None = None
) -> dict[str, Any]:
    """``updateTextStyle`` over all the text of a shape or table cell."""
    body, fields = style.to_api()
    if not fields:
        raise ValidationError("style", "TextStyle sets nothing")
    request: dict[str, Any] = {
        "objectId": object_id,
        "style": body,
        "textRange": {"type": "ALL"},
        "fields": fields,
    }
    if cell is not None:
        request["cellLocation"] = _cell(cell)
    return {"updateTextStyle": request}


def paragraph_alignment(
    object_id: str, alignment: Alignment, cell: tuple[int, int] | None = None
) -> dict[str, Any]:
    """``updateParagraphStyle`` aligning every paragraph of a shape or table cell."""
    request: dict[str, Any] = {
        "objectId": object_id,
        "style": {"alignment": alignment},
        "textRange": {"type": "ALL"},
        "fields": "alignment",
    }
    if cell is not None:
        request["cellLocation"] = _cell(cell)
    return {"updateParagraphStyle": request}


def create_bullets(object_id: str, preset: str = "BULLET_DISC_CIRCLE_SQUARE") -> dict[str, Any]:
    """``createParagraphBullets`` over all the text (one bullet per line).

    ``preset`` is any ``bulletPreset``, e.g. ``"NUMBERED_DIGIT_ALPHA_ROMAN"``.
    """
    return {
        "createParagraphBullets": {
            "objectId": object_id,
            "textRange": {"type": "ALL"},
            "bulletPreset": preset,
        }
    }


def replace_all_text(
    find: str,
    replace: str,
    *,
    match_case: bool = True,
    regex: bool = False,
    page_ids: list[str] | None = None,
) -> dict[str, Any]:
    """``replaceAllText`` in every shape and table (or only on ``page_ids``)."""
    if not find:
        raise ValidationError("find", "text to find cannot be empty")
    body: dict[str, Any] = {
        "containsText": {"text": find, "matchCase": match_case, "searchByRegex": regex},
        "replaceText": replace,
    }
    if page_ids:
        body["pageObjectIds"] = list(page_ids)
    return {"replaceAllText": body}


def replace_shapes_with_image(
    find: str,
    image_url: str,
    *,
    fit: ImageFit = "CENTER_INSIDE",
    match_case: bool = True,
    page_ids: list[str] | None = None,
) -> dict[str, Any]:
    """``replaceAllShapesWithImage``: swap every shape containing ``find`` for an image.

    Args:
        find: Text the shapes to replace contain.
        image_url: Public URL of the image.
        fit: ``CENTER_INSIDE`` keeps the whole image inside the shape;
            ``CENTER_CROP`` fills the shape and crops the overflow.
        match_case: Case-sensitive match of ``find``.
        page_ids: Only on these slides (default: all).
    """
    if not find:
        raise ValidationError("find", "text to find cannot be empty")
    body: dict[str, Any] = {
        "containsText": {"text": find, "matchCase": match_case},
        "imageUrl": _url(image_url),
        "imageReplaceMethod": fit,
    }
    if page_ids:
        body["pageObjectIds"] = list(page_ids)
    return {"replaceAllShapesWithImage": body}


# ========== Helpers ==========


def _non_negative(field: str, value: int) -> int:
    if value < 0:
        raise ValidationError(field, "must be zero or positive")
    return value


def _cell(cell: tuple[int, int]) -> dict[str, int]:
    row, column = cell
    return {"rowIndex": _non_negative("row", row), "columnIndex": _non_negative("column", column)}


def _url(url: str) -> str:
    if not url.startswith(("https://", "http://")):
        raise ValidationError("url", f"{url!r} is not an http(s) URL; Slides fetches it itself")
    if len(url) > 2048:  # noqa: PLR2004 - the API's 2 KB limit
        raise ValidationError("url", "URLs are limited to 2 KB")
    return url
