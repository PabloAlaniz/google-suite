"""Slides CLI commands with a mocked client."""

import json
from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

from gsuite_cli.main import app
from gsuite_slides import Batch, BatchResult, PageElement, Presentation, Slide, Thumbnail

runner = CliRunner()

DECK = Presentation(
    id="deck1",
    title="Quarterly report",
    revision_id="rev-1",
    slides=[
        Slide(
            id="s1",
            index=0,
            elements=[PageElement(id="t1", kind="shape", text="Highlights", placeholder="TITLE")],
            notes="Open with numbers",
        ),
        Slide(id="s2", index=1),
    ],
)


@pytest.fixture
def slides():
    client = MagicMock()
    client.batch.side_effect = lambda pid, *a: Batch(
        lambda reqs, rev: BatchResult(pid, replies=[{} for _ in reqs]), pid
    )
    with patch("gsuite_cli.slides.get_slides", return_value=client):
        yield client


def test_create(slides):
    slides.create.return_value = DECK
    result = runner.invoke(app, ["slides", "create", "Quarterly report"])
    assert result.exit_code == 0, result.output
    assert DECK.url in result.output
    slides.create.assert_called_once_with("Quarterly report")


def test_get_json(slides):
    slides.get.return_value = DECK
    result = runner.invoke(app, ["slides", "get", "deck1", "-o", "json"])
    data = json.loads(result.output)
    assert data["url"] == DECK.url
    assert data["slides"][0] == {
        "id": "s1",
        "index": 0,
        "title": "Highlights",
        "text": "Highlights",
        "notes": "Open with numbers",
        "skipped": False,
    }
    assert data["slides"][1]["title"] is None


def test_get_table_and_missing(slides):
    slides.get.return_value = DECK
    result = runner.invoke(app, ["slides", "get", "deck1"])
    assert "Highlights" in result.output
    slides.get.return_value = None
    result = runner.invoke(app, ["slides", "get", "nope"])
    assert result.exit_code == 1
    assert "not found" in result.output


def test_add_slide_with_notes(slides):
    result = runner.invoke(
        app,
        ["slides", "add-slide", "deck1", "-t", "Highlights", "-b", "One\\nTwo", "--notes", "Hi"],
    )
    assert result.exit_code == 0, result.output
    slide_id = result.output.split()[-1]
    slides.set_speaker_notes.assert_called_once_with("deck1", slide_id, "Hi")


def test_add_slide_bad_layout(slides):
    result = runner.invoke(app, ["slides", "add-slide", "deck1", "--layout", "NOPE"])
    assert result.exit_code != 0


def test_notes(slides):
    result = runner.invoke(app, ["slides", "notes", "deck1", "s1", "New"])
    assert result.exit_code == 0, result.output
    slides.set_speaker_notes.assert_called_once_with("deck1", "s1", "New")


def test_from_template(slides):
    slides.copy_from_template.return_value = DECK
    result = runner.invoke(
        app,
        [
            "slides",
            "from-template",
            "tpl",
            "Report",
            "-r",
            "{{client}}=Example Corp",
            "-r",
            "{{eq}}=a=b",
            "-i",
            "{{logo}}=https://example.com/l.png",
            "-o",
            "json",
        ],
    )
    assert result.exit_code == 0, result.output
    slides.copy_from_template.assert_called_once_with(
        "tpl",
        "Report",
        replacements={"{{client}}": "Example Corp", "{{eq}}": "a=b"},
        images={"{{logo}}": "https://example.com/l.png"},
        folder_id=None,
    )


def test_from_template_bad_pair(slides):
    result = runner.invoke(app, ["slides", "from-template", "tpl", "Report", "-r", "nope"])
    assert result.exit_code != 0
    slides.copy_from_template.assert_not_called()


def test_export(slides, tmp_path):
    slides.export.return_value = b"%PDF"
    out = tmp_path / "deck.pdf"
    result = runner.invoke(app, ["slides", "export", "deck1", "--out", str(out)])
    assert result.exit_code == 0, result.output
    assert out.read_bytes() == b"%PDF"
    slides.export.assert_called_once_with("deck1", "pdf")


def test_thumbnail(slides):
    slides.thumbnail.return_value = Thumbnail("https://t", 800, 450)
    result = runner.invoke(app, ["slides", "thumbnail", "deck1", "s1", "-o", "json"])
    assert json.loads(result.output) == {"url": "https://t", "width": 800, "height": 450}
    result = runner.invoke(app, ["slides", "thumbnail", "deck1", "s1", "--size", "HUGE"])
    assert result.exit_code != 0
