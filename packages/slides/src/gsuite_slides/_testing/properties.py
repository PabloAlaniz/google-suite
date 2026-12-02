"""Invariants of gsuite_slides units, IDs and parsing (property tests and fuzz harnesses)."""

from typing import Any

from gsuite_core._testing import require
from gsuite_core.exceptions import ValidationError
from gsuite_slides.parser import element_box, text_of
from gsuite_slides.requests import new_object_id, validate_object_id
from gsuite_slides.units import EMU_PER_PT, Box, hex_color, rgb_color


def check_color_round_trip(value: str) -> None:
    """A 6-digit hex color survives ``rgb_color`` -> ``hex_color``, lowercased."""
    rgb = rgb_color(value)
    require(all(0.0 <= c <= 1.0 for c in rgb.values()), f"{value!r} -> {rgb!r} out of range")
    expected = "#" + value.lstrip("#").lower()
    require(hex_color(rgb) == expected, f"{value!r} -> {hex_color(rgb)!r}")


def check_rgb_color(value: str) -> None:
    """``rgb_color`` either returns channels in [0, 1] or raises ValidationError."""
    try:
        rgb = rgb_color(value)
    except ValidationError:
        return
    require(set(rgb) == {"red", "green", "blue"}, f"{value!r} -> {rgb!r}")
    require(all(0.0 <= c <= 1.0 for c in rgb.values()), f"{value!r} -> {rgb!r} out of range")


def check_object_id(object_id: str) -> None:
    """``validate_object_id`` accepts exactly the IDs of the API's rule, and only returns them."""
    try:
        result = validate_object_id(object_id)
    except ValidationError:
        return
    require(result == object_id, "validate_object_id changed the ID")
    require(5 <= len(object_id) <= 50, f"{object_id!r} has a bad length")
    require(object_id[0] not in "-:", f"{object_id!r} starts with - or :")


def check_new_object_id(prefix: str) -> None:
    """Generated IDs are valid for any short alphanumeric prefix."""
    validate_object_id(new_object_id(prefix))


def check_box_round_trip(x: float, y: float, width: float, height: float) -> None:
    """A Box written as element properties reads back as the same Box (EMU or PT)."""
    box = Box(x, y, width, height)
    props = box.element_properties("page")
    in_pt = element_box(props)
    require(in_pt == box, f"{box!r} -> {in_pt!r}")
    as_emu = {
        "size": {
            "width": {"magnitude": width * EMU_PER_PT, "unit": "EMU"},
            "height": {"magnitude": height * EMU_PER_PT, "unit": "EMU"},
        },
        "transform": {
            "scaleX": 1,
            "scaleY": 1,
            "translateX": x * EMU_PER_PT,
            "translateY": y * EMU_PER_PT,
            "unit": "EMU",
        },
    }
    back = element_box(as_emu)
    require(back is not None, f"{as_emu!r} did not parse")
    for name in ("x", "y", "width", "height"):
        a, b = getattr(back, name), getattr(box, name)
        require(abs(a - b) <= 1e-6 * max(1.0, abs(b)), f"{name}: {a} != {b}")


def check_text_of(content: Any) -> None:
    """``text_of`` never raises and returns a string."""
    require(isinstance(text_of(content), str), "text_of did not return a str")


__all__ = [
    "check_box_round_trip",
    "check_color_round_trip",
    "check_new_object_id",
    "check_object_id",
    "check_rgb_color",
    "check_text_of",
]
