from __future__ import annotations

from collections import defaultdict, deque
from math import sqrt

from pyembroidery import (
    COLOR_CHANGE,
    END,
    JUMP,
    STITCH,
    TRIM,
    EmbPattern,
    EmbThread,
)

from .models import (
    FILL_BLOCK,
    FILL_DXP,
    FILL_LABELS,
    FILL_SATIN,
    FILL_TATAMI,
    Project,
    cell_mm,
    outline_hex,
    outline_thread_name,
)

# Embroidery units are 0.1 mm
MM = 10.0
# Dense tatami-style fill (was sparse at 0.45 / 2.5)
ROW_SPACING_MM = 0.28
STITCH_LEN_MM = 1.2
LONG_SPACING_MM = 1.2
# Jump farther than this → trim so thread doesn't drag across work
TRIM_JUMP_MM = 8.0

_NEIGH4 = ((1, 0), (-1, 0), (0, 1), (0, -1))
_NEIGH8 = _NEIGH4 + ((1, 1), (1, -1), (-1, 1), (-1, -1))


def _hex_to_thread(hex_color: str, name: str = "") -> EmbThread:
    h = hex_color.lstrip("#")
    thread = EmbThread()
    thread.set_color(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    thread.description = name or hex_color
    return thread


def _used_color_indices(project: Project) -> list[int]:
    used: set[int] = set()
    for row in project.pixels:
        for idx in row:
            if idx >= 0:
                used.add(idx)
    return sorted(used)


def _row_xs(
    x0: float, width: float, stitch_len: float, stagger: bool, row_i: int
) -> list[float]:
    """Left-to-right stitch x positions, always including both ends."""
    x1 = x0 + width
    offset = (stitch_len * 0.5) if (stagger and row_i % 2) else 0.0
    xs = [x0]
    t = offset if offset else stitch_len
    while x0 + t < x1 - 0.05:
        xs.append(x0 + t)
        t += stitch_len
    if xs[-1] < x1 - 0.01:
        xs.append(x1)
    return xs


def _fill_rect(
    pattern: EmbPattern,
    x0: float,
    y0: float,
    width: float,
    height: float,
    *,
    left_to_right: bool,
    invert_rows: bool,
    continue_from: bool,
    stagger: bool = False,
) -> tuple[int, float, float]:
    """
    Fill a rectangle with dense alternating rows.
    Uses an odd row-step count so the needle exits on the opposite
    side from where it entered (better continuous travel).
    """
    spacing = ROW_SPACING_MM * MM
    stitch_len = STITCH_LEN_MM * MM
    rows = max(3, int(height / spacing))
    if rows % 2 == 0:
        rows += 1  # odd steps → even line count → exit opposite side
    count = 0
    end_x, end_y = x0, y0

    for i in range(rows + 1):
        if invert_rows:
            y = y0 + height - min(i * spacing, height)
        else:
            y = y0 + min(i * spacing, height)

        go_right = left_to_right if (i % 2 == 0) else (not left_to_right)
        xa, xb = (x0, x0 + width) if go_right else (x0 + width, x0)

        if i == 0 and not continue_from:
            pattern.add_stitch_absolute(JUMP, xa, y)
            pattern.add_stitch_absolute(STITCH, xa, y)
            count += 1
        else:
            pattern.add_stitch_absolute(STITCH, xa, y)
            count += 1
        end_x, end_y = xa, y

        if stagger:
            xs = _row_xs(x0, width, stitch_len, True, i)
            if not go_right:
                xs = list(reversed(xs))
            rest = xs[1:]
        else:
            dist = abs(xb - xa)
            steps = max(1, int(dist / stitch_len))
            rest = [xa + (xb - xa) * s / steps for s in range(1, steps + 1)]

        for x in rest:
            pattern.add_stitch_absolute(STITCH, x, y)
            count += 1
            end_x, end_y = x, y

    return count, end_x, end_y


def _cells_for_color(project: Project, thread_idx: int) -> set[tuple[int, int]]:
    return {
        (x, y)
        for y in range(project.height)
        for x in range(project.width)
        if project.pixels[y][x] == thread_idx
    }


def _connected_components(
    cells: set[tuple[int, int]], *, diag: bool = False
) -> list[set[tuple[int, int]]]:
    neigh = _NEIGH8 if diag else _NEIGH4
    remaining = set(cells)
    comps: list[set[tuple[int, int]]] = []
    while remaining:
        start = next(iter(remaining))
        q = deque([start])
        remaining.remove(start)
        comp = {start}
        while q:
            x, y = q.popleft()
            for dx, dy in neigh:
                nxt = (x + dx, y + dy)
                if nxt in remaining:
                    remaining.remove(nxt)
                    comp.add(nxt)
                    q.append(nxt)
        comps.append(comp)
    comps.sort(key=len, reverse=True)
    return comps


def _touching(
    a: tuple[int, int], b: tuple[int, int], *, diag: bool
) -> bool:
    dx = abs(a[0] - b[0])
    dy = abs(a[1] - b[1])
    if dx == 0 and dy == 0:
        return False
    if diag:
        return dx <= 1 and dy <= 1
    return dx + dy == 1


def _order_touching(
    comp: set[tuple[int, int]], *, diag: bool
) -> list[tuple[int, int]]:
    """Walk a blob preferring neighbors so adjacent pixels sew without a trim."""
    remaining = set(comp)
    start = min(remaining, key=lambda p: (p[1], p[0]))
    path = [start]
    remaining.remove(start)
    neigh = _NEIGH8 if diag else _NEIGH4
    while remaining:
        x, y = path[-1]
        local = [
            (x + dx, y + dy) for dx, dy in neigh if (x + dx, y + dy) in remaining
        ]
        if local:
            nxt = min(local, key=lambda p: (p[1], p[0]))
        else:
            nxt = min(
                remaining, key=lambda p: (p[0] - x) ** 2 + (p[1] - y) ** 2
            )
        path.append(nxt)
        remaining.remove(nxt)
    return path


def _row_strips(comp: set[tuple[int, int]]) -> list[tuple[int, int, int]]:
    """Contiguous horizontal runs: (x0, x1_inclusive, y)."""
    by_row: dict[int, list[int]] = defaultdict(list)
    for x, y in comp:
        by_row[y].append(x)
    strips: list[tuple[int, int, int]] = []
    for y in sorted(by_row.keys()):
        xs = sorted(by_row[y])
        start = xs[0]
        prev = xs[0]
        for x in xs[1:]:
            if x == prev + 1:
                prev = x
                continue
            strips.append((start, prev, y))
            start = prev = x
        strips.append((start, prev, y))
    return strips


def _order_strips(strips: list[tuple[int, int, int]]) -> list[tuple[int, int, int]]:
    """Bottom→top, left→right within a row (direction chosen later per strip)."""
    return sorted(strips, key=lambda s: (-s[2], s[0]))


def _cell_origin(x: int, y: int, side: float) -> tuple[float, float]:
    """Screen y=0 maps to machine y=0 (no flip — matches editor orientation)."""
    return x * side, y * side


def _dist2(a: tuple[float, float], b: tuple[float, float]) -> float:
    return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2


def _travel_to(
    pattern: EmbPattern,
    x: float,
    y: float,
    last: tuple[float, float] | None,
    *,
    no_trim: bool = False,
) -> None:
    if last is None:
        pattern.add_stitch_absolute(JUMP, x, y)
        return
    lx, ly = last
    dist_mm = ((x - lx) ** 2 + (y - ly) ** 2) ** 0.5 / MM
    if dist_mm <= 0.15:
        return
    if not no_trim and dist_mm >= TRIM_JUMP_MM:
        pattern.add_command(TRIM)
    pattern.add_stitch_absolute(JUMP, x, y)


def _add_span(
    pattern: EmbPattern,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    *,
    continue_from: bool,
) -> tuple[int, float, float]:
    """One pull from edge to edge. DST encoder splits if longer than 12.1 mm."""
    count = 0
    if not continue_from:
        pattern.add_stitch_absolute(JUMP, x0, y0)
    pattern.add_stitch_absolute(STITCH, x0, y0)
    count += 1
    pattern.add_stitch_absolute(STITCH, x1, y1)
    count += 1
    return count, x1, y1


def _unique_pts(
    pts: list[tuple[float, float]], eps: float = 1e-6
) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for p in pts:
        if not any(abs(p[0] - q[0]) < eps and abs(p[1] - q[1]) < eps for q in out):
            out.append(p)
    return out


def _farthest_pair(
    pts: list[tuple[float, float]],
) -> tuple[tuple[float, float], tuple[float, float]] | None:
    if len(pts) < 2:
        return None
    best = (pts[0], pts[1])
    best_d = -1.0
    for i, a in enumerate(pts):
        for b in pts[i + 1 :]:
            d = (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2
            if d > best_d:
                best_d = d
                best = (a, b)
    return best


def _clip_box(
    x0: float, y0: float, s: float, x: float, y: float
) -> tuple[float, float] | None:
    if x0 - 1e-6 <= x <= x0 + s + 1e-6 and y0 - 1e-6 <= y <= y0 + s + 1e-6:
        return min(max(x, x0), x0 + s), min(max(y, y0), y0 + s)
    return None


def _intersect_sum(
    x0: float, y0: float, s: float, c: float
) -> tuple[tuple[float, float], tuple[float, float]] | None:
    pts: list[tuple[float, float]] = []
    for x, y in (
        (x0, c - x0),
        (x0 + s, c - (x0 + s)),
        (c - y0, y0),
        (c - (y0 + s), y0 + s),
    ):
        p = _clip_box(x0, y0, s, x, y)
        if p:
            pts.append(p)
    return _farthest_pair(_unique_pts(pts))


def _intersect_diff(
    x0: float, y0: float, s: float, c: float
) -> tuple[tuple[float, float], tuple[float, float]] | None:
    pts: list[tuple[float, float]] = []
    for x, y in (
        (x0, x0 - c),
        (x0 + s, x0 + s - c),
        (c + y0, y0),
        (c + y0 + s, y0 + s),
    ):
        p = _clip_box(x0, y0, s, x, y)
        if p:
            pts.append(p)
    return _farthest_pair(_unique_pts(pts))


def _intercepts(mid: float, lo: float, hi: float, step: float) -> list[float]:
    vals: list[float] = []
    k = 0
    while True:
        c = mid + k * step
        if c > hi + 1e-9:
            break
        vals.append(c)
        k += 1
    k = -1
    while True:
        c = mid + k * step
        if c < lo - 1e-9:
            break
        vals.append(c)
        k -= 1
    return sorted(vals)


def _hatch_square(
    x0: float, y0: float, s: float, spacing: float, family: int
) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    """45° edge-to-edge chords, aligned so the full diagonal is included."""
    step = spacing * sqrt(2)
    segs: list[tuple[tuple[float, float], tuple[float, float]]] = []
    if family == 0:
        lo, hi, mid = x0 + y0, x0 + y0 + 2 * s, x0 + y0 + s
        for c in _intercepts(mid, lo, hi, step):
            hit = _intersect_sum(x0, y0, s, c)
            if hit:
                segs.append(hit)
    else:
        lo, hi, mid = x0 - y0 - s, x0 - y0 + s, x0 - y0
        for c in _intercepts(mid, lo, hi, step):
            hit = _intersect_diff(x0, y0, s, c)
            if hit:
                segs.append(hit)
    return segs


def _orient_segs(
    segs: list[tuple[tuple[float, float], tuple[float, float]]],
    last: tuple[float, float] | None,
) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    if not segs:
        return segs
    out = list(segs)
    if last is None:
        return [
            (a, b) if i % 2 == 0 else (b, a) for i, (a, b) in enumerate(out)
        ]
    d0 = _dist2(last, out[0][0])
    d1 = _dist2(last, out[0][1])
    if d1 < d0:
        out = [(b, a) for a, b in out]
    return [(a, b) if i % 2 == 0 else (b, a) for i, (a, b) in enumerate(out)]


def _cell_corners(
    gx: int, gy: int, side: float
) -> tuple[tuple[float, float], ...]:
    ox, oy = _cell_origin(gx, gy, side)
    return (
        (ox, oy),
        (ox + side, oy),
        (ox, oy + side),
        (ox + side, oy + side),
    )


def _cell_center(gx: int, gy: int, side: float) -> tuple[float, float]:
    ox, oy = _cell_origin(gx, gy, side)
    return ox + side * 0.5, oy + side * 0.5


def _dxp_degree(cell: tuple[int, int], comp: set[tuple[int, int]]) -> int:
    x, y = cell
    return sum(1 for dx, dy in _NEIGH8 if (x + dx, y + dy) in comp)


def _dxp_island_path(
    comp: set[tuple[int, int]], start: tuple[int, int]
) -> list[tuple[int, int]]:
    """Warnsdorff walk: unused 8-neighbors with fewest exits first; else nearest."""
    remaining = set(comp)
    path = [start]
    remaining.remove(start)
    while remaining:
        x, y = path[-1]
        local = [
            (x + dx, y + dy)
            for dx, dy in _NEIGH8
            if (x + dx, y + dy) in remaining
        ]
        if local:
            nxt = min(
                local,
                key=lambda p: (_dxp_degree(p, remaining), p[1], p[0]),
            )
        else:
            nxt = min(
                remaining,
                key=lambda p: (
                    (p[0] - x) ** 2 + (p[1] - y) ** 2,
                    p[1],
                    p[0],
                ),
            )
        path.append(nxt)
        remaining.remove(nxt)
    return path


def _dxp_start_cell(
    comp: set[tuple[int, int]],
    last: tuple[float, float] | None,
    side: float,
) -> tuple[int, int]:
    if last is None:
        return min(comp, key=lambda p: (_dxp_degree(p, comp), p[1], p[0]))
    return min(
        comp,
        key=lambda p: (_dist2(last, _cell_center(p[0], p[1], side)), p[1], p[0]),
    )


def _dxp_pick_island(
    islands: list[set[tuple[int, int]]],
    last: tuple[float, float] | None,
    side: float,
) -> set[tuple[int, int]]:
    if last is None:
        return min(
            islands,
            key=lambda c: min((p[1], p[0]) for p in c),
        )
    return min(
        islands,
        key=lambda c: min(
            _dist2(last, _cell_center(p[0], p[1], side)) for p in c
        ),
    )


def _dxp_layout(
    x0: float,
    y0: float,
    side: float,
    last: tuple[float, float] | None,
    next_cell: tuple[int, int] | None,
) -> tuple[
    list[tuple[tuple[float, float], tuple[float, float]]],
    list[tuple[tuple[float, float], tuple[float, float]]],
]:
    """Pick pass order + sweep so we enter near `last` and exit toward next cell.

    Never prefers a layout that jumps across the square between passes.
    """
    spacing = ROW_SPACING_MM * MM
    hatches = (
        _hatch_square(x0, y0, side, spacing, 0),
        _hatch_square(x0, y0, side, spacing, 1),
    )
    join_limit2 = (side * 0.4) ** 2
    target_pts = (
        _cell_corners(next_cell[0], next_cell[1], side) if next_cell else None
    )
    best: tuple[float, int, int, bool, bool] | None = None
    # score, fam_a, fam_b, rev_a, rev_b
    for fa, fb in ((0, 1), (1, 0)):
        for rev_a in (False, True):
            raw_a = hatches[fa][::-1] if rev_a else hatches[fa]
            oa = _orient_segs(raw_a, last)
            if not oa:
                continue
            a0, a1 = oa[0][0], oa[-1][1]
            for rev_b in (False, True):
                raw_b = hatches[fb][::-1] if rev_b else hatches[fb]
                ob = _orient_segs(raw_b, a1)
                if not ob:
                    continue
                b0, b1 = ob[0][0], ob[-1][1]
                join = _dist2(a1, b0)
                if join > join_limit2:
                    continue
                entry = 0.0 if last is None else _dist2(last, a0)
                exit_ = (
                    min(_dist2(b1, t) for t in target_pts) if target_pts else 0.0
                )
                score = entry + exit_
                cand = (score, fa, fb, rev_a, rev_b)
                if best is None or cand < best:
                    best = cand
    if best is None:
        # ponytail: fall back to current enter-from-last behaviour
        a = _orient_segs(hatches[0], last)
        end = a[-1][1] if a else last
        b = _orient_segs(hatches[1], end)
        return a, b
    _score, fa, fb, rev_a, rev_b = best
    raw_a = hatches[fa][::-1] if rev_a else hatches[fa]
    oa = _orient_segs(raw_a, last)
    raw_b = hatches[fb][::-1] if rev_b else hatches[fb]
    ob = _orient_segs(raw_b, oa[-1][1] if oa else last)
    return oa, ob


def _island_grid(
    comp: set[tuple[int, int]],
) -> dict[tuple[int, int], list[tuple[int, int]]]:
    """Grid vertices and 4-way edges that bound this island's pixels."""
    adj: dict[tuple[int, int], set[tuple[int, int]]] = defaultdict(set)
    for x, y in comp:
        for a, b in (
            ((x, y), (x + 1, y)),
            ((x, y + 1), (x + 1, y + 1)),
            ((x, y), (x, y + 1)),
            ((x + 1, y), (x + 1, y + 1)),
        ):
            adj[a].add(b)
            adj[b].add(a)
    return {v: sorted(nbrs) for v, nbrs in adj.items()}


def _nearest_grid_vertex(
    pos: tuple[float, float],
    vertices: list[tuple[int, int]],
    side: float,
) -> tuple[int, int]:
    px, py = pos
    return min(
        vertices,
        key=lambda v: (px - v[0] * side) ** 2 + (py - v[1] * side) ** 2,
    )


def _grid_bfs(
    start: tuple[int, int],
    goal: tuple[int, int],
    adj: dict[tuple[int, int], list[tuple[int, int]]],
) -> list[tuple[int, int]] | None:
    if start == goal:
        return [start]
    prev: dict[tuple[int, int], tuple[int, int] | None] = {start: None}
    q = deque([start])
    found = False
    while q:
        u = q.popleft()
        for v in adj.get(u, ()):
            if v in prev:
                continue
            prev[v] = u
            if v == goal:
                found = True
                q.clear()
                break
            q.append(v)
    if not found:
        return None
    path: list[tuple[int, int]] = []
    cur: tuple[int, int] | None = goal
    while cur is not None:
        path.append(cur)
        cur = prev[cur]
    path.reverse()
    return path


def _on_cell_boundary(
    pos: tuple[float, float], gx: int, gy: int, side: float
) -> bool:
    """Needle is already on this square's outline (shared corner or edge)."""
    slop = side * 0.2
    ox, oy = _cell_origin(gx, gy, side)
    x, y = pos
    on_box_x = ox - slop <= x <= ox + side + slop
    on_box_y = oy - slop <= y <= oy + side + slop
    on_vert = (abs(x - ox) <= slop or abs(x - (ox + side)) <= slop) and on_box_y
    on_horz = (abs(y - oy) <= slop or abs(y - (oy + side)) <= slop) and on_box_x
    return on_vert or on_horz


def _dxp_boundary_travel(
    pattern: EmbPattern,
    last: tuple[float, float],
    dest: tuple[float, float],
    comp: set[tuple[int, int]],
    side: float,
) -> tuple[int, tuple[float, float]]:
    """Sew along pixel grooves; stitch every grid corner to pin the thread."""
    adj = _island_grid(comp)
    verts = list(adj)
    if not verts:
        n, ex, ey = _add_span(
            pattern, last[0], last[1], dest[0], dest[1], continue_from=True
        )
        return n, (ex, ey)
    path = _grid_bfs(
        _nearest_grid_vertex(last, verts, side),
        _nearest_grid_vertex(dest, verts, side),
        adj,
    )
    points: list[tuple[float, float]] = []
    if path:
        points.extend((v[0] * side, v[1] * side) for v in path)
    points.append(dest)
    count = 0
    pos = last
    for pt in points:
        if _dist2(pos, pt) < 1.0:
            continue
        n, ex, ey = _add_span(
            pattern, pos[0], pos[1], pt[0], pt[1], continue_from=True
        )
        count += n
        pos = (ex, ey)
    return count, pos


def _stitch_segs(
    pattern: EmbPattern,
    segs: list[tuple[tuple[float, float], tuple[float, float]]],
    last: tuple[float, float] | None,
    *,
    no_trim: bool,
) -> tuple[int, tuple[float, float] | None]:
    count = 0
    pos = last
    for i, (a, b) in enumerate(segs):
        continue_from = False
        if pos is not None:
            if _dist2(pos, a) < 1.0:
                continue_from = True
            else:
                _travel_to(pattern, a[0], a[1], pos, no_trim=no_trim or i > 0)
                continue_from = True
        n, ex, ey = _add_span(
            pattern, a[0], a[1], b[0], b[1], continue_from=continue_from
        )
        count += n
        pos = (ex, ey)
        no_trim = True
    return count, pos


def _fill_horizontal_spans(
    pattern: EmbPattern,
    x0: float,
    y0: float,
    side: float,
    spacing: float,
    last: tuple[float, float] | None,
    *,
    no_trim: bool,
) -> tuple[int, tuple[float, float] | None]:
    n = max(2, round(side / spacing) + 1)
    segs = []
    for i in range(n):
        y = y0 + side * i / (n - 1)
        segs.append(((x0, y), (x0 + side, y)))
    segs = _orient_segs(segs, last)
    return _stitch_segs(pattern, segs, last, no_trim=no_trim)


def _fill_dxp_cell(
    pattern: EmbPattern,
    gx: int,
    gy: int,
    side: float,
    last: tuple[float, float] | None,
    next_cell: tuple[int, int] | None,
    island: set[tuple[int, int]],
    *,
    on_island: bool,
) -> tuple[int, tuple[float, float] | None]:
    ox, oy = _cell_origin(gx, gy, side)
    a, b = _dxp_layout(ox, oy, side, last, next_cell)
    entry = a[0][0] if a else (ox, oy)
    count = 0
    if last is None:
        pattern.add_stitch_absolute(JUMP, entry[0], entry[1])
        last = entry
    elif on_island and not _on_cell_boundary(last, gx, gy, side):
        n, last = _dxp_boundary_travel(pattern, last, entry, island, side)
        count += n
    elif on_island:
        if _dist2(last, entry) >= 1.0:
            n, ex, ey = _add_span(
                pattern, last[0], last[1], entry[0], entry[1], continue_from=True
            )
            count += n
            last = (ex, ey)
    else:
        _travel_to(pattern, entry[0], entry[1], last)
        last = entry
    n, pos = _stitch_segs(pattern, a, last, no_trim=True)
    count += n
    n, pos = _stitch_segs(pattern, b, pos, no_trim=True)
    return count + n, pos


def _fill_dxp_islands(
    pattern: EmbPattern,
    cells: set[tuple[int, int]],
    side: float,
    last_pos: tuple[float, float] | None,
) -> tuple[int, tuple[float, float] | None]:
    islands = _connected_components(cells, diag=True)
    count = 0
    remaining = islands[:]
    while remaining:
        island = _dxp_pick_island(remaining, last_pos, side)
        remaining.remove(island)
        start = _dxp_start_cell(island, last_pos, side)
        path = _dxp_island_path(island, start)
        last_cell: tuple[int, int] | None = None
        for i, (gx, gy) in enumerate(path):
            nxt = path[i + 1] if i + 1 < len(path) else None
            touching = last_cell is not None and _touching(
                last_cell, (gx, gy), diag=True
            )
            n, last_pos = _fill_dxp_cell(
                pattern,
                gx,
                gy,
                side,
                last_pos,
                nxt,
                island,
                on_island=touching,
            )
            count += n
            last_cell = (gx, gy)
    return count, last_pos


def _fill_strips(
    pattern: EmbPattern,
    comp: set[tuple[int, int]],
    side: float,
    last_pos: tuple[float, float] | None,
    *,
    stagger: bool,
) -> tuple[int, tuple[float, float] | None]:
    count = 0
    for x0, x1, gy in _order_strips(_row_strips(comp)):
        ox, oy = _cell_origin(x0, gy, side)
        width = (x1 - x0 + 1) * side
        height = side
        start_y = oy + height

        left_entry = (ox, start_y)
        right_entry = (ox + width, start_y)
        if last_pos is None:
            left_to_right = True
        else:
            left_to_right = _dist2(last_pos, left_entry) <= _dist2(
                last_pos, right_entry
            )

        start_x = left_entry[0] if left_to_right else right_entry[0]
        continue_from = False
        if last_pos is not None:
            entry = (start_x, start_y)
            if _dist2(last_pos, entry) < (side * 0.75) ** 2:
                continue_from = True
            else:
                _travel_to(pattern, start_x, start_y, last_pos)
                continue_from = True

        n, end_x, end_y = _fill_rect(
            pattern,
            ox,
            oy,
            width,
            height,
            left_to_right=left_to_right,
            invert_rows=True,
            continue_from=continue_from,
            stagger=stagger,
        )
        count += n
        last_pos = (end_x, end_y)
    return count, last_pos


def _fill_cells(
    pattern: EmbPattern,
    comp: set[tuple[int, int]],
    side: float,
    last_pos: tuple[float, float] | None,
    fill: str,
) -> tuple[int, tuple[float, float] | None]:
    spacing = (ROW_SPACING_MM if fill == FILL_SATIN else LONG_SPACING_MM) * MM
    count = 0
    last_cell: tuple[int, int] | None = None
    for gx, gy in _order_touching(comp, diag=False):
        ox, oy = _cell_origin(gx, gy, side)
        touching = last_cell is not None and _touching(
            last_cell, (gx, gy), diag=False
        )
        n, last_pos = _fill_horizontal_spans(
            pattern, ox, oy, side, spacing, last_pos, no_trim=touching
        )
        count += n
        last_cell = (gx, gy)
    return count, last_pos


def build_pattern(project: Project) -> tuple[EmbPattern, int]:
    """Convert project pixels to an EmbPattern. Returns (pattern, stitch_estimate)."""
    pattern = EmbPattern()
    pattern.extras["name"] = project.name[:8]
    side = cell_mm(project) * MM
    used = _used_color_indices(project)
    stitch_count = 0
    last_pos: tuple[float, float] | None = None
    fill = project.fill or FILL_BLOCK

    for color_i, thread_idx in enumerate(used):
        slot = project.palette[thread_idx]
        pattern.add_thread(_hex_to_thread(slot.hex, slot.name))
        if color_i > 0:
            pattern.add_command(TRIM)
            pattern.add_command(COLOR_CHANGE)
            last_pos = None

        cells = _cells_for_color(project, thread_idx)
        if fill == FILL_DXP:
            n, last_pos = _fill_dxp_islands(pattern, cells, side, last_pos)
            stitch_count += n
            continue
        for comp in _connected_components(cells, diag=False):
            if fill in (FILL_BLOCK, FILL_TATAMI):
                n, last_pos = _fill_strips(
                    pattern,
                    comp,
                    side,
                    last_pos,
                    stagger=(fill == FILL_TATAMI),
                )
            else:
                n, last_pos = _fill_cells(pattern, comp, side, last_pos, fill)
            stitch_count += n

    if project.outline_grid and any(
        idx >= 0 for row in project.pixels for idx in row
    ):
        n_outline, last_pos = _stitch_pixel_outline(pattern, project, last_pos, used)
        stitch_count += n_outline

    pattern.add_command(END)
    pattern.move_center_to_origin()
    return pattern, stitch_count


def _filled(project: Project, x: int, y: int) -> bool:
    if x < 0 or y < 0 or x >= project.width or y >= project.height:
        return False
    return project.pixels[y][x] >= 0


def _outline_edges(project: Project) -> tuple[set[tuple[int, int]], set[tuple[int, int]]]:
    """
    Unique grid edges that touch at least one filled cell.
    H: (x, y) = horizontal segment from grid (x,y)→(x+1,y)
    V: (x, y) = vertical segment from grid (x,y)→(x,y+1)
    """
    h_edges: set[tuple[int, int]] = set()
    v_edges: set[tuple[int, int]] = set()
    for y in range(project.height):
        for x in range(project.width):
            if not _filled(project, x, y):
                continue
            # Top, bottom, left, right of this cell
            h_edges.add((x, y))
            h_edges.add((x, y + 1))
            v_edges.add((x, y))
            v_edges.add((x + 1, y))
    return h_edges, v_edges


def _stitch_line(
    pattern: EmbPattern,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    *,
    continue_from: bool,
) -> tuple[int, float, float]:
    stitch_len = 1.0 * MM
    dist = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
    steps = max(1, int(dist / stitch_len))
    count = 0
    if not continue_from:
        pattern.add_stitch_absolute(JUMP, x0, y0)
    pattern.add_stitch_absolute(STITCH, x0, y0)
    count += 1
    ex, ey = x0, y0
    for s in range(1, steps + 1):
        t = s / steps
        ex = x0 + (x1 - x0) * t
        ey = y0 + (y1 - y0) * t
        pattern.add_stitch_absolute(STITCH, ex, ey)
        count += 1
    return count, ex, ey


def _chain_h_edges(edges: set[tuple[int, int]]) -> list[list[tuple[float, float]]]:
    """Merge contiguous horizontal edges into polylines in grid units."""
    by_y: dict[int, list[int]] = defaultdict(list)
    for x, y in edges:
        by_y[y].append(x)
    chains: list[list[tuple[float, float]]] = []
    for y, xs in by_y.items():
        xs = sorted(set(xs))
        if not xs:
            continue
        start = xs[0]
        prev = xs[0]
        for x in xs[1:]:
            if x == prev + 1:
                prev = x
                continue
            chains.append([(float(start), float(y)), (float(prev + 1), float(y))])
            start = prev = x
        chains.append([(float(start), float(y)), (float(prev + 1), float(y))])
    return chains


def _chain_v_edges(edges: set[tuple[int, int]]) -> list[list[tuple[float, float]]]:
    by_x: dict[int, list[int]] = defaultdict(list)
    for x, y in edges:
        by_x[x].append(y)
    chains: list[list[tuple[float, float]]] = []
    for x, ys in by_x.items():
        ys = sorted(set(ys))
        if not ys:
            continue
        start = ys[0]
        prev = ys[0]
        for y in ys[1:]:
            if y == prev + 1:
                prev = y
                continue
            chains.append([(float(x), float(start)), (float(x), float(prev + 1))])
            start = prev = y
        chains.append([(float(x), float(start)), (float(x), float(prev + 1))])
    return chains


def _stitch_pixel_outline(
    pattern: EmbPattern,
    project: Project,
    last_pos: tuple[float, float] | None,
    used_before: list[int],
) -> tuple[int, tuple[float, float] | None]:
    """Extra needle: grid lines only on/around filled (non-transparent) cells."""
    side = cell_mm(project) * MM
    h_edges, v_edges = _outline_edges(project)
    chains = _chain_h_edges(h_edges) + _chain_v_edges(v_edges)
    if not chains:
        return 0, last_pos

    if used_before:
        pattern.add_command(TRIM)
        pattern.add_command(COLOR_CHANGE)
        last_pos = None
    pattern.add_thread(
        _hex_to_thread(outline_hex(project), outline_thread_name(project))
    )

    count = 0
    # Prefer shorter travel: nearest-chain greedy
    remaining = chains[:]
    while remaining:
        if last_pos is None:
            idx = 0
            reverse = False
        else:
            best_i, best_rev, best_d = 0, False, float("inf")
            for i, chain in enumerate(remaining):
                for rev, pt in ((False, chain[0]), (True, chain[-1])):
                    px, py = pt[0] * side, pt[1] * side
                    d = _dist2(last_pos, (px, py))
                    if d < best_d:
                        best_d, best_i, best_rev = d, i, rev
            idx, reverse = best_i, best_rev
        chain = remaining.pop(idx)
        if reverse:
            chain = list(reversed(chain))
        x0, y0 = chain[0][0] * side, chain[0][1] * side
        x1, y1 = chain[1][0] * side, chain[1][1] * side
        continue_from = False
        if last_pos is not None:
            if _dist2(last_pos, (x0, y0)) < (side * 0.5) ** 2:
                continue_from = True
            else:
                _travel_to(pattern, x0, y0, last_pos)
                continue_from = True
        n, ex, ey = _stitch_line(
            pattern, x0, y0, x1, y1, continue_from=continue_from
        )
        # Double back for a heavier classic outline
        n2, ex, ey = _stitch_line(pattern, ex, ey, x0, y0, continue_from=True)
        count += n + n2
        last_pos = (ex, ey)

    return count, last_pos


def operator_summary(project: Project, stitch_count: int) -> str:
    used = _used_color_indices(project)
    cell = cell_mm(project)
    lines = [
        "Pixel Stitcher — Operator Sheet",
        f"Design: {project.name}",
        f"Size: {project.size_mm:.1f} x {project.size_mm:.1f} mm "
        f"({cell:.2f} mm/pixel)",
        f"Grid: {project.width} x {project.height}",
        f"Fill: {FILL_LABELS.get(project.fill, project.fill)}",
        f"Colors used: {len(used)}",
        f"Estimated stitches: {stitch_count}",
        "",
        f"{'Needle':<8}{'Name':<16}{'Hex':<10}{'Pixels':>8}",
        "-" * 42,
    ]
    for needle, idx in enumerate(used, start=1):
        slot = project.palette[idx]
        pixels = sum(1 for row in project.pixels for v in row if v == idx)
        name = (slot.name or f"Thread {needle}")[:14]
        lines.append(f"{needle:<8}{name:<16}{slot.hex:<10}{pixels:>8}")

    if project.outline_grid and used:
        next_needle = len(used) + 1
        name = outline_thread_name(project)[:14]
        lines.append(
            f"{next_needle:<8}{name:<16}{outline_hex(project):<10}"
            f"{sum(1 for row in project.pixels for v in row if v >= 0):>8}"
        )

    lines.extend(
        [
            "",
            "Notes:",
            "- Load threads in needle order above.",
            "- Transparent cells are not stitched.",
            "- DST does not embed colors; needle order is the color map.",
        ]
    )
    return "\n".join(lines) + "\n"
