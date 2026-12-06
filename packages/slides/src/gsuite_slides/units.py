"""Geometry and colors in the shapes the Slides API expects.

Slides measures pages in EMU (English Metric Units, 12700 per point) but
accepts points (``"unit": "PT"``) in requests. Everything here works in
points: a default 16:9 page is 720 x 405 pt.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from gsuite_core.exceptions import ValidationError

EMU_PER_PT = 12700

_HEX = re.compile(r"#?([0-9a-fA-F]{3}|[0-9a-fA-F]{6})")


@dataclass(frozen=True)
class Box:
    """Position and size of an element on a page, in points.

    ``x``/``y`` are the top-left corner, measured from the top-left of the page.
    """

    x: float
    y: float
    width: float
    height: float

    def __post_init__(self) -> None:
        if not self.width > 0 or not self.height > 0:
            raise ValidationError("box", f"width and height must be positive, got {self}")

    def element_properties(self, page_id: str) -> dict[str, Any]:
        """``PageElementProperties`` placing an element in this box on ``page_id``."""
        return {
            "pageObjectId": page_id,
            "size": {
                "width": {"magnitude": self.width, "unit": "PT"},
                "height": {"magnitude": self.height, "unit": "PT"},
            },
            "transform": {
                "scaleX": 1,
                "scaleY": 1,
                "translateX": self.x,
                "translateY": self.y,
                "unit": "PT",
            },
        }


def to_points(dimension: dict[str, Any] | None) -> float | None:
    """A ``Dimension`` (``{"magnitude": ..., "unit": "EMU"|"PT"}``) in points."""
    if not dimension or "magnitude" not in dimension:
        return None
    magnitude = float(dimension["magnitude"])
    if dimension.get("unit") == "PT":
        return magnitude
    return magnitude / EMU_PER_PT


def rgb_color(value: str) -> dict[str, float]:
    """``"#1a73e8"`` / ``"1A73E8"`` / ``"#fff"`` as an ``RgbColor`` (0.0-1.0 channels).

    Raises:
        ValidationError: Not a 3 or 6 digit hex color.
    """
    match = _HEX.fullmatch(value.strip()) if isinstance(value, str) else None
    if match is None:
        raise ValidationError("color", f"{value!r} is not a hex color like '#1a73e8'")
    digits = match.group(1)
    if len(digits) == 3:  # noqa: PLR2004 - short form, #abc
        digits = "".join(c * 2 for c in digits)
    red, green, blue = (int(digits[i : i + 2], 16) / 255 for i in (0, 2, 4))
    return {"red": red, "green": green, "blue": blue}


def hex_color(rgb: dict[str, Any] | None) -> str | None:
    """An ``RgbColor`` as ``"#rrggbb"`` (missing channels are 0, as in the API)."""
    if rgb is None:
        return None
    channels = (rgb.get("red", 0.0), rgb.get("green", 0.0), rgb.get("blue", 0.0))
    return "#" + "".join(f"{round(max(0.0, min(1.0, float(c))) * 255):02x}" for c in channels)


def opaque_color(value: str) -> dict[str, Any]:
    """``OpaqueColor`` from a hex color."""
    return {"rgbColor": rgb_color(value)}
