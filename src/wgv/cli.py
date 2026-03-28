"""CLI entry point for WGV."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import click

from wgv.board import Board


@click.command()
@click.argument("gerber_path", type=click.Path(exists=True))
@click.option(
    "-o", "--output", "output_dir",
    type=click.Path(),
    default="output",
    help="Output directory for the static site.",
)
@click.option("--bom", type=click.Path(exists=True), help="BOM CSV file.")
@click.option("--placement", type=click.Path(exists=True), help="Placement CSV file.")
@click.option("--zoom-min", type=int, default=0, help="Minimum zoom level.")
@click.option("--zoom-max", type=int, default=6, help="Maximum zoom level.")
@click.option("-v", "--verbose", is_flag=True, help="Verbose logging.")
def main(
    gerber_path: str,
    output_dir: str,
    bom: str | None,
    placement: str | None,
    zoom_min: int,
    zoom_max: int,
    verbose: bool,
) -> None:
    """Generate a static PCB viewer from Gerber files.

    GERBER_PATH is a directory or zip file containing Gerber and drill files.
    """
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(levelname)s: %(message)s",
    )
    log = logging.getLogger("wgv")

    board = Board(
        gerber_path=Path(gerber_path),
        bom_csv=Path(bom) if bom else None,
        placement_csv=Path(placement) if placement else None,
    )

    log.info("Board: %s", board.name)
    if board.generator:
        log.info("Generator: %s", board.generator)
    log.info("Layers: %s", ", ".join(l.display_name for l in board.layers))

    if board.bounds is None:
        log.error("No geometry found in gerber files")
        sys.exit(1)

    log.info("Board size: %.1f x %.1f mm", board.width_mm, board.height_mm)
    log.info("Generating tiles (zoom %d-%d)...", zoom_min, zoom_max)

    board.generate(
        output_dir=Path(output_dir),
        zoom_min=zoom_min,
        zoom_max=zoom_max,
    )

    log.info("Done! Open %s/index.html in a browser.", output_dir)
