from __future__ import annotations

from collections import defaultdict, deque

from pyembroidery import (
    COLOR_CHANGE,
    END,
    JUMP,
    STITCH,
    TRIM,
    EmbPattern,
    EmbThread,
)

from .models import Project, cell_mm, outline_hex, outline_thread_name

# Embroidery units are 0.1 mm
MM = 10.0
# Dense tatami-style fill (was sparse at 0.45 / 2.5)
ROW_SPACING_MM = 0.28
STITCH_LEN_MM = 1.2
# Jump farther than this → trim so thread doesn't drag across work
TRIM_JUMP_MM = 8.0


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

        dist = abs(xb - xa)
        steps = max(1, int(dist / stitch_len))
        for s in range(1, steps + 1):
            t = s / steps
            x = xa + (xb - xa) * t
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


def _connected_components(cells: set[tuple[int, int]]) -> list[set[tuple[int, int]]]:
    remaining = set(cells)
    comps: list[set[tuple[int, int]]] = []
    while remaining:
        start = next(iter(remaining))
        q = deque([start])
        remaining.remove(start)
        comp = {start}
        while q:
            x, y = q.popleft()
            for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if (nx, ny) in remaining:
                    remaining.remove((nx, ny))
                    comp.add((nx, ny))
                    q.append((nx, ny))
        comps.append(comp)
    comps.sort(key=len, reverse=True)
    return comps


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
) -> None:
    if last is None:
        pattern.add_stitch_absolute(JUMP, x, y)
        return
    lx, ly = last
    dist_mm = ((x - lx) ** 2 + (y - ly) ** 2) ** 0.5 / MM
    if dist_mm <= 0.15:
        return
    if dist_mm >= TRIM_JUMP_MM:
        pattern.add_command(TRIM)
    pattern.add_stitch_absolute(JUMP, x, y)


def build_pattern(project: Project) -> tuple[EmbPattern, int]:
    """Convert project pixels to an EmbPattern. Returns (pattern, stitch_estimate)."""
    pattern = EmbPattern()
    pattern.extras["name"] = project.name[:8]
    side = cell_mm(project) * MM
    used = _used_color_indices(project)
    stitch_count = 0
    last_pos: tuple[float, float] | None = None

    for color_i, thread_idx in enumerate(used):
        slot = project.palette[thread_idx]
        pattern.add_thread(_hex_to_thread(slot.hex, slot.name))
        if color_i > 0:
            pattern.add_command(TRIM)
            pattern.add_command(COLOR_CHANGE)
            last_pos = None

        cells = _cells_for_color(project, thread_idx)
        for comp in _connected_components(cells):
            for x0, x1, gy in _order_strips(_row_strips(comp)):
                ox, oy = _cell_origin(x0, gy, side)
                width = (x1 - x0 + 1) * side
                height = side
                start_y = oy + height  # inverted rows start at far edge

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
                )
                stitch_count += n
                last_pos = (end_x, end_y)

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
