"""Convert gerbonara graphic primitives to shapely polygons.

Used by the net tracer to find which copper primitives touch and which drill
holes connect them across layers.
"""

from __future__ import annotations

import math

import gerbonara.graphic_primitives as gp
from shapely.affinity import rotate
from shapely.geometry import LineString, Point, Polygon

# Arc approximation tolerance (mm). Smaller = more polygon vertices.
_ARC_TOLERANCE_MM = 0.01


class PrimitiveToShape:
    """Converts a single gerbonara primitive into a shapely Polygon.

    Returns None for zero-size primitives. Polarity is ignored — connectivity
    tracing treats all geometry as copper presence; subtractive ("clear")
    primitives that actually cut copper would need a separate pass which we
    don't do here. In practice, clear primitives on copper layers are rare
    and usually used for thermal reliefs whose connectivity matches the
    surrounding pour anyway.
    """

    def convert(self, prim: gp.GraphicPrimitive) -> Polygon | None:
        if prim.is_zero_size():
            return None
        if isinstance(prim, gp.Circle):
            return self._circle(prim)
        if isinstance(prim, gp.Rectangle):
            return self._rectangle(prim)
        if isinstance(prim, gp.Line):
            return self._line(prim)
        if isinstance(prim, gp.Arc):
            return self._arc(prim)
        if isinstance(prim, gp.ArcPoly):
            return self._arcpoly(prim)
        return None

    def _circle(self, c: gp.Circle) -> Polygon:
        return Point(c.x, c.y).buffer(c.r, quad_segs=16)

    def _rectangle(self, r: gp.Rectangle) -> Polygon:
        half_w = r.w / 2
        half_h = r.h / 2
        rect = Polygon([
            (r.x - half_w, r.y - half_h),
            (r.x + half_w, r.y - half_h),
            (r.x + half_w, r.y + half_h),
            (r.x - half_w, r.y + half_h),
        ])
        if r.rotation:
            rect = rotate(rect, r.rotation, origin=(r.x, r.y), use_radians=True)
        return rect

    def _line(self, line: gp.Line) -> Polygon:
        if line.width <= 0:
            return None
        ls = LineString([(line.x1, line.y1), (line.x2, line.y2)])
        return ls.buffer(line.width / 2, cap_style="round", quad_segs=8)

    def _arc(self, arc: gp.Arc) -> Polygon:
        if arc.width <= 0:
            return None
        points = _approximate_arc(
            arc.cx, arc.cy, arc.x1, arc.y1, arc.x2, arc.y2,
            arc.clockwise, _ARC_TOLERANCE_MM,
        )
        if len(points) < 2:
            return None
        ls = LineString(points)
        return ls.buffer(arc.width / 2, cap_style="round", quad_segs=8)

    def _arcpoly(self, poly: gp.ArcPoly) -> Polygon | None:
        # Flatten arcs into a polyline using gerbonara's helper.
        approx = poly.approximate_arcs(max_error=_ARC_TOLERANCE_MM)
        outline = list(approx.outline)
        if len(outline) < 3:
            return None
        if outline[0] != outline[-1]:
            outline.append(outline[0])
        try:
            p = Polygon(outline)
        except (ValueError, TypeError):
            return None
        if not p.is_valid:
            # Self-intersecting — fix with buffer(0).
            p = p.buffer(0)
            if p.is_empty or not isinstance(p, Polygon):
                return None
        return p


def _approximate_arc(
    cx: float, cy: float,
    x1: float, y1: float,
    x2: float, y2: float,
    clockwise: bool,
    tolerance: float,
) -> list[tuple[float, float]]:
    """Sample an arc as a polyline with a given chord-error tolerance."""
    r = math.hypot(x1 - cx, y1 - cy)
    if r <= 0:
        return [(x1, y1), (x2, y2)]

    a1 = math.atan2(y1 - cy, x1 - cx)
    a2 = math.atan2(y2 - cy, x2 - cx)

    # Sweep direction: gerbonara's clockwise is in screen sense (Y up).
    if clockwise:
        if a2 >= a1:
            a2 -= 2 * math.pi
    else:
        if a2 <= a1:
            a2 += 2 * math.pi

    sweep = abs(a2 - a1)
    if sweep == 0:
        return [(x1, y1), (x2, y2)]

    # Chord error e = r * (1 - cos(theta/2)); solve theta from tolerance.
    ratio = max(0.0, min(1.0, 1.0 - tolerance / r))
    theta = 2 * math.acos(ratio) if ratio < 1 else sweep
    n = max(2, math.ceil(sweep / theta))

    points = []
    for i in range(n + 1):
        t = i / n
        a = a1 + (a2 - a1) * t
        points.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return points
