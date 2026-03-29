"""Tile pyramid generation for Leaflet CRS.Simple."""

from __future__ import annotations

import io
import logging
import math
from dataclasses import dataclass
from pathlib import Path

import cairo
from gerbonara.utils import MM

from wgv.gerber.layers import BoardLayer
from wgv.render.cairo_backend import draw_primitive
from wgv.render.colors import CairoColor, rgba_int_to_float

logger = logging.getLogger(__name__)

TILE_SIZE = 256
PADDING_FACTOR = 0.05  # 5% padding around the board


@dataclass
class TileExtents:
    """Defines the mapping between board coordinates (mm) and tile space.

    The board is placed inside a square "world" whose side length is a
    power-of-two multiple of the tile size at zoom 0.  At zoom level z,
    the world is 2^z tiles wide and tall.

    We use Leaflet's L.CRS.Simple which maps pixel coordinates directly:
    at zoom z, one tile = TILE_SIZE pixels, so the world is 2^z * TILE_SIZE
    pixels wide.  We choose the world_size_mm so the board fits (with padding)
    at zoom 0 in one tile.
    """

    # Tile coordinate system: X increases right, Y increases downward.
    # Gerber coordinate system: X increases right, Y increases upward.
    # The Y axis is flipped between the two.
    origin_x: float  # left edge in gerber mm (min X)
    origin_y_top: float  # gerber Y corresponding to tile row 0 (max Y in gerber)
    world_size_mm: float  # side of the square world in mm

    @classmethod
    def from_bounds(
        cls,
        bounds: tuple[tuple[float, float], tuple[float, float]],
    ) -> TileExtents:
        """Create tile extents from a board bounding box.

        The world is a square whose side is the larger of width/height,
        padded, and used directly (no power-of-two rounding of the world
        itself — the zoom levels handle the power-of-two scaling).
        """
        (min_x, min_y), (max_x, max_y) = bounds
        width = max_x - min_x
        height = max_y - min_y
        pad = max(width, height) * PADDING_FACTOR
        padded_w = width + 2 * pad
        padded_h = height + 2 * pad
        world = max(padded_w, padded_h)

        # Center the board in the world square
        cx = (min_x + max_x) / 2
        cy = (min_y + max_y) / 2
        origin_x = cx - world / 2
        # origin_y_top = top of tile space = max gerber Y (+ padding)
        origin_y_top = cy + world / 2

        return cls(origin_x=origin_x, origin_y_top=origin_y_top, world_size_mm=world)

    def mm_per_pixel(self, zoom: int) -> float:
        """Physical size of one pixel at given zoom level."""
        tiles_per_side = 2**zoom
        return self.world_size_mm / (tiles_per_side * TILE_SIZE)

    def max_zoom_for_resolution(self, target_mm_per_pixel: float) -> int:
        """Compute the minimum zoom level that achieves the target resolution.

        Returns the zoom level where mm_per_pixel <= target_mm_per_pixel.
        """
        # mm_per_pixel at zoom z = world_size / (2^z * TILE_SIZE)
        # We want world_size / (2^z * TILE_SIZE) <= target
        # 2^z >= world_size / (target * TILE_SIZE)
        import math
        z = math.ceil(math.log2(self.world_size_mm / (target_mm_per_pixel * TILE_SIZE)))
        return max(0, z)

    def tile_bounds_mm(
        self, z: int, tx: int, ty: int
    ) -> tuple[float, float, float, float]:
        """Return (left, gerber_y_max, right, gerber_y_min) for tile (z, tx, ty).

        Returns gerber coordinates. tile_y_top has the larger gerber Y
        (since tile Y=0 is at the top = max gerber Y).
        """
        tiles_per_side = 2**z
        tile_mm = self.world_size_mm / tiles_per_side
        left = self.origin_x + tx * tile_mm
        # Tile row ty=0 starts at origin_y_top (max gerber Y)
        # and goes downward (decreasing gerber Y)
        gerber_y_max = self.origin_y_top - ty * tile_mm
        gerber_y_min = gerber_y_max - tile_mm
        return left, gerber_y_min, left + tile_mm, gerber_y_max

    def leaflet_bounds(self) -> list[list[float]]:
        """Return [[south, west], [north, east]] for Leaflet CRS.Simple.

        In CRS.Simple with default settings, LatLng maps to (y, x) in pixels.
        We define the world from (0,0) to (world_pixels, world_pixels) at zoom 0,
        but Leaflet works with LatLng so we use mm directly and let the
        viewer JS handle the scale.
        """
        return [
            [0, 0],
            [self.world_size_mm, self.world_size_mm],
        ]


