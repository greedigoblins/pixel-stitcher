"""Self-check: fill types sew, DXP keeps the long diagonal, no trim on 8-neighbors."""

from math import sqrt
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pyembroidery import STITCH, TRIM

from app.models import FILL_BLOCK, FILL_DXP, FILL_LONG, FILL_SATIN, FILL_TATAMI, empty_project
from app.stitch_engine import MM, build_pattern, cell_mm


def _blob(fill: str, cells: list[tuple[int, int]], grid: int = 8):
    p = empty_project(grid=grid)
    p.fill = fill
    for x, y in cells:
        p.pixels[y][x] = 0
    return p


def _cmds(pattern):
    return [c for _x, _y, c in pattern.stitches]


def _max_stitch_mm(pattern) -> float:
    last = None
    best = 0.0
    for x, y, cmd in pattern.stitches:
        if cmd == STITCH and last is not None:
            d = sqrt((x - last[0]) ** 2 + (y - last[1]) ** 2) / MM
            if d > best:
                best = d
        if cmd in (STITCH,):
            last = (x, y)
        else:
            last = None
    return best


def main() -> None:
    two = [(0, 0), (1, 0)]
    counts = {}
    for fill in (FILL_BLOCK, FILL_TATAMI, FILL_SATIN, FILL_LONG, FILL_DXP):
        pat, n = build_pattern(_blob(fill, two))
        assert n > 0, fill
        assert TRIM not in _cmds(pat), f"{fill} trimmed a touching pair"
        counts[fill] = n

    # Sparse long pull should use fewer stitches than dense block/satin.
    assert counts[FILL_LONG] < counts[FILL_BLOCK]
    assert counts[FILL_LONG] < counts[FILL_SATIN]

    # DXP: diagonal neighbors are one blob, no trim; includes ~full diagonal.
    diag = _blob(FILL_DXP, [(0, 0), (1, 1)])
    pat, n = build_pattern(diag)
    assert n > 0
    assert TRIM not in _cmds(pat)
    cell = cell_mm(diag)
    assert _max_stitch_mm(pat) > cell * 1.2, _max_stitch_mm(pat)

    # Default fill is block (legacy JSON).
    legacy = empty_project(grid=8)
    assert legacy.fill == FILL_BLOCK
    legacy.pixels[0][0] = 0
    _, n_default = build_pattern(legacy)
    _, n_block = build_pattern(_blob(FILL_BLOCK, [(0, 0)]))
    assert n_default == n_block

    print("ok", counts)


if __name__ == "__main__":
    main()
