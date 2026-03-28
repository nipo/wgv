"""Cairo drawing of gerbonara graphic primitives."""

from __future__ import annotations

import math

import cairo
import gerbonara.graphic_primitives as gp

from wgv.render.colors import CairoColor


def draw_primitive(ctx: cairo.Context, primitive: gp.GraphicPrimitive, color: CairoColor) -> None:
    """Draw a single gerbonara graphic primitive to a Cairo context.

    Handles polarity: dark primitives paint in the given color,
    clear primitives erase (paint transparent).
    """
    if primitive.polarity_dark:
        ctx.set_operator(cairo.OPERATOR_OVER)
        ctx.set_source_rgba(*color)
    else:
        ctx.set_operator(cairo.OPERATOR_CLEAR)
        # Source doesn't matter for CLEAR, but we need something
        ctx.set_source_rgba(0, 0, 0, 0)

    if isinstance(primitive, gp.Circle):
        _draw_circle(ctx, primitive)
    elif isinstance(primitive, gp.Rectangle):
        _draw_rectangle(ctx, primitive)
    elif isinstance(primitive, gp.Line):
        _draw_line(ctx, primitive)
    elif isinstance(primitive, gp.Arc):
        _draw_arc(ctx, primitive)
    elif isinstance(primitive, gp.ArcPoly):
        _draw_arcpoly(ctx, primitive)
    else:
        assert False, f"Unknown primitive type: {type(primitive).__name__}"

    # Restore default operator
    ctx.set_operator(cairo.OPERATOR_OVER)


def _draw_circle(ctx: cairo.Context, c: gp.Circle) -> None:
    ctx.new_path()
    ctx.arc(c.x, c.y, c.r, 0, 2 * math.pi)
    ctx.fill()


def _draw_rectangle(ctx: cairo.Context, r: gp.Rectangle) -> None:
    ctx.save()
    ctx.translate(r.x, r.y)
    if r.rotation:
        ctx.rotate(math.radians(r.rotation))
    ctx.rectangle(-r.w / 2, -r.h / 2, r.w, r.h)
    ctx.fill()
    ctx.restore()


def _draw_line(ctx: cairo.Context, line: gp.Line) -> None:
    ctx.new_path()
    ctx.set_line_width(line.width)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.move_to(line.x1, line.y1)
    ctx.line_to(line.x2, line.y2)
    ctx.stroke()


def _draw_arc(ctx: cairo.Context, arc: gp.Arc) -> None:
    # Arc center is absolute in graphic_primitives (unlike graphic_objects)
    cx, cy = arc.cx, arc.cy
    r = math.hypot(arc.x1 - cx, arc.y1 - cy)

    if r < 1e-9:
        return

    start_angle = math.atan2(arc.y1 - cy, arc.x1 - cx)
    end_angle = math.atan2(arc.y2 - cy, arc.x2 - cx)

    ctx.new_path()
    ctx.set_line_width(arc.width)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)

    if arc.clockwise:
        ctx.arc_negative(cx, cy, r, start_angle, end_angle)
    else:
        ctx.arc(cx, cy, r, start_angle, end_angle)

    ctx.stroke()


def _draw_arcpoly(ctx: cairo.Context, poly: gp.ArcPoly) -> None:
    """Draw a filled polygon with optional arc segments."""
    if not poly.outline:
        return

    ctx.new_path()
    ctx.move_to(*poly.outline[0])

    for (x1, y1), (x2, y2), (clockwise, (cx, cy)) in poly.segments:
        if clockwise is None:
            # Straight line segment
            ctx.line_to(x2, y2)
        else:
            # Arc segment
            r = math.hypot(x1 - cx, y1 - cy)
            if r < 1e-9:
                ctx.line_to(x2, y2)
                continue
            start_angle = math.atan2(y1 - cy, x1 - cx)
            end_angle = math.atan2(y2 - cy, x2 - cx)
            if clockwise:
                ctx.arc_negative(cx, cy, r, start_angle, end_angle)
            else:
                ctx.arc(cx, cy, r, start_angle, end_angle)

    ctx.close_path()
    ctx.fill()
