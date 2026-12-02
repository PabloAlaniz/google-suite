"""Slides CLI commands."""

from pathlib import Path
from typing import Any

import typer
from rich.console import Console
from rich.table import Table

from gsuite_cli.output import print_json
from gsuite_core import GoogleAuth
from gsuite_slides import PREDEFINED_LAYOUTS, Presentation, Slide, Slides

console = Console()
app = typer.Typer(no_args_is_help=True)

PRESENTATION_ARG = typer.Argument(..., help="Presentation ID")
OUTPUT_OPT = typer.Option("table", "--output", "-o", help="Output: table, json")


def get_slides() -> Slides:
    """Get authenticated Slides client."""
    auth = GoogleAuth()

    if not auth.is_authenticated():
        if auth.needs_refresh():
            auth.refresh()
        else:
            console.print("[red]Not authenticated. Run: gsuite auth login[/red]")
            raise typer.Exit(1)

    return Slides(auth)


def _pairs(values: list[str], option: str) -> dict[str, str]:
    """["{{a}}=1", ...] -> {"{{a}}": "1"}; the value may contain '='."""
    pairs: dict[str, str] = {}
    for value in values:
        key, sep, rest = value.partition("=")
        if not sep or not key:
            raise typer.BadParameter(f"{value!r} is not FIND=VALUE", param_hint=option)
        pairs[key] = rest
    return pairs


def _title(slide: Slide) -> str | None:
    placeholder = slide.placeholder("TITLE") or slide.placeholder("CENTERED_TITLE")
    return placeholder.text if placeholder else None


def _summary(deck: Presentation) -> dict[str, Any]:
    return {
        "id": deck.id,
        "title": deck.title,
        "url": deck.url,
        "revision_id": deck.revision_id,
        "slides": [
            {
                "id": s.id,
                "index": s.index,
                "title": _title(s),
                "text": s.text,
                "notes": s.notes,
                "skipped": s.skipped,
            }
            for s in deck.slides
        ],
        "layouts": [{"id": lay.id, "name": lay.name} for lay in deck.layouts],
    }


@app.command("create")
def create(
    title: str = typer.Argument(..., help="Presentation title"),
    output: str = OUTPUT_OPT,
) -> None:
    """Create an empty presentation."""
    deck = get_slides().create(title)
    if output == "json":
        print_json(_summary(deck))
        return
    console.print(f"[green]✓ Created[/green] {deck.title}: {deck.url}")


@app.command("get")
def get(presentation: str = PRESENTATION_ARG, output: str = OUTPUT_OPT) -> None:
    """Show a presentation's slides: titles, text and speaker notes."""
    deck = get_slides().get(presentation)
    if deck is None:
        console.print(f"[red]Presentation not found: {presentation}[/red]")
        raise typer.Exit(1)
    data = _summary(deck)
    if output == "json":
        print_json(data)
        return
    table = Table(title=f"{deck.title} ({len(deck.slides)} slides)")
    table.add_column("#", style="dim")
    table.add_column("Title", style="cyan")
    table.add_column("Notes")
    table.add_column("ID", style="dim")
    for s in data["slides"]:
        table.add_row(str(s["index"] + 1), s["title"] or "", s["notes"], s["id"])
    console.print(table)
    console.print(deck.url)


@app.command("add-slide")
def add_slide(
    presentation: str = PRESENTATION_ARG,
    layout: str = typer.Option(
        "TITLE_AND_BODY", "--layout", "-l", help=f"One of: {', '.join(PREDEFINED_LAYOUTS)}"
    ),
    title: str | None = typer.Option(None, "--title", "-t", help="Title text"),
    body: str | None = typer.Option(
        None, "--body", "-b", help="Body text (subtitle on the TITLE layout); \\n for new lines"
    ),
    index: int | None = typer.Option(None, "--index", help="Position, from 0 (default: last)"),
    notes: str | None = typer.Option(None, "--notes", help="Speaker notes"),
) -> None:
    """Add a slide with a predefined layout."""
    slides = get_slides()
    if body is not None:
        body = body.replace("\\n", "\n")
    with slides.batch(presentation) as batch:
        slide_id = batch.add_slide(layout, index=index, title=title, body=body)
    if notes:
        slides.set_speaker_notes(presentation, slide_id, notes)
    console.print(f"[green]✓ Added slide[/green] {slide_id}")


@app.command("notes")
def notes(
    presentation: str = PRESENTATION_ARG,
    slide_id: str = typer.Argument(..., help="Slide ID (see `gsuite slides get`)"),
    text: str = typer.Argument(..., help="New speaker notes (empty string clears them)"),
) -> None:
    """Replace the speaker notes of a slide."""
    get_slides().set_speaker_notes(presentation, slide_id, text)
    console.print(f"[green]✓ Notes updated[/green] on {slide_id}")


@app.command("from-template")
def from_template(
    template: str = typer.Argument(..., help="Template presentation ID"),
    title: str = typer.Argument(..., help="Title of the copy"),
    replace: list[str] = typer.Option(
        [], "--replace", "-r", help="FIND=TEXT, e.g. '{{client}}=Example Corp' (repeatable)"
    ),
    image: list[str] = typer.Option(
        [], "--image", "-i", help="FIND=PUBLIC_IMAGE_URL: shapes containing FIND (repeatable)"
    ),
    folder: str | None = typer.Option(None, "--folder", help="Drive folder for the copy"),
    output: str = OUTPUT_OPT,
) -> None:
    """Copy a template and fill in its {{placeholders}}."""
    deck = get_slides().copy_from_template(
        template,
        title,
        replacements=_pairs(replace, "--replace"),
        images=_pairs(image, "--image"),
        folder_id=folder,
    )
    if output == "json":
        print_json(_summary(deck))
        return
    console.print(f"[green]✓ Created[/green] {deck.title}: {deck.url}")


@app.command("export")
def export(
    presentation: str = PRESENTATION_ARG,
    format: str = typer.Option("pdf", "--format", "-f", help="pdf, pptx, odp or txt"),
    out: Path | None = typer.Option(None, "--out", help="File to write (default: <ID>.<format>)"),
) -> None:
    """Download a presentation as PDF, PowerPoint, ODP or plain text."""
    with console.status("[bold green]Exporting..."):
        content = get_slides().export(presentation, format)
    path = out or Path(f"{presentation}.{format}")
    path.write_bytes(content)
    console.print(f"[green]✓ Saved[/green] {path}")


@app.command("thumbnail")
def thumbnail(
    presentation: str = PRESENTATION_ARG,
    slide_id: str = typer.Argument(..., help="Slide ID (see `gsuite slides get`)"),
    size: str = typer.Option("MEDIUM", "--size", help="SMALL, MEDIUM, LARGE or WIDTH2000_PX"),
    output: str = OUTPUT_OPT,
) -> None:
    """URL of a PNG rendering of a slide (valid for about 30 minutes)."""
    if size not in ("SMALL", "MEDIUM", "LARGE", "WIDTH2000_PX"):
        raise typer.BadParameter(f"unknown size {size!r}", param_hint="--size")
    thumb = get_slides().thumbnail(presentation, slide_id, size=size)  # type: ignore[arg-type]
    if output == "json":
        print_json({"url": thumb.url, "width": thumb.width, "height": thumb.height})
        return
    console.print(thumb.url)
