# gsuite-slides

Simple, Pythonic Google Slides API client: create decks, add slides, text,
images, tables and Sheets charts in one atomic request, and fill templates.

## Installation

```bash
pip install gsuite-sdk   # gsuite_slides ships inside the SDK
```

Enable the **Google Slides API** in your Cloud project. The default login
already covers it (its Drive scope includes Slides), so no new consent is
needed. `Scopes.slides()` exists for logins without Drive, but copying,
exporting and sharing go through Drive and need its scope.

## Quick Start

```python
from gsuite_core import GoogleAuth
from gsuite_slides import Box, Slides, TextStyle

auth = GoogleAuth()
auth.authenticate()

slides = Slides(auth)
deck = slides.create("Quarterly report")

with slides.batch(deck.id) as b:
    b.add_slide("TITLE", placeholders={"CENTERED_TITLE": "Quarterly report", "SUBTITLE": "Q3"})
    s = b.add_slide("TITLE_AND_BODY", placeholders={"TITLE": "Highlights"})
    b.add_text(s, "Revenue up\nCosts down", Box(40, 110, 400, 200),
               style=TextStyle(font_size=20), bullets=True)
    b.add_table(s, [["Region", "Sales"], ["North", "120"], ["South", "95"]],
                Box(460, 110, 220, 120), header_style=TextStyle(bold=True))
    b.set_background(s, color="#f8f9fa")

print(deck.url)
pdf = slides.export(deck.id, "pdf")
```

Everything inside `with slides.batch(...)` is sent as one `batchUpdate` when
the block ends, and the API applies it atomically: one bad request and
nothing changes. An exception inside the block discards the batch. Methods
that create something return its object ID immediately, so later calls in
the same batch can use it.

### Templates

Put `{{markers}}` in a presentation, then copy and fill it in one call:

```python
report = slides.copy_from_template(
    "TEMPLATE_PRESENTATION_ID",
    "Report - Example Corp",
    replacements={"{{client}}": "Example Corp", "{{period}}": "2026-Q3"},
    images={"{{logo}}": "https://example.com/logo.png"},  # shapes containing it become the image
)
```

### Charts from Sheets

Create the chart with `gsuite_sheets` and embed it; a linked chart can be
refreshed when the data changes:

```python
chart_id = worksheet.add_chart("COLUMN", "A1:A5", ["B1:B5"], title="Sales")  # gsuite_sheets
with slides.batch(deck.id) as b:
    chart = b.add_chart(s, spreadsheet.id, chart_id, Box(40, 100, 640, 280))
...
with slides.batch(deck.id) as b:
    b.refresh_chart(chart)
```

### Reading

```python
deck = slides.get(deck_id)              # None if it doesn't exist
for slide in deck.slides:
    title = slide.placeholder("TITLE")
    print(slide.index, title.text if title else "", slide.notes)

slides.set_speaker_notes(deck.id, deck.slides[0].id, "Open with the numbers")
thumb = slides.thumbnail(deck.id, deck.slides[0].id, size="LARGE")   # PNG URL, ~30 min
```

### Notes

- Positions and sizes (`Box`) are in points; a default 16:9 page is 720 x 405.
- Images (`add_image`, `set_background(image_url=...)`, template images)
  come from **public** URLs: Slides fetches them itself. PNG, JPEG or GIF,
  under 50 MB and 25 megapixels.
- Pass `required_revision_id=deck.revision_id` to `batch()` to fail instead of
  overwriting someone else's concurrent edits.
- Requests the `Batch` methods don't cover can be built with
  `gsuite_slides.requests` or written by hand and added with `batch.add(...)`.
