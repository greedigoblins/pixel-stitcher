from __future__ import annotations

from io import BytesIO

import pyembroidery
from pyembroidery import COLOR_CHANGE, END, JUMP, STITCH, TRIM

from .models import Project, outline_hex, outline_thread_name
from .setup_sheet import render_setup_pdf
from .stitch_engine import build_pattern


def export_dst(project: Project) -> bytes:
    pattern, _ = build_pattern(project)
    buf = BytesIO()
    pyembroidery.write_dst(pattern, buf)
    return buf.getvalue()


def export_setup_pdf(project: Project) -> bytes:
    return render_setup_pdf(project)


def _used_indices(project: Project) -> list[int]:
    return sorted({idx for row in project.pixels for idx in row if idx >= 0})


def export_stats(project: Project) -> dict:
    pattern, stitch_count = build_pattern(project)
    used = _used_indices(project)
    needles = []
    for needle, idx in enumerate(used, start=1):
        slot = project.palette[idx]
        pixels = sum(1 for row in project.pixels for v in row if v == idx)
        needles.append(
            {
                "needle": needle,
                "name": slot.name,
                "hex": slot.hex,
                "pixels": pixels,
            }
        )
    if project.outline_grid and any(idx >= 0 for row in project.pixels for idx in row):
        needles.append(
            {
                "needle": len(needles) + 1,
                "name": outline_thread_name(project),
                "hex": outline_hex(project),
                "pixels": sum(1 for row in project.pixels for v in row if v >= 0),
                "outline_slot": project.outline_slot + 1,
            }
        )
    return {
        "stitch_count": stitch_count,
        "color_changes": max(0, len(needles) - 1),
        "needles": needles,
        "size_mm": project.size_mm,
        "cell_mm": project.size_mm / project.width,
        "outline_grid": project.outline_grid,
        "outline_slot": project.outline_slot + 1,
        "fill": project.fill,
    }


def export_stitch_path(project: Project) -> dict:
    """
    Embroidery path for on-screen simulation.
    Coordinates are in 0.1 mm units (pyembroidery), centered like the DST.
    """
    pattern, stitch_count = build_pattern(project)
    used = _used_indices(project)
    colors = [project.palette[idx].hex for idx in used]
    if project.outline_grid and any(idx >= 0 for row in project.pixels for idx in row):
        colors.append(outline_hex(project))

    points: list[dict] = []
    color_i = 0
    min_x = min_y = float("inf")
    max_x = max_y = float("-inf")

    for x, y, cmd in pattern.stitches:
        if cmd == END:
            break
        if cmd == COLOR_CHANGE:
            color_i = min(color_i + 1, max(0, len(colors) - 1))
            points.append({"x": x, "y": y, "cmd": "color", "c": color_i})
            continue
        if cmd == TRIM:
            points.append({"x": x, "y": y, "cmd": "trim", "c": color_i})
            continue
        if cmd == JUMP:
            kind = "jump"
        elif cmd == STITCH:
            kind = "stitch"
        else:
            continue

        points.append({"x": x, "y": y, "cmd": kind, "c": color_i})
        min_x, max_x = min(min_x, x), max(max_x, x)
        min_y, max_y = min(min_y, y), max(max_y, y)

    if not points or min_x == float("inf"):
        return {
            "points": [],
            "colors": colors,
            "bounds": {"min_x": 0, "min_y": 0, "max_x": 0, "max_y": 0},
            "stitch_count": 0,
        }

    return {
        "points": points,
        "colors": colors,
        "bounds": {
            "min_x": min_x,
            "min_y": min_y,
            "max_x": max_x,
            "max_y": max_y,
        },
        "stitch_count": stitch_count,
    }
