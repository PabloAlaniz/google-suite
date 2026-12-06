"""Slides REST routes with a mocked client."""

import pytest

from gsuite_core.exceptions import NotFoundError, ValidationError
from gsuite_slides import Batch, BatchResult, PageElement, Presentation, Slide, Thumbnail

DECK = Presentation(
    id="deck1",
    title="Quarterly report",
    revision_id="rev-1",
    page_width=720,
    page_height=405,
    slides=[
        Slide(
            id="s1",
            index=0,
            layout_id="layout_1",
            elements=[PageElement(id="t", kind="shape", text="Q3", placeholder="CENTERED_TITLE")],
            notes="Hi",
        )
    ],
)


@pytest.fixture
def slides(services):
    client = services["slides"]
    client.batch.side_effect = lambda pid, *a: Batch(
        lambda reqs, rev: BatchResult(pid, replies=[{} for _ in reqs]), pid
    )
    return client


def test_create_and_get(client, slides):
    slides.create.return_value = DECK
    response = client.post("/slides", json={"title": "Quarterly report"})
    assert response.status_code == 201
    body = response.json()
    assert body["url"] == DECK.url
    assert body["slides"][0] == {
        "id": "s1",
        "index": 0,
        "layout_id": "layout_1",
        "title": "Q3",
        "text": "Q3",
        "notes": "Hi",
        "skipped": False,
    }
    assert client.post("/slides", json={"title": ""}).status_code == 422

    slides.get.return_value = DECK
    assert client.get("/slides/deck1").json()["revision_id"] == "rev-1"
    slides.get.return_value = None
    assert client.get("/slides/nope").status_code == 404


def test_from_template(client, slides):
    slides.copy_from_template.return_value = DECK
    response = client.post(
        "/slides/from-template",
        json={"template_id": "tpl", "title": "Copy", "replacements": {"{{x}}": "y"}},
    )
    assert response.status_code == 201
    slides.copy_from_template.assert_called_once_with(
        "tpl", "Copy", replacements={"{{x}}": "y"}, images={}, folder_id=None
    )


def test_add_slide_with_notes(client, slides):
    response = client.post(
        "/slides/deck1/slides", json={"layout": "TITLE", "title": "Q3", "notes": "Pause"}
    )
    assert response.status_code == 201
    slide_id = response.json()["id"]
    slides.set_speaker_notes.assert_called_once_with("deck1", slide_id, "Pause")
    assert client.post("/slides/deck1/slides", json={"layout": "NOPE"}).status_code == 422


def test_add_slide_bad_combination_is_a_422(client, slides):
    response = client.post("/slides/deck1/slides", json={"layout": "BLANK", "title": "x"})
    assert response.status_code == 422
    assert response.json()["field"] == "layout"


def test_notes(client, slides):
    response = client.put("/slides/deck1/slides/s1/notes", json={"text": "New"})
    assert response.json() == {"id": "s1", "notes": "New"}
    slides.set_speaker_notes.side_effect = NotFoundError("slides", "slide", "s9")
    assert client.put("/slides/deck1/slides/s9/notes", json={"text": "x"}).status_code == 404


def test_batch_update(client, slides):
    slides.batch_update.return_value = BatchResult("deck1", "rev-2", [{}])
    requests = [{"deleteObject": {"objectId": "s1"}}]
    response = client.post(
        "/slides/deck1:batchUpdate", json={"requests": requests, "required_revision_id": "rev-1"}
    )
    assert response.json() == {"presentation_id": "deck1", "revision_id": "rev-2", "replies": [{}]}
    slides.batch_update.assert_called_once_with("deck1", requests, "rev-1")
    assert client.post("/slides/deck1:batchUpdate", json={"requests": []}).status_code == 422
    slides.batch_update.side_effect = ValidationError("requests", "bad")
    assert client.post("/slides/deck1:batchUpdate", json={"requests": requests}).status_code == 422


def test_export(client, slides):
    slides.export.return_value = b"PK"
    response = client.get("/slides/deck1/export", params={"format": "pptx"})
    assert response.content == b"PK"
    assert response.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.presentationml"
    )
    assert "deck1.pptx" in response.headers["content-disposition"]
    assert client.get("/slides/deck1/export", params={"format": "docx"}).status_code == 422


def test_thumbnail(client, slides):
    slides.thumbnail.return_value = Thumbnail("https://t", 1600, 900)
    response = client.get("/slides/deck1/slides/s1/thumbnail", params={"size": "LARGE"})
    assert response.json() == {"url": "https://t", "width": 1600, "height": 900}
    slides.thumbnail.assert_called_once_with("deck1", "s1", size="LARGE")


def test_needs_api_key(anonymous):
    assert anonymous.get("/slides/deck1").status_code == 401
