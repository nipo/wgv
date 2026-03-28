"""Board model — central orchestrator for WGV."""

from __future__ import annotations

import logging
from pathlib import Path

from wgv.csv.bom import BomEntry, parse_bom_csv
from wgv.csv.merge import merge_bom_placement
from wgv.csv.placement import PlacementEntry, parse_placement_csv
from wgv.gerber.layers import BoardLayer
from wgv.gerber.parser import board_bounding_box, identify_layers, load_layer_stack
from wgv.site.generator import generate_site

logger = logging.getLogger(__name__)


class Board:
    """Represents a loaded PCB board ready for rendering.

    Usage::

        board = Board(Path("gerbers/"))
        print(board.bounds)
        for layer in board.layers:
            print(layer.display_name)
        board.generate(Path("output/"))
    """

    def __init__(
        self,
        gerber_path: Path,
        bom_csv: Path | None = None,
        placement_csv: Path | None = None,
    ) -> None:
        self._gerber_path = Path(gerber_path)
        self._bom_csv = Path(bom_csv) if bom_csv else None
        self._placement_csv = Path(placement_csv) if placement_csv else None

        self._stack = load_layer_stack(self._gerber_path)
        self._layers = identify_layers(self._stack)
        self._bounds = board_bounding_box(self._layers)

        # Parse CSV data
        self._bom: list[BomEntry] | None = None
        self._placement: list[PlacementEntry] | None = None
        if self._bom_csv:
            self._bom = parse_bom_csv(self._bom_csv)
        if self._placement_csv:
            self._placement = parse_placement_csv(self._placement_csv)

    @property
    def name(self) -> str:
        """Board name, auto-detected by gerbonara or derived from path."""
        return self._stack.board_name or self._gerber_path.stem

    @property
    def generator(self) -> str | None:
        """EDA tool that generated these files, if detected."""
        return self._stack.generator

    @property
    def layers(self) -> list[BoardLayer]:
        """All identified layers, sorted by z-order."""
        return self._layers

    @property
    def bounds(self) -> tuple[tuple[float, float], tuple[float, float]] | None:
        """Board bounding box as ((min_x, min_y), (max_x, max_y)) in mm.

        None if no geometry was found.
        """
        return self._bounds

    @property
    def width_mm(self) -> float:
        """Board width in mm."""
        assert self._bounds is not None, "Board has no geometry"
        (min_x, _), (max_x, _) = self._bounds
        return max_x - min_x

    @property
    def height_mm(self) -> float:
        """Board height in mm."""
        assert self._bounds is not None, "Board has no geometry"
        (_, min_y), (_, max_y) = self._bounds
        return max_y - min_y

    @property
    def components(self) -> list[dict]:
        """Merged BOM + placement component list."""
        return merge_bom_placement(self._bom, self._placement)

    def _placement_to_gerber_offset(self) -> tuple[float, float]:
        """Compute the (dx, dy) offset to convert placement coords to gerber coords.

        KiCad (and some other EDA tools) can use a different origin for
        placement/drill files vs gerber files. We detect this by aligning the
        center of the placement bounding box with the center of the gerber
        bounding box.

        Returns (offset_x, offset_y) such that:
            gerber_x = placement_x + offset_x
            gerber_y = placement_y + offset_y
        """
        if not self._placement or self._bounds is None:
            return (0.0, 0.0)

        placed = [p for p in self._placement]
        if not placed:
            return (0.0, 0.0)

        # Placement bounding box center
        px_min = min(p.x for p in placed)
        px_max = max(p.x for p in placed)
        py_min = min(p.y for p in placed)
        py_max = max(p.y for p in placed)
        place_cx = (px_min + px_max) / 2
        place_cy = (py_min + py_max) / 2

        # Gerber bounding box center
        (gx_min, gy_min), (gx_max, gy_max) = self._bounds
        gerber_cx = (gx_min + gx_max) / 2
        gerber_cy = (gy_min + gy_max) / 2

        offset_x = gerber_cx - place_cx
        offset_y = gerber_cy - place_cy

        if abs(offset_x) > 0.5 or abs(offset_y) > 0.5:
            logger.info(
                "Detected placement-to-gerber offset: dx=%.2f dy=%.2f mm",
                offset_x, offset_y,
            )

        return (offset_x, offset_y)

    def generate(
        self,
        output_dir: Path,
        *,
        zoom_min: int = 0,
        zoom_max: int = 6,
        jobs: int | None = None,
    ) -> None:
        """Generate the complete static viewer site.

        Args:
            output_dir: Directory to write the static site to.
            zoom_min: Minimum zoom level for tile pyramid.
            zoom_max: Maximum zoom level for tile pyramid.
            jobs: Number of parallel workers (default: CPU count).
        """
        assert self._bounds is not None, "Cannot render a board with no geometry"

        components = self.components if (self._bom or self._placement) else None
        placement_offset = self._placement_to_gerber_offset()

        generate_site(
            board_name=self.name,
            generator=self.generator,
            layers=self._layers,
            bounds=self._bounds,
            components=components,
            placement_offset=placement_offset,
            output_dir=Path(output_dir),
            zoom_min=zoom_min,
            zoom_max=zoom_max,
        )
