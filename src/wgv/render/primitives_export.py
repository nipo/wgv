"""Export gerbonara primitives to compact JSON for client-side rendering."""

from __future__ import annotations

import logging
import math

import gerbonara.graphic_primitives as gp
from gerbonara.utils import MM

from wgv.gerber.layers import BoardLayer

logger = logging.getLogger(__name__)

R = 4  # decimal places for coordinate rounding


class PrimitiveSerializer:
    """Serialize gerbonara graphic primitives to compact JSON dicts.

    Output format per primitive::

        {"t": "C", "d": [x, y, r], "b": [x0, y0, x1, y1]}
        {"t": "R", "d": [x, y, w, h, rotation]}
        {"t": "L", "d": [x1, y1, x2, y2, width]}
        {"t": "A", "d": [x1, y1, x2, y2, cx, cy, cw, width]}
        {"t": "P", "d": [[x0,y0,x1,y1,...], [null, [cw,cx,cy], ...]]}

    ``p`` field (polarity) is only included when clear (``"p": 0``).
    ``b`` field (bounding box) is omitted when unavailable.
    """

    def serialize_layer(self, layer: BoardLayer) -> dict:
        """Convert all primitives in a layer to the export format.

        Returns a dict with ``primitives`` list and ``bounds``.
        """
        primitives = []
        for obj in layer.source_file.objects:
            for prim in obj.to_primitives(unit=MM):
                primitives.append(self._serialize_primitive(prim))

        bbox = layer.source_file.bounding_box(unit=MM)
        bounds = (
            [round(bbox[0][0], R), round(bbox[0][1], R),
             round(bbox[1][0], R), round(bbox[1][1], R)]
            if bbox is not None else None
        )

        logger.info(
            "Layer %s: %d primitives serialized",
            layer.display_name, len(primitives),
        )
        return {"primitives": primitives, "bounds": bounds}

    def _serialize_primitive(self, prim: gp.GraphicPrimitive) -> dict:
        if isinstance(prim, gp.Circle):
            result = self._serialize_circle(prim)
        elif isinstance(prim, gp.Rectangle):
            result = self._serialize_rectangle(prim)
        elif isinstance(prim, gp.Line):
            result = self._serialize_line(prim)
        elif isinstance(prim, gp.Arc):
            result = self._serialize_arc(prim)
        elif isinstance(prim, gp.ArcPoly):
            result = self._serialize_arcpoly(prim)
        else:
            assert False, f"Unknown primitive type: {type(prim).__name__}"

        if not prim.polarity_dark:
            result["p"] = 0

        bbox = prim.bounding_box()
        if bbox is not None:
            (x0, y0), (x1, y1) = bbox
            result["b"] = [round(x0, R), round(y0, R),
                           round(x1, R), round(y1, R)]

        return result

    def _serialize_circle(self, c: gp.Circle) -> dict:
        return {"t": "C", "d": [round(c.x, R), round(c.y, R), round(c.r, R)]}

    def _serialize_rectangle(self, r: gp.Rectangle) -> dict:
        return {"t": "R", "d": [
            round(r.x, R), round(r.y, R),
            round(r.w, R), round(r.h, R),
            round(r.rotation, R),
        ]}

    def _serialize_line(self, line: gp.Line) -> dict:
        return {"t": "L", "d": [
            round(line.x1, R), round(line.y1, R),
            round(line.x2, R), round(line.y2, R),
            round(line.width, R),
        ]}

    def _serialize_arc(self, arc: gp.Arc) -> dict:
        return {"t": "A", "d": [
            round(arc.x1, R), round(arc.y1, R),
            round(arc.x2, R), round(arc.y2, R),
            round(arc.cx, R), round(arc.cy, R),
            1 if arc.clockwise else 0,
            round(arc.width, R),
        ]}

    def _serialize_arcpoly(self, poly: gp.ArcPoly) -> dict:
        # Flat array of outline coordinates: [x0, y0, x1, y1, ...]
        outline_flat = []
        for x, y in poly.outline:
            outline_flat.append(round(x, R))
            outline_flat.append(round(y, R))

        # Arc centers list, one per segment (len(outline) - 1, plus
        # closing segment if arc_centers extends that far).
        # null for straight segments, [cw, cx, cy] for arcs.
        arcs = []
        if poly.arc_centers:
            for entry in poly.arc_centers:
                if entry is None:
                    arcs.append(None)
                else:
                    cw, (cx, cy) = entry
                    arcs.append([
                        1 if cw else 0,
                        round(cx, R),
                        round(cy, R),
                    ])

        return {"t": "P", "d": [outline_flat, arcs]}
