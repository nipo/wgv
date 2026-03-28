"""Gerber file loading and layer identification via gerbonara."""

from __future__ import annotations

import logging
import re
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from gerbonara import LayerStack
from gerbonara.utils import MM

from wgv.gerber.layers import BoardLayer, LayerType

logger = logging.getLogger(__name__)

# Mapping from gerbonara (side, use) keys to our LayerType enum.
# Built from LayerType values that are tuples.
_GERBONARA_KEY_TO_LAYER: dict[tuple[str, str], LayerType] = {
    lt.value: lt for lt in LayerType if isinstance(lt.value, tuple)
}


def load_layer_stack(path: Path) -> LayerStack:
    """Load gerber files from a directory or zip file.

    Returns a gerbonara LayerStack with auto-identified layers.
    """
    if path.is_file() and zipfile.is_zipfile(path):
        return LayerStack.open(str(path))
    elif path.is_dir():
        return LayerStack.open(str(path))
    else:
        raise ValueError(f"Path must be a directory or zip file: {path}")


def identify_layers(stack: LayerStack) -> list[BoardLayer]:
    """Map gerbonara's identified layers to our BoardLayer model.

    Returns a list of BoardLayer objects sorted by z-order.
    """
    layers: list[BoardLayer] = []

    # Graphic layers (copper, silk, mask, paste, outline)
    for (side, use), gerber_file in stack.graphic_layers.items():
        key = (side, use)
        layer_type = _GERBONARA_KEY_TO_LAYER.get(key)
        if layer_type is None:
            # Try matching inner layers with different numbering
            if m := re.match(r"inner_(\d+)", side):
                padded = f"inner_{int(m.group(1)):02d}"
                layer_type = _GERBONARA_KEY_TO_LAYER.get((padded, use))
            if layer_type is None:
                logger.warning("Unrecognized layer: side=%r use=%r, skipping", side, use)
                continue

        layers.append(BoardLayer(layer_type=layer_type, source_file=gerber_file))

    # Drill files
    if stack.drill_pth is not None:
        layers.append(BoardLayer(layer_type=LayerType.DRILL_PTH, source_file=stack.drill_pth))
    if stack.drill_npth is not None:
        layers.append(BoardLayer(layer_type=LayerType.DRILL_NPTH, source_file=stack.drill_npth))

    layers.sort(key=lambda bl: bl.z_order)
    return layers


def board_bounding_box(
    layers: list[BoardLayer],
) -> tuple[tuple[float, float], tuple[float, float]] | None:
    """Compute the overall bounding box across all layers.

    Returns ((min_x, min_y), (max_x, max_y)) in mm, or None if no layers
    have geometry.
    """
    overall_min_x = float("inf")
    overall_min_y = float("inf")
    overall_max_x = float("-inf")
    overall_max_y = float("-inf")
    found_any = False

    for bl in layers:
        bbox = bl.source_file.bounding_box(unit=MM)
        if bbox is None:
            continue
        (min_x, min_y), (max_x, max_y) = bbox
        overall_min_x = min(overall_min_x, min_x)
        overall_min_y = min(overall_min_y, min_y)
        overall_max_x = max(overall_max_x, max_x)
        overall_max_y = max(overall_max_y, max_y)
        found_any = True

    if not found_any:
        return None
    return (overall_min_x, overall_min_y), (overall_max_x, overall_max_y)
