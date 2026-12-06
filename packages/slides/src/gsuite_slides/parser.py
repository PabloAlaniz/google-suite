"""Convert Slides API resources to entities.

Parsing is lenient: unknown or missing fields become ``None`` rather than
errors, so a presentation built by a newer editor still loads.
"""

from __future__ import annotations

from typing import Any

from gsuite_core.exceptions import ValidationError
from gsuite_slides.presentation import (
    BatchResult,
    Layout,
    PageElement,
    Presentation,
    Slide,
    Thumbnail,
)
from gsuite_slides.units import Box, to_points

_ELEMENT_KINDS = {
    "shape": "shape",
    "image": "image",
    "table": "table",
    "sheetsChart": "sheets_chart",
    "line": "line",
    "video": "video",
    "elementGroup": "group",
    "wordArt": "word_art",
    "speakerSpotlight": "speaker_spotlight",
}


def text_of(text_content: dict[str, Any] | None) -> str:
    """Plain text of a ``TextContent`` (without the final paragraph newline)."""
    if not isinstance(text_content, dict):
        return ""
    elements = text_content.get("textElements")
    if not isinstance(elements, list):
        return ""
    parts: list[str] = []
    for element in elements:
        if not isinstance(element, dict):
            continue
        run = element.get("textRun") or element.get("autoText")
        if isinstance(run, dict) and isinstance(run.get("content"), str):
            parts.append(run["content"])
    text = "".join(parts)
    return text.removesuffix("\n")


def element_box(element: dict[str, Any]) -> Box | None:
    """Position and size of a page element in points, or None if unknown or degenerate.

    The rendered size is the intrinsic size scaled by the transform.
    """
    size = element.get("size") or {}
    transform = element.get("transform") or {}
    width = to_points(size.get("width"))
    height = to_points(size.get("height"))
    if width is None or height is None:
        return None
    unit = transform.get("unit", "EMU")
    x = to_points({"magnitude": transform.get("translateX", 0), "unit": unit}) or 0.0
    y = to_points({"magnitude": transform.get("translateY", 0), "unit": unit}) or 0.0
    try:
        return Box(
            x=x,
            y=y,
            width=width * abs(float(transform.get("scaleX", 1))),
            height=height * abs(float(transform.get("scaleY", 1))),
        )
    except (ValidationError, TypeError, ValueError):
        return None  # lines have no height, for instance


def _table_text(table: dict[str, Any]) -> str:
    rows = []
    for row in table.get("tableRows") or []:
        cells = [text_of(cell.get("text")) for cell in row.get("tableCells") or []]
        rows.append("\t".join(cells))
    return "\n".join(rows).strip()


class SlidesParser:
    """Turns API dicts into entities."""

    @staticmethod
    def parse_element(data: dict[str, Any]) -> PageElement:
        """A ``PageElement`` resource as an entity (unknown kinds become ``"unknown"``)."""
        kind = next((name for key, name in _ELEMENT_KINDS.items() if key in data), "unknown")
        text: str | None = None
        placeholder: str | None = None
        shape_type: str | None = None
        if kind == "shape":
            shape = data["shape"]
            text = text_of(shape.get("text")) or None
            placeholder = (shape.get("placeholder") or {}).get("type")
            shape_type = shape.get("shapeType")
        elif kind == "image":
            placeholder = (data["image"].get("placeholder") or {}).get("type")
        elif kind == "table":
            text = _table_text(data["table"]) or None
        return PageElement(
            id=data.get("objectId", ""),
            kind=kind,
            box=element_box(data),
            text=text,
            placeholder=placeholder,
            shape_type=shape_type,
            title=data.get("title"),
            description=data.get("description"),
            raw=data,
        )

    @classmethod
    def parse_slide(cls, data: dict[str, Any], index: int) -> Slide:
        """A slide ``Page`` at position ``index``, with its speaker notes."""
        properties = data.get("slideProperties") or {}
        notes_page = properties.get("notesPage") or {}
        notes_id = (notes_page.get("notesProperties") or {}).get("speakerNotesObjectId")
        notes = ""
        if notes_id:
            for element in notes_page.get("pageElements") or []:
                if element.get("objectId") == notes_id:
                    notes = text_of((element.get("shape") or {}).get("text"))
                    break
        return Slide(
            id=data.get("objectId", ""),
            index=index,
            layout_id=properties.get("layoutObjectId"),
            elements=[cls.parse_element(e) for e in data.get("pageElements") or []],
            notes=notes,
            notes_id=notes_id,
            skipped=bool(properties.get("isSkipped", False)),
            raw=data,
        )

    @staticmethod
    def parse_layout(data: dict[str, Any]) -> Layout:
        """A layout ``Page``."""
        properties = data.get("layoutProperties") or {}
        return Layout(
            id=data.get("objectId", ""),
            name=properties.get("name"),
            display_name=properties.get("displayName"),
            raw=data,
        )

    @classmethod
    def parse_presentation(cls, data: dict[str, Any]) -> Presentation:
        """A ``Presentation`` resource, with its slides and layouts."""
        page_size = data.get("pageSize") or {}
        return Presentation(
            id=data.get("presentationId", ""),
            title=data.get("title", ""),
            revision_id=data.get("revisionId"),
            locale=data.get("locale"),
            page_width=to_points(page_size.get("width")),
            page_height=to_points(page_size.get("height")),
            slides=[cls.parse_slide(s, i) for i, s in enumerate(data.get("slides") or [])],
            layouts=[cls.parse_layout(lay) for lay in data.get("layouts") or []],
            raw=data,
        )

    @staticmethod
    def parse_thumbnail(data: dict[str, Any]) -> Thumbnail:
        """A ``Thumbnail`` resource."""
        return Thumbnail(
            url=data.get("contentUrl", ""),
            width=int(data.get("width", 0)),
            height=int(data.get("height", 0)),
        )

    @staticmethod
    def parse_batch(data: dict[str, Any], presentation_id: str) -> BatchResult:
        """A ``BatchUpdatePresentationResponse``."""
        return BatchResult(
            presentation_id=data.get("presentationId", presentation_id),
            revision_id=(data.get("writeControl") or {}).get("requiredRevisionId"),
            replies=list(data.get("replies") or []),
            raw=data,
        )
