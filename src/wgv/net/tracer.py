"""Net tracing: assigns a net ID to each copper primitive based on geometric continuity.

Two copper primitives on the same layer share a net if their shapes touch.
Copper primitives on different layers share a net if a drill hit (treated as
plated) passes through both. Net IDs are dense integers starting at 1.
"""

from __future__ import annotations

import logging

from gerbonara.utils import MM
from shapely.geometry import Point
from shapely.strtree import STRtree

from wgv.gerber.layers import LAYER_SIDE, BoardLayer, LayerType, Side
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


class _LayerIndex:
    """Spatial index for a single copper layer's primitive polygons."""

    __slots__ = ("tree", "shapes", "uf_indices")

    def __init__(self, tree: STRtree, shapes: list, uf_indices: list[int]) -> None:
        self.tree = tree
        self.shapes = shapes
        self.uf_indices = uf_indices


class NetTracer:
    """Compute net IDs for every copper primitive across all copper layers.

    Usage::

        tracer = NetTracer(layers)
        tracer.trace()
        net_ids = tracer.net_ids_for(layer)  # list[int], same order as primitives
        net = tracer.find_net_at(x_mm, y_mm)  # int | None
    """

    def __init__(self, layers: list[BoardLayer]) -> None:
        self._layers = layers
        self._converter = PrimitiveToShape()

        # Per copper layer: list of _Entry. Index matches PrimitiveSerializer order.
        self._copper: dict[LayerType, list[_Entry]] = {}
        # Drill holes (shapely polygons), aggregated across all drill layers.
        self._drill_polys: list = []

        self._uf = _UnionFind()
        # Final net_id per layer (after trace())
        self._net_ids: dict[LayerType, list[int]] = {}
        # UF root -> dense net id, established during _assign_net_ids.
        self._root_to_net: dict[int, int] = {}
        # Spatial index per copper layer, kept for post-trace queries.
        self._layer_indices: dict[LayerType, _LayerIndex] = {}

    def trace(self) -> None:
        self._build_shapes()
        self._build_indices()
        self._merge_within_layers()
        self._merge_through_drills()
        self._assign_net_ids()

    def net_ids_for(self, layer: BoardLayer) -> list[int] | None:
        """Return list of net_ids in primitive order, or None if not a copper layer."""
        return self._net_ids.get(layer.layer_type)

    @property
    def net_count(self) -> int:
        return len(self._root_to_net)

    def find_net_at(
        self,
        x: float,
        y: float,
        side_hint: Side | None = None,
    ) -> int | None:
        """Return the net_id of the copper region containing point (x, y) in mm.

        When ``side_hint`` is given (Side.TOP or Side.BOTTOM), copper layers on
        that side are checked first. Through-hole pads sit on all layers; for
        those, every layer gives the same net so the hint is harmless. For
        SMD-only pads, the hint avoids picking up an unrelated overlap on the
        opposite side.
        """
        point = Point(x, y)

        layer_order = self._layer_lookup_order(side_hint)
        for layer_type in layer_order:
            idx = self._layer_indices.get(layer_type)
            if idx is None:
                continue
            for shape_idx in idx.tree.query(point):
                if idx.shapes[shape_idx].contains(point):
                    return self._uf_to_net(idx.uf_indices[shape_idx])
        return None

    def _layer_lookup_order(self, side_hint: Side | None) -> list[LayerType]:
        all_layers = list(self._layer_indices.keys())
        if side_hint is None:
            return all_layers
        preferred = [lt for lt in all_layers if LAYER_SIDE.get(lt) == side_hint]
        rest = [lt for lt in all_layers if LAYER_SIDE.get(lt) != side_hint]
        return preferred + rest

    def _uf_to_net(self, uf_index: int) -> int | None:
        if uf_index < 0:
            return None
        root = self._uf.find(uf_index)
        return self._root_to_net.get(root)

    def _build_shapes(self) -> None:
        for bl in self._layers:
            v = bl.layer_type.value
            use = v[1] if isinstance(v, tuple) else None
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

    def _build_indices(self) -> None:
        for layer_type, entries in self._copper.items():
            shapes = [e.polygon for e in entries if e.polygon is not None]
            uf_indices = [e.uf_index for e in entries if e.polygon is not None]
            if not shapes:
                continue
            self._layer_indices[layer_type] = _LayerIndex(
                tree=STRtree(shapes),
                shapes=shapes,
                uf_indices=uf_indices,
            )

    def _merge_within_layers(self) -> None:
        for idx in self._layer_indices.values():
            for i, shape in enumerate(idx.shapes):
                for j in idx.tree.query(shape):
                    if j <= i:
                        continue
                    if shape.intersects(idx.shapes[j]):
                        self._uf.union(idx.uf_indices[i], idx.uf_indices[j])

    def _merge_through_drills(self) -> None:
        if not self._drill_polys or len(self._layer_indices) < 2:
            return

        for hole in self._drill_polys:
            # Find one representative primitive per layer that the hole touches.
            # The within-layer merge already joined every other touching shape
            # on each layer, so one rep per layer is enough.
            reps: list[int] = []
            for idx in self._layer_indices.values():
                for shape_idx in idx.tree.query(hole):
                    if hole.intersects(idx.shapes[shape_idx]):
                        reps.append(idx.uf_indices[shape_idx])
                        break
            for i in range(1, len(reps)):
                self._uf.union(reps[0], reps[i])

    def _assign_net_ids(self) -> None:
        next_net = 1
        for layer_type, entries in self._copper.items():
            ids: list[int] = []
            for entry in entries:
                if entry.uf_index < 0:
                    ids.append(0)
                    continue
                root = self._uf.find(entry.uf_index)
                net = self._root_to_net.get(root)
                if net is None:
                    net = next_net
                    next_net += 1
                    self._root_to_net[root] = net
                ids.append(net)
            self._net_ids[layer_type] = ids

        logger.info("Net trace: assigned %d distinct nets", next_net - 1)


class _Entry:
    """A single primitive's polygon and union-find slot."""

    __slots__ = ("polygon", "uf_index")

    def __init__(self, polygon, uf_index: int) -> None:
        self.polygon = polygon
        self.uf_index = uf_index
