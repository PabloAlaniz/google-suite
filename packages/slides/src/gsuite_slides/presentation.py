"""Presentation, Slide and PageElement entities."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from gsuite_slides.units import Box


@dataclass
class Layout:
    """A layout of the presentation's masters (usable with ``layout_id``)."""

    id: str
    name: str | None = None
    display_name: str | None = None

    raw: dict[str, Any] = field(default_factory=dict, repr=False)


@dataclass
class PageElement:
    """Something on a slide: a shape (text boxes too), image, table, chart...

    Attributes:
        kind: ``shape``, ``image``, ``table``, ``sheets_chart``, ``line``,
            ``video``, ``group``, ``word_art`` or ``speaker_spotlight``.
        box: Where it sits, in points (None when the API reports no size).
        text: Plain text of a shape, or of a table's cells (one row per
            line, cells separated by tabs).
        placeholder: Placeholder type (``TITLE``, ``BODY``...) if it is one.
    """

    id: str
    kind: str
    box: Box | None = None
    text: str | None = None
    placeholder: str | None = None
    shape_type: str | None = None
    title: str | None = None
    description: str | None = None

    raw: dict[str, Any] = field(default_factory=dict, repr=False)


@dataclass
class Slide:
    """A slide, with its elements and speaker notes."""

    id: str
    index: int
    layout_id: str | None = None
    elements: list[PageElement] = field(default_factory=list)
    notes: str = ""
    notes_id: str | None = None
    skipped: bool = False

    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @property
    def text(self) -> str:
        """The text of every element, in page order, one element per line."""
        return "\n".join(e.text for e in self.elements if e.text)

    def placeholder(self, kind: str) -> PageElement | None:
        """The first placeholder of a type (``"TITLE"``, ``"BODY"``...), if any."""
        return next((e for e in self.elements if e.placeholder == kind), None)


@dataclass
class Presentation:
    """A Google Slides presentation.

    Sizes are in points; a default 16:9 page is 720 x 405.
    """

    id: str
    title: str
    revision_id: str | None = None
    locale: str | None = None
    page_width: float | None = None
    page_height: float | None = None
    slides: list[Slide] = field(default_factory=list)
    layouts: list[Layout] = field(default_factory=list)

    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @property
    def url(self) -> str:
        """Link to open the presentation in the Slides editor."""
        return f"https://docs.google.com/presentation/d/{self.id}/edit"

    def slide(self, slide_id: str) -> Slide | None:
        """A slide by ID, or None."""
        return next((s for s in self.slides if s.id == slide_id), None)

    def layout(self, name: str) -> Layout | None:
        """A layout by name or display name (e.g. ``"TITLE_AND_BODY"``, ``"Title and body"``)."""
        return next((lay for lay in self.layouts if name in (lay.name, lay.display_name)), None)


@dataclass
class Thumbnail:
    """A rendered PNG of a slide. ``url`` expires after about 30 minutes."""

    url: str
    width: int
    height: int


@dataclass
class BatchResult:
    """What ``presentations.batchUpdate`` returned.

    Attributes:
        replies: One entry per request sent, in order (empty dicts for
            requests that have no reply).
        revision_id: Revision after the update; pass it as
            ``required_revision_id`` to the next batch to detect concurrent edits.
    """

    presentation_id: str
    revision_id: str | None = None
    replies: list[dict[str, Any]] = field(default_factory=list)

    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @property
    def occurrences_changed(self) -> int:
        """Total text replacements made by the ``replaceAllText`` requests."""
        return sum(r.get("replaceAllText", {}).get("occurrencesChanged", 0) for r in self.replies)
