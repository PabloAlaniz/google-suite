"""Batch: collect edits and apply them in one ``batchUpdate``."""

from __future__ import annotations

from collections.abc import Callable
from types import TracebackType
from typing import Any

from gsuite_core.exceptions import ValidationError
from gsuite_slides import requests as rq
from gsuite_slides.presentation import BatchResult
from gsuite_slides.requests import Alignment, ImageFit, TextStyle
from gsuite_slides.units import Box

Sender = Callable[[list[dict[str, Any]], "str | None"], BatchResult]


class Batch:
    r"""Edits to one presentation, sent together when the batch is executed.

    The API applies a batch atomically: if one request is invalid, none is
    applied. Methods that create something return its object ID right away
    (IDs are generated here), so later calls in the same batch can refer to it.

    Example:
        with slides.batch(presentation.id) as b:
            slide = b.add_slide("TITLE_AND_BODY", placeholders={
                "TITLE": "Quarterly report",
                "BODY": "Revenue\nCosts\nOutlook",
            })
            b.add_text(slide, "Draft", Box(600, 20, 100, 30),
                       style=TextStyle(bold=True, color="#d93025"))

    Leaving the ``with`` block sends the batch; an exception inside it
    discards the batch instead. Without ``with``, call :meth:`execute`.
    """

    def __init__(
        self, send: Sender, presentation_id: str, required_revision_id: str | None = None
    ) -> None:
        self._send = send
        self.presentation_id = presentation_id
        self.required_revision_id = required_revision_id
        self.requests: list[dict[str, Any]] = []
        self.result: BatchResult | None = None

    def __len__(self) -> int:
        return len(self.requests)

    def __enter__(self) -> Batch:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if exc_type is None:
            self.execute()

    def execute(self) -> BatchResult:
        """Send the collected requests. An empty batch makes no API call."""
        if self.result is not None:
            raise ValidationError("batch", "this batch was already executed")
        if not self.requests:
            self.result = BatchResult(self.presentation_id, self.required_revision_id)
        else:
            self.result = self._send(self.requests, self.required_revision_id)
        return self.result

    def add(self, *requests: dict[str, Any]) -> Batch:
        """Append raw ``Request`` dicts (see :mod:`gsuite_slides.requests`)."""
        self.requests.extend(requests)
        return self

    # ========== Slides ==========

    def add_slide(
        self,
        layout: str = "BLANK",
        *,
        layout_id: str | None = None,
        index: int | None = None,
        placeholders: dict[str, str] | None = None,
        title: str | None = None,
        body: str | None = None,
        slide_id: str | None = None,
    ) -> str:
        """Add a slide and return its ID.

        Args:
            layout: Predefined layout: ``BLANK``, ``TITLE``, ``TITLE_AND_BODY``,
                ``SECTION_HEADER``, ``TITLE_ONLY``, ``BIG_NUMBER``...
            layout_id: One of the presentation's own layouts (wins over ``layout``).
            index: Zero-based position (default: at the end).
            placeholders: Text for the layout's placeholders, by type: ``TITLE``
                and ``BODY`` (``TITLE_AND_BODY``), ``CENTERED_TITLE`` and
                ``SUBTITLE`` (``TITLE``)... The layout must have them, or the
                API rejects the batch.
            title: Shortcut for the title placeholder (``CENTERED_TITLE`` on
                the ``TITLE`` layout, ``TITLE`` elsewhere).
            body: Shortcut for the body placeholder (``SUBTITLE`` on the
                ``TITLE`` layout, ``BODY`` elsewhere).
            slide_id: ID for the new slide (default: a generated one).
        """
        slide_id = rq.validate_object_id(slide_id) if slide_id else rq.new_object_id("slide")
        placeholders = dict(placeholders or {})
        cover = layout_id is None and layout == "TITLE"
        if title is not None:
            placeholders["CENTERED_TITLE" if cover else "TITLE"] = title
        if body is not None:
            placeholders["SUBTITLE" if cover else "BODY"] = body
        if placeholders and layout_id is None and layout == "BLANK":
            raise ValidationError("layout", "the BLANK layout has no placeholders to fill")
        ids = {kind: rq.new_object_id(kind.lower()) for kind in placeholders}
        self.add(
            rq.create_slide(slide_id, layout, layout_id=layout_id, index=index, placeholder_ids=ids)
        )
        for kind, text in placeholders.items():
            if text:
                self.add(rq.insert_text(ids[kind], text))
        return slide_id

    def duplicate(self, object_id: str) -> str:
        """Duplicate a slide or element (placed right after it); returns the copy's ID."""
        new_id = rq.new_object_id("copy")
        self.add(rq.duplicate_object(object_id, {object_id: new_id}))
        return new_id

    def move_slides(self, slide_ids: list[str], index: int) -> None:
        """Move slides, kept in their current order, to ``index``."""
        self.add(rq.update_slides_position(slide_ids, index))

    def skip_slide(self, slide_id: str, skipped: bool = True) -> None:
        """Hide (or show again) a slide when presenting."""
        self.add(rq.set_skipped(slide_id, skipped))

    def set_background(
        self,
        slide_id: str,
        *,
        color: str | None = None,
        image_url: str | None = None,
        alpha: float = 1.0,
    ) -> None:
        """Solid color (hex) or a public image URL stretched over the slide."""
        self.add(rq.page_background(slide_id, color=color, image_url=image_url, alpha=alpha))

    def delete(self, object_id: str) -> None:
        """Delete a slide or an element."""
        self.add(rq.delete_object(object_id))

    # ========== Elements ==========

    def add_text(
        self,
        slide_id: str,
        text: str,
        box: Box,
        *,
        style: TextStyle | None = None,
        align: Alignment | None = None,
        bullets: bool | str = False,
    ) -> str:
        """Add a text box; returns its ID.

        Args:
            slide_id: Slide to put it on.
            text: Its text; newlines start new paragraphs.
            box: Position and size, in points.
            style: Formatting for all the text.
            align: ``START``, ``CENTER``, ``END`` or ``JUSTIFIED``.
            bullets: True for a bulleted list (one item per line), or a
                ``bulletPreset`` name such as ``"NUMBERED_DIGIT_ALPHA_ROMAN"``.
        """
        object_id = rq.new_object_id("text")
        self.add(rq.create_shape(object_id, slide_id, box, "TEXT_BOX"))
        self._write_text(object_id, text, style, align, bullets)
        return object_id

    def add_shape(
        self,
        slide_id: str,
        box: Box,
        shape_type: str = "RECTANGLE",
        *,
        fill: str | None = None,
        text: str | None = None,
        style: TextStyle | None = None,
        align: Alignment | None = None,
    ) -> str:
        """Add a shape (``RECTANGLE``, ``ROUND_RECTANGLE``, ``ELLIPSE``...); returns its ID."""
        object_id = rq.new_object_id("shape")
        self.add(rq.create_shape(object_id, slide_id, box, shape_type))
        if fill is not None:
            self.add(rq.shape_fill(object_id, fill))
        if text:
            self._write_text(object_id, text, style, align, False)
        return object_id

    def add_image(
        self,
        slide_id: str,
        url: str,
        box: Box,
        *,
        alt_text: str | None = None,
    ) -> str:
        """Add an image from a public URL (PNG, JPEG or GIF; under 50 MB); returns its ID.

        Slides fetches the URL once and keeps a copy. The image is scaled to
        fit the box, keeping its aspect ratio.
        """
        object_id = rq.new_object_id("image")
        self.add(rq.create_image(object_id, slide_id, url, box))
        if alt_text:
            self.add(rq.alt_text(object_id, description=alt_text))
        return object_id

    def add_table(
        self,
        slide_id: str,
        rows: list[list[str]],
        box: Box | None = None,
        *,
        header_style: TextStyle | None = None,
    ) -> str:
        """Add a table filled with ``rows`` (all rows as long as the longest); returns its ID.

        Args:
            slide_id: Slide to put it on.
            rows: Cell texts, row by row; empty cells are left blank.
            box: Where to put it; without one, Slides centers it on the page.
            header_style: Formatting for the cells of the first row.
        """
        if not rows or not any(rows):
            raise ValidationError("rows", "a table needs at least one cell")
        columns = max(len(row) for row in rows)
        object_id = rq.new_object_id("table")
        self.add(rq.create_table(object_id, slide_id, len(rows), columns, box))
        for r, row in enumerate(rows):
            for c, value in enumerate(row):
                if value == "" or value is None:
                    continue
                self.add(rq.insert_text(object_id, str(value), cell=(r, c)))
                if r == 0 and header_style is not None:
                    self.add(rq.update_text_style(object_id, header_style, cell=(r, c)))
        return object_id

    def add_chart(
        self,
        slide_id: str,
        spreadsheet_id: str,
        chart_id: int,
        box: Box,
        *,
        linked: bool = True,
    ) -> str:
        """Embed a chart from a Google Sheets spreadsheet; returns its ID.

        Create the chart with ``gsuite_sheets`` (``Worksheet.add_chart``
        returns ``chart_id``). A linked chart can be refreshed later with
        :meth:`refresh_chart`; ``linked=False`` embeds a static image.
        """
        object_id = rq.new_object_id("chart")
        self.add(rq.create_sheets_chart(object_id, slide_id, spreadsheet_id, chart_id, box, linked))
        return object_id

    def refresh_chart(self, chart_object_id: str) -> None:
        """Update a linked chart with the spreadsheet's current data."""
        self.add(rq.refresh_sheets_chart(chart_object_id))

    def set_alt_text(
        self, object_id: str, title: str | None = None, description: str | None = None
    ) -> None:
        """Alt text read by screen readers."""
        self.add(rq.alt_text(object_id, title, description))

    def set_text(
        self,
        object_id: str,
        text: str,
        *,
        style: TextStyle | None = None,
        align: Alignment | None = None,
        clear: bool = True,
    ) -> None:
        """Write into an existing shape or placeholder.

        Args:
            object_id: The shape or placeholder.
            text: Its new text.
            style: Formatting for all the text.
            align: ``START``, ``CENTER``, ``END`` or ``JUSTIFIED``.
            clear: Delete its current text first. Pass False for a shape you
                know is empty: the API rejects deleting text from an empty shape.
        """
        if clear:
            self.add(rq.delete_all_text(object_id))
        self._write_text(object_id, text, style, align, False)

    # ========== Templates ==========

    def replace_text(
        self,
        find: str,
        replace: str,
        *,
        match_case: bool = True,
        slide_ids: list[str] | None = None,
    ) -> None:
        """Replace text everywhere (or only on ``slide_ids``), e.g. ``{{name}}`` placeholders."""
        self.add(rq.replace_all_text(find, replace, match_case=match_case, page_ids=slide_ids))

    def replace_shapes_with_image(
        self,
        find: str,
        image_url: str,
        *,
        fit: ImageFit = "CENTER_INSIDE",
        match_case: bool = True,
        slide_ids: list[str] | None = None,
    ) -> None:
        """Replace every shape whose text contains ``find`` with an image from a public URL."""
        self.add(
            rq.replace_shapes_with_image(
                find, image_url, fit=fit, match_case=match_case, page_ids=slide_ids
            )
        )

    # ========== Helpers ==========

    def _write_text(
        self,
        object_id: str,
        text: str,
        style: TextStyle | None,
        align: Alignment | None,
        bullets: bool | str,
    ) -> None:
        if not text:
            return
        self.add(rq.insert_text(object_id, text))
        if style is not None:
            self.add(rq.update_text_style(object_id, style))
        if align is not None:
            self.add(rq.paragraph_alignment(object_id, align))
        if bullets:
            preset = bullets if isinstance(bullets, str) else "BULLET_DISC_CIRCLE_SQUARE"
            self.add(rq.create_bullets(object_id, preset))