def render_layer_tiles(
    layer: BoardLayer,
    extents: TileExtents,
    output_dir: Path,
    zoom_min: int = 0,
    zoom_max: int = 6,
) -> int:
    """Render all tiles for a single layer across all zoom levels.

    Args:
        layer: The board layer to render.
        extents: Tile coordinate extents.
        output_dir: Base directory for tiles (tiles will be at output_dir/{z}/{x}/{y}.png).
        zoom_min: Minimum zoom level.
        zoom_max: Maximum zoom level (inclusive).

    Returns:
        Number of non-empty tiles written.
    """
    color = rgba_int_to_float(layer.color)

    # Extract all primitives from the layer, converting to mm
    primitives = []
    for obj in layer.source_file.objects:
        primitives.extend(obj.to_primitives(unit=MM))

    if not primitives:
        logger.info("Layer %s has no primitives, skipping", layer.display_name)
        return 0

    # Compute bounding boxes for primitives for culling
    prim_bboxes = []
    for p in primitives:
        try:
            bbox = p.bounding_box()
            if bbox is not None:
                prim_bboxes.append(bbox)
            else:
                prim_bboxes.append(None)
        except Exception:
            prim_bboxes.append(None)

    total_tiles = 0
    for z in range(zoom_min, zoom_max + 1):
        n_tiles = _render_zoom_level(
            primitives, prim_bboxes, color, extents, output_dir, z
        )
        total_tiles += n_tiles
        logger.info(
            "Layer %s zoom %d: %d tiles", layer.display_name, z, n_tiles
        )

    return total_tiles


def _render_zoom_level(
    primitives: list,
    prim_bboxes: list,
    color: CairoColor,
    extents: TileExtents,
    output_dir: Path,
    z: int,
) -> int:
    """Render all tiles at a single zoom level. Returns count of non-empty tiles."""
    tiles_per_side = 2**z
    count = 0

    for ty in range(tiles_per_side):
        for tx in range(tiles_per_side):
            # Returns gerber coords: (left, y_min, right, y_max)
            tile_left, tile_y_min, tile_right, tile_y_max = extents.tile_bounds_mm(
                z, tx, ty
            )

            # Cull: find primitives that intersect this tile (in gerber coords)
            visible_indices = _cull_primitives(
                prim_bboxes, tile_left, tile_y_min, tile_right, tile_y_max
            )
            if not visible_indices:
                continue

            # Render the tile (pass gerber y_min as bottom, y_max as top)
            png_data = _render_single_tile(
                [primitives[i] for i in visible_indices],
                color,
                tile_left,
                tile_y_min,
                tile_right,
                tile_y_max,
            )
            if png_data is None:
                continue

            # Write tile
            tile_path = output_dir / str(z) / str(tx) / f"{ty}.png"
            tile_path.parent.mkdir(parents=True, exist_ok=True)
            tile_path.write_bytes(png_data)
            count += 1

    return count


def _cull_primitives(
    bboxes: list,
    tile_left: float,
    tile_y_min: float,
    tile_right: float,
    tile_y_max: float,
) -> list[int]:
    """Return indices of primitives whose bounding boxes intersect the tile.

    All coordinates are in gerber space (Y increases upward).
    """
    result = []
    for i, bbox in enumerate(bboxes):
        if bbox is None:
            result.append(i)
            continue
        (px_min, py_min), (px_max, py_max) = bbox
        # AABB intersection test in gerber coords
        if px_max < tile_left or px_min > tile_right:
            continue
        if py_max < tile_y_min or py_min > tile_y_max:
            continue
        result.append(i)
    return result


def _render_single_tile(
    primitives: list,
    color: CairoColor,
    tile_left: float,
    tile_bottom: float,
    tile_right: float,
    tile_top: float,
) -> bytes | None:
    """Render primitives to a single TILE_SIZE x TILE_SIZE transparent PNG.

    Tile bounds are in gerber coordinates:
    - tile_left/tile_right: gerber X range
    - tile_bottom/tile_top: gerber Y range (bottom < top, Y increases upward)

    Cairo pixel (0,0) is top-left, so we flip Y: gerber Y_top -> pixel Y=0.

    Returns PNG bytes, or None if the tile is empty after rendering.
    """
    tile_mm = tile_right - tile_left
    scale = TILE_SIZE / tile_mm  # pixels per mm

    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, TILE_SIZE, TILE_SIZE)
    ctx = cairo.Context(surface)

    # Set up coordinate transform: gerber mm -> Cairo pixels
    # X: pixel_x = (gerber_x - tile_left) * scale
    # Y: pixel_y = (tile_top - gerber_y) * scale  (flip Y)
    ctx.scale(scale, -scale)
    ctx.translate(-tile_left, -tile_top)

    # Draw all primitives
    for p in primitives:
        draw_primitive(ctx, p, color)

    # Check if tile has any non-transparent content
    if _is_surface_empty(surface):
        return None

    # Export to PNG bytes
    buf = io.BytesIO()
    surface.write_to_png(buf)
    return buf.getvalue()


def _is_surface_empty(surface: cairo.ImageSurface) -> bool:
    """Check if an ARGB32 surface has any non-transparent pixels."""
    # Access raw pixel data and check alpha channel
    data = bytes(surface.get_data())
    # ARGB32 format: each pixel is 4 bytes (B, G, R, A) in little-endian
    # Check every 4th byte starting at offset 3 (alpha channel)
    for i in range(3, len(data), 4):
        if data[i] != 0:
            return False
    return True
