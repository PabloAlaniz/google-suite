"""Slides API routes."""

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from gsuite_api.dependencies import SlidesDep
from gsuite_api.responses import download_response
from gsuite_slides import Presentation, Slide

router = APIRouter()

Layout = Literal[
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
]

EXPORT_TYPES = {
    "pdf": "application/pdf",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "odp": "application/vnd.oasis.opendocument.presentation",
    "txt": "text/plain",
}


# ========== Models ==========


class SlideResponse(BaseModel):
    """A slide: its title placeholder, all its text and speaker notes."""

    id: str
    index: int
    layout_id: str | None
    title: str | None
    text: str
    notes: str
    skipped: bool


class PresentationResponse(BaseModel):
    """A presentation and its slides; sizes in points."""

    id: str
    title: str
    url: str
    revision_id: str | None
    page_width: float | None
    page_height: float | None
    slides: list[SlideResponse]


class CreatePresentationRequest(BaseModel):
    """Title of the new presentation."""

    title: str = Field(min_length=1)


class AddSlideRequest(BaseModel):
    """A slide with a predefined layout."""

    layout: Layout = "TITLE_AND_BODY"
    title: str | None = Field(None, description="Title placeholder text")
    body: str | None = Field(None, description="Body text (subtitle on the TITLE layout)")
    index: int | None = Field(None, ge=0, description="Position (default: at the end)")
    notes: str | None = Field(None, description="Speaker notes")


class NotesRequest(BaseModel):
    """Speaker notes for a slide."""

    text: str = Field(description="New speaker notes; empty clears them")


class FromTemplateRequest(BaseModel):
    """Copy a template and fill in its placeholders."""

    template_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    replacements: dict[str, str] = Field(
        default_factory=dict, description='Text to find -> replacement, e.g. {"{{client}}": "..."}'
    )
    images: dict[str, str] = Field(
        default_factory=dict,
        description="Text to find -> public image URL replacing every shape that contains it",
    )
    folder_id: str | None = None


class BatchUpdateRequest(BaseModel):
    """Raw Slides API requests."""

    requests: list[dict[str, Any]] = Field(
        min_length=1, description="Slides API Request objects, applied atomically"
    )
    required_revision_id: str | None = Field(
        None, description="Fail if the presentation changed since this revision"
    )


def _title(slide: Slide) -> str | None:
    placeholder = slide.placeholder("TITLE") or slide.placeholder("CENTERED_TITLE")
    return placeholder.text if placeholder else None


def _presentation(deck: Presentation) -> PresentationResponse:
    return PresentationResponse(
        id=deck.id,
        title=deck.title,
        url=deck.url,
        revision_id=deck.revision_id,
        page_width=deck.page_width,
        page_height=deck.page_height,
        slides=[
            SlideResponse(
                id=s.id,
                index=s.index,
                layout_id=s.layout_id,
                title=_title(s),
                text=s.text,
                notes=s.notes,
                skipped=s.skipped,
            )
            for s in deck.slides
        ],
    )


def _get(slides: Any, presentation_id: str) -> Presentation:
    deck = slides.get(presentation_id)
    if deck is None:
        raise HTTPException(status_code=404, detail="Presentation not found")
    return deck  # type: ignore[no-any-return]


# ========== Presentations ==========


@router.post("", status_code=201)
def create_presentation(
    request: CreatePresentationRequest, slides: SlidesDep
) -> PresentationResponse:
    """Create an empty presentation."""
    return _presentation(slides.create(request.title))


@router.post("/from-template", status_code=201)
def from_template(request: FromTemplateRequest, slides: SlidesDep) -> PresentationResponse:
    """Copy a template and fill in its placeholders."""
    deck = slides.copy_from_template(
        request.template_id,
        request.title,
        replacements=request.replacements,
        images=request.images,
        folder_id=request.folder_id,
    )
    return _presentation(deck)


@router.get("/{presentation_id}")
def get_presentation(presentation_id: str, slides: SlidesDep) -> PresentationResponse:
    """A presentation's slides, text and speaker notes."""
    return _presentation(_get(slides, presentation_id))


@router.get("/{presentation_id}/export")
def export_presentation(
    presentation_id: str,
    slides: SlidesDep,
    format: Literal["pdf", "pptx", "odp", "txt"] = Query("pdf"),
) -> Any:
    """Download the presentation."""
    content = slides.export(presentation_id, format)
    return download_response(content, f"{presentation_id}.{format}", EXPORT_TYPES[format])


@router.post("/{presentation_id}:batchUpdate")
def batch_update(
    presentation_id: str, request: BatchUpdateRequest, slides: SlidesDep
) -> dict[str, Any]:
    """Apply raw Slides API requests in one atomic update."""
    result = slides.batch_update(presentation_id, request.requests, request.required_revision_id)
    return {
        "presentation_id": result.presentation_id,
        "revision_id": result.revision_id,
        "replies": result.replies,
    }


# ========== Slides ==========


@router.post("/{presentation_id}/slides", status_code=201)
def add_slide(presentation_id: str, request: AddSlideRequest, slides: SlidesDep) -> dict[str, Any]:
    """Add a slide with a predefined layout."""
    with slides.batch(presentation_id) as batch:
        slide_id = batch.add_slide(
            request.layout, index=request.index, title=request.title, body=request.body
        )
    if request.notes:
        slides.set_speaker_notes(presentation_id, slide_id, request.notes)
    return {"id": slide_id, "presentation_id": presentation_id}


@router.put("/{presentation_id}/slides/{slide_id}/notes")
def set_notes(
    presentation_id: str, slide_id: str, request: NotesRequest, slides: SlidesDep
) -> dict[str, Any]:
    """Replace the speaker notes of a slide."""
    slides.set_speaker_notes(presentation_id, slide_id, request.text)
    return {"id": slide_id, "notes": request.text}


@router.get("/{presentation_id}/slides/{slide_id}/thumbnail")
def thumbnail(
    presentation_id: str,
    slide_id: str,
    slides: SlidesDep,
    size: Literal["SMALL", "MEDIUM", "LARGE", "WIDTH2000_PX"] = Query("MEDIUM"),
) -> dict[str, Any]:
    """URL of a PNG rendering of the slide (valid for about 30 minutes)."""
    thumb = slides.thumbnail(presentation_id, slide_id, size=size)
    return {"url": thumb.url, "width": thumb.width, "height": thumb.height}
