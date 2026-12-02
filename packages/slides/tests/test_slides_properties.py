"""Property-based tests for gsuite_slides (see gsuite_slides._testing.properties)."""

from hypothesis import example, given
from hypothesis import strategies as st

from gsuite_slides._testing.properties import (
    check_box_round_trip,
    check_color_round_trip,
    check_new_object_id,
    check_object_id,
    check_rgb_color,
    check_text_of,
)

hex6 = st.text(alphabet="0123456789abcdefABCDEF", min_size=6, max_size=6)
points = st.floats(min_value=-10_000, max_value=10_000, allow_nan=False)
sizes = st.floats(min_value=0.01, max_value=10_000, allow_nan=False)
json_values = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=10),
    lambda children: (
        st.lists(children, max_size=4) | st.dictionaries(st.text(max_size=12), children, max_size=4)
    ),
    max_leaves=20,
)


@given(hex6, st.booleans())
def test_color_round_trip(digits, hashed):
    check_color_round_trip(("#" if hashed else "") + digits)


@given(st.text(max_size=10))
@example("#fff")
@example("#12345g")
def test_rgb_color_total(value):
    check_rgb_color(value)


@given(st.text(max_size=60))
@example("-abcde")
@example("abcd")
@example("a" * 51)
@example("slide_1:2-3")
def test_object_id_rule(value):
    check_object_id(value)


@given(st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=1, max_size=20))
def test_new_object_id_is_valid(prefix):
    check_new_object_id(prefix)


@given(points, points, sizes, sizes)
def test_box_round_trip(x, y, width, height):
    check_box_round_trip(x, y, width, height)


@given(json_values)
@example({"textElements": 3})
@example({"textElements": [{"textRun": {"content": 7}}, "x"]})
def test_text_of_total(value):
    check_text_of(value)
