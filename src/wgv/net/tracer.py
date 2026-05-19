"""Net tracing: assigns a net ID to each copper primitive based on geometric continuity.

Two copper primitives on the same layer share a net if their shapes touch.
Copper primitives on different layers share a net if a drill hit (treated as
plated) passes through both. Net IDs are dense integers starting at 1.
"""

from __future__ import annotations

import logging

import gerbonara.graphic_primitives as gp
from gerbonara.utils import MM
from shapely.strtree import STRtree

from wgv.gerber.layers import BoardLayer, LayerType
from wgv.net.geometry import PrimitiveToShape

logger = logging.getLogger(__name__)


class _UnionFind:
    """Compact union-find with path compression and union by rank."""

    def __init__(self) -> None:
        self._parent: list[int] = []
        self._rank: list[int] = []

    def make(self) -> int:
        idx = len(self._parent)
        self._parent.append(idx)
        self._rank.append(0)
        return idx

    def find(self, x: int) -> int:
        while self._parent[x] != x:
            self._parent[x] = self._parent[self._parent[x]]
            x = self._parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return
        if self._rank[ra] < self._rank[rb]:
            ra, rb = rb, ra
        self._parent[rb] = ra
        if self._rank[ra] == self._rank[rb]:
            self._rank[ra] += 1


class NetTracer:
    """Compute net IDs for every copper primitive across all copper layers.

    Usage::

        tracer = NetTracer(layers)
        tracer.trace()
        net_ids = tracer.net_ids_for(layer)  # list[int], same order as primitives
    """

    def __init__(self, layers: list[BoardLayer]) -> None:
        self._layers = layers
        self._converter = PrimitiveToShape()

        # Per copper layer: list of (polygon, uf_index). Index in the list
        # matches the primitive index from PrimitiveSerializer's iteration.
        self._copper: dict[LayerType, list[_Entry]] = {}
        # Drill holes (shapely polygons), aggregated across all drill layers.
        self._drill_polys: list = []

        self._uf = _UnionFind()
        # Final net_id per (layer_type, primitive_index)
        self._net_ids: dict[LayerType, list[int]] = {}

    def trace(self) -> None:
        self._build_shapes()
        self._merge_within_layers()
        self._merge_through_drills()
        self._assign_net_ids()

    def net_ids_for(self, layer: BoardLayer) -> list[int] | None:
        """Return list of net_ids in primitive order, or None if not a copper layer."""
        return self._net_ids.get(layer.layer_type)

    def _build_shapes(self) -> None:
        for bl in self._layers:
            side, use = (
                bl.layer_type.value
                if isinstance(bl.layer_type.value, tuple)
                else (None, None)
            )
            if use == "copper":
                entries = self._build_layer(bl)
                self._copper[bl.layer_type] = entries
                logger.info(
                    "Net trace: %s has %d shapes",
                    bl.display_name, len(entries),
                )
            elif bl.layer_type in (LayerType.DRILL_PTH, LayerType.DRILL_NPTH):
                self._add_drill_polys(bl)

        logger.info("Net trace: %d drill holes", len(self._drill_polys))

    def _build_layer(self, bl: BoardLayer) -> list[_Entry]:
        entries: list[_Entry] = []
        for obj in bl.source_file.objects:
            for prim in obj.to_primitives(unit=MM):
                poly = self._converter.convert(prim)
                if poly is None or poly.is_empty:
                    entries.append(_Entry(polygon=None, uf_index=-1))
                    continue
                idx = self._uf.make()
                entries.append(_Entry(polygon=poly, uf_index=idx))
        return entries

    def _add_drill_polys(self, bl: BoardLayer) -> None:
        for obj in bl.source_file.objects:
            for prim in obj.to_primitives(unit=MM):
                poly = self._converter.convert(prim)
                if poly is None or poly.is_empty:
                    continue
                self._drill_polys.append(poly)

    def _merge_within_layers(self) -> None:
        for layer_type, entries in self._copper.items():
            shapes = [e.polygon for e in entries if e.polygon is not None]
            uf_indices = [e.uf_index for e in entries if e.polygon is not None]
            if not shapes:
                continue
            tree = STRtree(shapes)
            for i, shape in enumerate(shapes):
                # query returns candidates whose envelopes overlap.
                for j in tree.query(shape):
                    if j <= i:
                        continue
                    if shape.intersects(shapes[j]):
                        self._uf.union(uf_indices[i], uf_indices[j])

    def _merge_through_drills(self) -> None:
        if not self._drill_polys:
            return

        # Build a per-layer tree once.
        layer_trees: list[tuple[STRtree, list, list[int]]] = []
        for entries in self._copper.values():
            shapes = [e.polygon for e in entries if e.polygon is not None]
            uf_indices = [e.uf_index for e in entries if e.polygon is not None]
            if shapes:
                layer_trees.append((STRtree(shapes), shapes, uf_indices))

        if len(layer_trees) < 2:
            return

        for hole in self._drill_polys:
            # Find one representative primitive per layer that the hole touches.
            # The within-layer merge already joined every other touching shape
            # on each layer, so one rep per layer is enough.
            reps: list[int] = []
            for tree, shapes, uf_indices in layer_trees:
                for idx in tree.query(hole):
                    if hole.intersects(shapes[idx]):
                        reps.append(uf_indices[idx])
                        break
            for i in range(1, len(reps)):
                self._uf.union(reps[0], reps[i])

    def _assign_net_ids(self) -> None:
        # Map UF root -> dense net id starting at 1.
        root_to_net: dict[int, int] = {}
        next_net = 1
        for layer_type, entries in self._copper.items():
            ids: list[int] = []
            for entry in entries:
                if entry.uf_index < 0:
                    ids.append(0)
                    continue
                root = self._uf.find(entry.uf_index)
                net = root_to_net.get(root)
                if net is None:
                    net = next_net
                    next_net += 1
                    root_to_net[root] = net
                ids.append(net)
            self._net_ids[layer_type] = ids

        logger.info("Net trace: assigned %d distinct nets", next_net - 1)


class _Entry:
    """A single primitive's polygon and union-find slot."""

    __slots__ = ("polygon", "uf_index")

    def __init__(self, polygon, uf_index: int) -> None:
        self.polygon = polygon
        self.uf_index = uf_index
