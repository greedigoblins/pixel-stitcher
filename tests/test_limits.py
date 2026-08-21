"""Limits, compact palette, QR encode."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pydantic import ValidationError

from app.models import (
    DEFAULT_SIZE_MM,
    DEFAULT_THREADS,
    MAX_GRID,
    MAX_SIZE_MM,
    MAX_THREADS,
    Project,
    compact_unused_palette,
    empty_project,
)
from app.qr import project_from_qr, qr_grid_size


def main() -> None:
    p = empty_project(grid=8)
    assert p.max_threads == DEFAULT_THREADS
    assert len(p.palette) == DEFAULT_THREADS
    assert p.size_mm == DEFAULT_SIZE_MM

    big = empty_project(grid=MAX_GRID)
    assert big.width == 69

    p.size_mm = MAX_SIZE_MM
    assert p.size_mm == 1000

    try:
        Project.model_validate({**p.model_dump(), "size_mm": 1001})
        raise AssertionError("size 1001 should fail")
    except ValidationError:
        pass

    try:
        Project.model_validate({**empty_project(grid=8).model_dump(), "width": 70, "height": 70, "pixels": [[-1] * 70] * 70})
        raise AssertionError("grid 70 should fail")
    except ValidationError:
        pass

    pal = p.palette
    pixels = [[-1 for _ in range(8)] for _ in range(8)]
    pixels[0][0] = 2
    pixels[0][1] = 2
    compact_pal, compact_px = compact_unused_palette(pal, pixels)
    assert len(compact_pal) == 1
    assert compact_px[0][0] == 0

    qr = project_from_qr("HELLO")
    assert qr["version"] == 1
    assert qr["error"] == "H"
    assert qr["grid"] == qr_grid_size(1) == 29
    assert qr["quiet_zone"] == 4
    assert qr["warning"] is None
    proj = qr["project"]
    assert len(proj["palette"]) == 2
    # Finder pattern: top-left module inside quiet zone is dark.
    qz = qr["quiet_zone"]
    assert proj["pixels"][qz][qz] == 0
    # Quiet zone itself is light.
    assert proj["pixels"][0][0] == 1

    none = project_from_qr("HELLO", quiet_zone=0)
    assert none["grid"] == 21
    assert none["quiet_zone"] == 0
    assert none["warning"]
    assert none["project"]["pixels"][0][0] == 0

    forced = project_from_qr("HELLO", version=5, error="M")
    assert forced["version"] == 5
    assert forced["error"] == "M"
    assert forced["grid"] == qr_grid_size(5)

    v11 = project_from_qr("x" * 80, version=11, error="L")
    assert v11["version"] == 11
    assert v11["grid"] == 69

    try:
        project_from_qr("x" * 4000)
        raise AssertionError("oversized QR should fail")
    except ValueError:
        pass

    print("ok", qr["version"], qr["error"], qr["grid"])


if __name__ == "__main__":
    main()
