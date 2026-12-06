"""Slides client - high-level interface."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Literal

from gsuite_core import GoogleAuth, execute
from gsuite_core.exceptions import NotFoundError, ValidationError
from gsuite_core.service import GoogleService
from gsuite_slides import requests as rq
from gsuite_slides.batch import Batch
from gsuite_slides.parser import SlidesParser
from gsuite_slides.presentation import BatchResult, Presentation, Thumbnail

if TYPE_CHECKING:
    from gsuite_drive import Drive

logger = logging.getLogger(__name__)

ThumbnailSize = Literal["SMALL", "MEDIUM", "LARGE", "WIDTH2000_PX"]


class Slides:
    r"""High-level Google Slides client.

    Example:
        auth = GoogleAuth()          # the default login (Drive scope) is enough
        auth.authenticate()

        slides = Slides(auth)
        deck = slides.create("Quarterly report")

        with slides.batch(deck.id) as b:
            cover = b.add_slide("TITLE", placeholders={
                "CENTERED_TITLE": "Quarterly report", "SUBTITLE": "Q3",
            })
            body = b.add_slide("TITLE_AND_BODY", placeholders={
                "TITLE": "Highlights", "BODY": "Revenue up\nCosts down",
            })

        pdf = slides.export(deck.id, "pdf")

    Copying a template and filling ``{{placeholders}}`` is one call:
    :meth:`copy_from_template`.
    """

    service = GoogleService("slides", "v1")

    def __init__(self, auth: GoogleAuth):
        self.auth = auth
        self._drive: Drive | None = None

    @property
    def drive(self) -> Drive:
        """The Drive client used to copy, export, share and delete presentations."""
        if self._drive is None:
            from gsuite_drive import Drive  # noqa: PLC0415 - only for file operations

            self._drive = Drive(self.auth)
        return self._drive

    @drive.setter
    def drive(self, value: Drive) -> None:
        self._drive = value

    # ========== Presentations ==========

    def create(self, title: str) -> Presentation:
        """Create an empty presentation (one title slide, Slides' default theme)."""
        if not title.strip():
            raise ValidationError("title", "Presentation title cannot be empty")
        data = execute(
            self.service.presentations().create(body={"title": title}),
            "slides",
            "presentation",
            title,
        )
        logger.info("Created presentation %s", data.get("presentationId"))
        return SlidesParser.parse_presentation(data)

    def get(self, presentation_id: str) -> Presentation | None:
        """A presentation with its slides and layouts, or None if it doesn't exist."""
        try:
            data = execute(
                self.service.presentations().get(presentationId=presentation_id),
                "slides",
                "presentation",
                presentation_id,
            )
        except NotFoundError:
            return None
        return SlidesParser.parse_presentation(data)

    def copy_from_template(
        self,
        template_id: str,
        title: str,
        replacements: dict[str, str] | None = None,
        images: dict[str, str] | None = None,
        folder_id: str | None = None,
        match_case: bool = True,
    ) -> Presentation:
        """Copy a template presentation and fill it in.

        Args:
            template_id: Presentation to copy.
            title: Name of the copy.
            replacements: Text to find -> replacement, e.g.
                ``{"{{client}}": "Example Corp"}``. Applied to every slide.
            images: Text to find -> public image URL. Every shape containing
                the text is replaced with the image, fitted inside it.
            folder_id: Drive folder for the copy (default: next to the template).
            match_case: Case-sensitive matching for both.

        Returns:
            The filled copy.
        """
        copy = self.drive.copy(template_id, name=title, parent_id=folder_id)
        batch = self.batch(copy.id)
        for find, replace in (replacements or {}).items():
            batch.replace_text(find, replace, match_case=match_case)
        for find, url in (images or {}).items():
            batch.replace_shapes_with_image(find, url, match_case=match_case)
        batch.execute()
        presentation = self.get(copy.id)
        if presentation is None:  # pragma: no cover - just created
            raise NotFoundError("slides", "presentation", copy.id)
        return presentation

    def export(self, presentation_id: str, format: str = "pdf") -> bytes:
        """Export as ``pdf``, ``pptx``, ``odp``, ``txt``... (Drive caps exports at 10 MB)."""
        return self.drive.export(presentation_id, format)

    def share(
        self, presentation_id: str, email: str, role: str = "reader", notify: bool = True
    ) -> bool:
        """Share with someone (``reader``, ``commenter`` or ``writer``). False if not found."""
        return self.drive.share(presentation_id, email, role=role, notify=notify)

    def delete(self, presentation_id: str) -> bool:
        """Move a presentation to the trash. False if it didn't exist."""
        return self.drive.trash(presentation_id)

    # ========== Editing ==========

    def batch(self, presentation_id: str, required_revision_id: str | None = None) -> Batch:
        """Collect edits for one presentation and apply them in a single request.

        Args:
            presentation_id: The presentation to edit.
            required_revision_id: Fail with an error instead of applying the
                batch if the presentation changed since this revision (from
                ``Presentation.revision_id`` or a previous ``BatchResult``).
        """
        return Batch(
            lambda reqs, revision: self.batch_update(presentation_id, reqs, revision),
            presentation_id,
            required_revision_id,
        )

    def batch_update(
        self,
        presentation_id: str,
        requests: list[dict[str, Any]],
        required_revision_id: str | None = None,
    ) -> BatchResult:
        """Send raw ``Request`` dicts in one ``batchUpdate`` (all or nothing)."""
        if not requests:
            raise ValidationError("requests", "Nothing to update")
        body: dict[str, Any] = {"requests": requests}
        if required_revision_id:
            body["writeControl"] = {"requiredRevisionId": required_revision_id}
        data = execute(
            self.service.presentations().batchUpdate(presentationId=presentation_id, body=body),
            "slides",
            "presentation",
            presentation_id,
        )
        return SlidesParser.parse_batch(data, presentation_id)

    def set_speaker_notes(self, presentation_id: str, slide_id: str, text: str) -> None:
        """Replace the speaker notes of a slide (an empty string clears them)."""
        self.set_notes(presentation_id, {slide_id: text})

    def set_notes(self, presentation_id: str, notes: dict[str, str]) -> None:
        """Replace the speaker notes of several slides (slide ID -> text) in one update.

        Raises:
            NotFoundError: The presentation or one of the slides doesn't exist.
        """
        presentation = self.get(presentation_id)
        if presentation is None:
            raise NotFoundError("slides", "presentation", presentation_id)
        batch = self.batch(presentation_id, presentation.revision_id)
        for slide_id, text in notes.items():
            slide = presentation.slide(slide_id)
            if slide is None or slide.notes_id is None:
                raise NotFoundError("slides", "slide", slide_id)
            if slide.notes:
                batch.add(rq.delete_all_text(slide.notes_id))
            if text:
                batch.add(rq.insert_text(slide.notes_id, text))
        batch.execute()

    # ========== Rendering ==========

    def thumbnail(
        self, presentation_id: str, slide_id: str, size: ThumbnailSize = "MEDIUM"
    ) -> Thumbnail:
        """A PNG rendering of a slide (MEDIUM is 800 px wide). The URL lasts ~30 minutes.

        Thumbnails count as expensive reads against the Slides quota.
        """
        data = execute(
            self.service.presentations()
            .pages()
            .getThumbnail(
                presentationId=presentation_id,
                pageObjectId=slide_id,
                thumbnailProperties_thumbnailSize=size,
            ),
            "slides",
            "slide",
            slide_id,
        )
        return SlidesParser.parse_thumbnail(data)
