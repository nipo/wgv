"""Match an IPC-D-356 netlist against the gerber-derived nets.

Each IPC-356 test record names a net at a known pad/via location. We
look up the gerber net containing that location and use the IPC name
for it. Multiple records on the same gerber net agree (good); records
on different gerber nets with the same name flag a connectivity gap
in our trace; conflicting names on the same gerber net flag a short.
"""

from __future__ import annotations

import logging
from collections import Counter, defaultdict
from pathlib import Path

from gerbonara import ipc356
from gerbonara.utils import MM

from wgv.gerber.layers import LAYER_SIDE, BoardLayer, LayerType, Side
from wgv.net.tracer import NetTracer

logger = logging.getLogger(__name__)


class Pad:
    """An IPC-356 test point, with its location and target net resolved.

    Coordinates are in board mm (origin at gerber origin).
    """

    __slots__ = (
        "ref", "pin", "net_name", "net_id",
        "x", "y", "w", "h", "rotation",
        "side", "is_via", "is_plated", "hole_dia",
    )

    def __init__(
        self,
        ref: str | None,
        pin: str | None,
        net_name: str | None,
        net_id: int | None,
        x: float,
        y: float,
        w: float,
        h: float,
        rotation: float,
        side: str,
        is_via: bool,
        is_plated: bool,
        hole_dia: float,
    ) -> None:
        self.ref = ref
        self.pin = pin
        self.net_name = net_name
        self.net_id = net_id
        self.x = x
        self.y = y
        self.w = w
        self.h = h
        self.rotation = rotation
        self.side = side
        self.is_via = is_via
        self.is_plated = is_plated
        self.hole_dia = hole_dia


class NetlistMatcher:
    """Loads an IPC-356 file and matches its records to the gerber nets."""

    # IPC-356 access_layer codes
    _ACCESS_TOP = 1
    _ACCESS_BOTTOM = 2
    _ACCESS_BOTH = 0  # through-hole

    def __init__(self, netlist_path: Path) -> None:
        self._path = Path(netlist_path)
        self._netlist = ipc356.Netlist.open(str(self._path))
        self._records = list(self._netlist.test_records)
        self._net_names: dict[int, str] = {}
        self._pads: list[Pad] = []
        logger.info(
            "Loaded IPC-356 %s: %d records, %d named nets",
            self._path.name, len(self._records),
            len(set(r.net_name for r in self._records if r.net_name)),
        )

    @property
    def net_names(self) -> dict[int, str]:
        return self._net_names

    @property
    def pads(self) -> list[Pad]:
        return self._pads

    def match(self, tracer: NetTracer) -> None:
        """Resolve IPC records against the gerber-derived nets.

        Populates ``self._net_names`` (gerber net_id → name) and
        ``self._pads`` (per-record Pad objects with their net_id resolved).
        """
        # name -> list of gerber net_ids that records of this name landed on
        name_to_nets: dict[str, list[int]] = defaultdict(list)
        # net_id -> Counter of names seen at this net
        net_to_names: dict[int, Counter] = defaultdict(Counter)
        unmatched = 0

        for rec in self._records:
            x_mm = MM(rec.x, rec.unit)
            y_mm = MM(rec.y, rec.unit)
            side_hint = self._side_for(rec)
            net_id = tracer.find_net_at(x_mm, y_mm, side_hint=side_hint)

            pad = Pad(
                ref=rec.ref_des,
                pin=str(rec.pin_num) if rec.pin_num is not None else None,
                net_name=rec.net_name,
                net_id=net_id,
                x=x_mm,
                y=y_mm,
                w=MM(rec.w or 0.0, rec.unit),
                h=MM(rec.h or 0.0, rec.unit),
                rotation=rec.rotation or 0.0,
                side=side_hint.value if side_hint else "both",
                is_via=rec.is_via,
                is_plated=rec.is_plated,
                hole_dia=MM(rec.hole_dia or 0.0, rec.unit),
            )
            self._pads.append(pad)

            if net_id is None:
                unmatched += 1
                continue
            if rec.net_name:
                name_to_nets[rec.net_name].append(net_id)
                net_to_names[net_id][rec.net_name] += 1

        if unmatched:
            logger.warning(
                "IPC-356: %d/%d records did not land on any gerber net "
                "(possible origin offset)",
                unmatched, len(self._records),
            )

        # For each gerber net, take the most-voted name. Warn on conflicts.
        for net_id, counter in net_to_names.items():
            (name, count), = counter.most_common(1)
            if len(counter) > 1:
                logger.warning(
                    "IPC-356: net %d has conflicting names %s — likely a short",
                    net_id, dict(counter),
                )
            self._net_names[net_id] = name

        # Warn when one name spans multiple disconnected gerber nets — likely
        # a connectivity gap in our trace (e.g., a thermal we treated as cut).
        for name, ids in name_to_nets.items():
            distinct = set(ids)
            if len(distinct) > 1:
                logger.warning(
                    "IPC-356: net %r spans %d gerber components %s — "
                    "trace missed connectivity",
                    name, len(distinct), sorted(distinct),
                )

        logger.info(
            "IPC-356: named %d/%d traced nets",
            len(self._net_names), tracer.net_count,
        )

    def _side_for(self, rec: ipc356.TestRecord) -> Side | None:
        """Translate IPC access_layer to a Side hint for find_net_at."""
        if rec.access_layer == self._ACCESS_TOP:
            return Side.TOP
        if rec.access_layer == self._ACCESS_BOTTOM:
            return Side.BOTTOM
        return None  # 0 = both, others = inner


def find_netlist(gerber_dir: Path) -> Path | None:
    """Search a gerber directory for an IPC-356 netlist file."""
    if not gerber_dir.is_dir():
        return None
    for ext in (".d356", ".ipc", ".IPC", ".D356"):
        for f in sorted(gerber_dir.iterdir()):
            if f.suffix == ext:
                return f
    return None
