"""Google Suite Slides - Simple Slides API client."""

__version__ = "0.1.0"

from gsuite_slides.batch import Batch
from gsuite_slides.client import Slides
from gsuite_slides.presentation import (
    BatchResult,
    Layout,
    PageElement,
    Presentation,
    Slide,
    Thumbnail,
)
from gsuite_slides.requests import PREDEFINED_LAYOUTS, TextStyle
from gsuite_slides.units import Box

__all__ = [
    "PREDEFINED_LAYOUTS",
    "Batch",
    "BatchResult",
    "Box",
    "Layout",
    "PageElement",
    "Presentation",
    "Slide",
    "Slides",
    "TextStyle",
    "Thumbnail",
]
