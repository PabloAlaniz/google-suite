"""Slides tools: read, build and fill presentations."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field

from gsuite_mcp.services import Services
from gsuite_mcp.tools._common import (
    DESTRUCTIVE,
    READ,
    WRITE,
    ToolDecorator,
)

if TYPE_CHECKING:
    # Imported lazily (through Services) so the server still starts next to an
    # older gsuite-sdk without gsuite_slides
    from gsuite_slides import Presentation, Slide

Layout = Literal[
    "TITLE",
    "TITLE_AND_BODY",
    "TITLE_ONLY",
    "SECTION_HEADER",
    "SECTION_TITLE_AND_DESCRIPTION",
    "MAIN_POINT",
    "BIG_NUMBER",
    "ONE_COLUMN_TEXT",
    "TITLE_AND_TWO_COLUMNS",
    "CAPTION_ONLY",
    "BLANK",
]


class SlideSpec(BaseModel):
    """One slide to add."""

    title: str | None = None
    body: str | None = Field(None, description="Body text; one bullet per line on TITLE_AND_BODY")
    layout: Layout = "TITLE_AND_BODY"
    notes: str | None = Field(None, description="Speaker notes")


def _title(slide: Slide) -> str | None:
    placeholder = slide.placeholder("TITLE") or slide.placeholder("CENTERED_TITLE")
    return placeholder.text if placeholder else None


def _summary(deck: Presentation) -> dict[str, Any]:
    return {
        "id": deck.id,
        "title": deck.title,
        "url": deck.url,
        "slides": [
            {
                "id": s.id,
                "index": s.index,
                "title": _title(s),
                "text": s.text,
                "notes": s.notes,
            }
            for s in deck.slides
        ],
    }


def _add_slides(
    svc: Services, presentation_id: str, specs: list[SlideSpec], index: int | None
) -> None:
    """Add the slides in one batch, then their speaker notes in another."""
    notes: dict[str, str] = {}
    with svc.slides.batch(presentation_id) as batch:
        for offset, spec in enumerate(specs):
            slide_id = batch.add_slide(
                spec.layout,
                index=None if index is None else index + offset,
                title=spec.title,
                body=spec.body,
            )
            if spec.notes:
                notes[slide_id] = spec.notes
    if notes:
        svc.slides.set_notes(presentation_id, notes)


def _loaded(svc: Services, presentation_id: str) -> Presentation:
    deck = svc.slides.get(presentation_id)
    if deck is None:
        raise ToolError(f"No presentation {presentation_id}")
    return deck


def _create(svc: Services, title: str, specs: list[SlideSpec]) -> Presentation:
    """A new presentation; with specs, they replace the empty slide it starts with."""
    deck = svc.slides.create(title)
    if not specs:
        return deck
    empty = [s.id for s in deck.slides]
    _add_slides(svc, deck.id, specs, None)
    if empty:
        with svc.slides.batch(deck.id) as batch:
            for slide_id in empty:
                batch.delete(slide_id)
    return _loaded(svc, deck.id)


def _replace_text(
    svc: Services, presentation_id: str, replacements: dict[str, str], match_case: bool
) -> int:
    if not replacements:
        raise ToolError("Give at least one replacement")
    with svc.slides.batch(presentation_id) as batch:
        for find, replace in replacements.items():
            batch.replace_text(find, replace, match_case=match_case)
    return batch.result.occurrences_changed if batch.result else 0


def register(tool: ToolDecorator, svc: Services) -> None:
    """Register the slides tools on the server."""

    @tool(READ)
    def slides_get(presentation_id: str) -> dict[str, Any]:
        """A presentation's slides: IDs, titles, all their text and speaker notes."""
        return _summary(_loaded(svc, presentation_id))

    @tool(WRITE)
    def slides_create(title: str, slides: list[SlideSpec] | None = None) -> dict[str, Any]:
        """Create a presentation, optionally with slides (title, body, layout, notes).

        With `slides`, they replace the empty title slide a new presentation starts with.
        """
        return _summary(_create(svc, title, slides or []))

    @tool(WRITE)
    def slides_add(
        presentation_id: str, slides: list[SlideSpec], index: int | None = None
    ) -> dict[str, Any]:
        """Add slides (title, body, layout, notes) at `index` (0-based; default: at the end)."""
        if not slides:
            raise ToolError("Give at least one slide")
        _add_slides(svc, presentation_id, slides, index)
        return _summary(_loaded(svc, presentation_id))

    @tool(WRITE)
    def slides_from_template(
        template_id: str,
        title: str,
        replacements: dict[str, str] | None = None,
        images: dict[str, str] | None = None,
        folder_id: str | None = None,
    ) -> dict[str, Any]:
        """Copy a template presentation and fill in its placeholders.

        `replacements` maps text such as "{{client}}" to its value; `images` maps
        text to a public image URL that replaces every shape containing it.
        """
        deck = svc.slides.copy_from_template(
            template_id, title, replacements=replacements, images=images, folder_id=folder_id
        )
        return _summary(deck)

    @tool(DESTRUCTIVE)
    def slides_replace_text(
        presentation_id: str, replacements: dict[str, str], match_case: bool = True
    ) -> dict[str, Any]:
        """Replace text on every slide (find -> replacement). Returns how many changed."""
        return {
            "occurrences_changed": _replace_text(svc, presentation_id, replacements, match_case)
        }

    @tool(READ)
    def slides_thumbnail(
        presentation_id: str,
        slide_id: str,
        size: Literal["SMALL", "MEDIUM", "LARGE"] = "MEDIUM",
    ) -> dict[str, Any]:
        """URL of a PNG image of one slide (valid for about 30 minutes)."""
        thumb = svc.slides.thumbnail(presentation_id, slide_id, size=size)
        return {"url": thumb.url, "width": thumb.width, "height": thumb.height}
