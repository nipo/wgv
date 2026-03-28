"""Color handling for layer rendering."""

from __future__ import annotations


# RGBA as (r, g, b, a) with values 0.0–1.0, suitable for Cairo
CairoColor = tuple[float, float, float, float]


def rgba_int_to_float(color: tuple[int, int, int, int]) -> CairoColor:
    """Convert 0-255 RGBA to 0.0-1.0 for Cairo."""
    r, g, b, a = color
    return (r / 255.0, g / 255.0, b / 255.0, a / 255.0)
