from __future__ import annotations

from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .models import FILL_LABELS, Project, cell_mm, outline_hex, outline_thread_name
from .stitch_engine import build_pattern

# A4 @ 150 DPI
PAGE_W = 1240
PAGE_H = 1754
MARGIN = 64


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _font(size: int, bold: bool = False) -> ImageFont.ImageFont:
    candidates = [
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf" if bold else None,
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/Library/Fonts/Arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else None,
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for path in candidates:
        if path and Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


def _used_needles(project: Project) -> list[dict]:
    used = sorted(
        {idx for row in project.pixels for idx in row if idx >= 0}
    )
    needles = []
    for needle, idx in enumerate(used, start=1):
        slot = project.palette[idx]
        pixels = sum(1 for row in project.pixels for v in row if v == idx)
        needles.append(
            {
                "needle": needle,
                "name": slot.name or f"Thread {needle}",
                "hex": slot.hex,
                "pixels": pixels,
                "rgb": _hex_to_rgb(slot.hex),
            }
        )
    if project.outline_grid and used:
        hex_color = outline_hex(project)
        needles.append(
            {
                "needle": len(needles) + 1,
                "name": outline_thread_name(project),
                "hex": hex_color,
                "pixels": sum(1 for row in project.pixels for v in row if v >= 0),
                "rgb": _hex_to_rgb(hex_color),
            }
        )
    return needles


def _preview_with_grid(project: Project, max_px: int = 520) -> Image.Image:
    """Pixel preview with light grid lines for operator matching."""
    n = project.width
    cell = max(8, max_px // n)
    size = n * cell
    img = Image.new("RGB", (size, size), (245, 245, 245))
    draw = ImageDraw.Draw(img)
    for y in range(n):
        for x in range(n):
            odd = (x + y) % 2 == 0
            base = (232, 232, 232) if odd else (245, 245, 245)
            draw.rectangle(
                [x * cell, y * cell, (x + 1) * cell - 1, (y + 1) * cell - 1],
                fill=base,
            )
    for y, row in enumerate(project.pixels):
        for x, idx in enumerate(row):
            if idx < 0 or idx >= len(project.palette):
                continue
            rgb = _hex_to_rgb(project.palette[idx].hex)
            draw.rectangle(
                [x * cell, y * cell, (x + 1) * cell - 1, (y + 1) * cell - 1],
                fill=rgb,
            )
    for i in range(n + 1):
        p = i * cell
        draw.line([(p, 0), (p, size)], fill=(180, 180, 180), width=1)
        draw.line([(0, p), (size, p)], fill=(180, 180, 180), width=1)
    draw.rectangle([0, 0, size - 1, size - 1], outline=(40, 40, 40), width=2)
    return img


def render_setup_pdf(project: Project) -> bytes:
    _, stitch_count = build_pattern(project)
    needles = _used_needles(project)
    cell = cell_mm(project)

    page = Image.new("RGB", (PAGE_W, PAGE_H), (255, 255, 255))
    draw = ImageDraw.Draw(page)

    title_font = _font(36, bold=True)
    h_font = _font(22, bold=True)
    body = _font(18)
    small = _font(15)
    mono = _font(18)

    y = MARGIN
    draw.text((MARGIN, y), "Pixel Stitcher — Operator Setup", fill=(28, 25, 22), font=title_font)
    y += 48
    draw.text((MARGIN, y), f"Design: {project.name}", fill=(40, 40, 40), font=h_font)
    y += 32
    meta = (
        f"Size: {project.size_mm:.0f} × {project.size_mm:.0f} mm  ·  "
        f"{cell:.2f} mm/pixel  ·  {project.width}×{project.height} grid  ·  "
        f"Fill: {FILL_LABELS.get(project.fill, project.fill)}  ·  "
        f"{stitch_count:,} stitches  ·  {len(needles)} needle(s)"
    )
    draw.text((MARGIN, y), meta, fill=(90, 90, 90), font=small)
    y += 40

    # Preview
    draw.text((MARGIN, y), "Design preview (flat colors)", fill=(40, 40, 40), font=h_font)
    y += 34
    preview = _preview_with_grid(project, max_px=520)
    preview_x = MARGIN
    page.paste(preview, (preview_x, y))
    preview_bottom = y + preview.height
    y = preview_bottom + 36

    # Needle table
    draw.text(
        (MARGIN, y),
        "Needle / thread color match",
        fill=(40, 40, 40),
        font=h_font,
    )
    y += 28
    draw.text(
        (MARGIN, y),
        "Match machine threads as closely as possible to each swatch and hex code.",
        fill=(90, 90, 90),
        font=small,
    )
    y += 36

    # Column headers
    row_h = 56
    swatch = 40
    cols = {
        "needle": MARGIN,
        "swatch": MARGIN + 70,
        "hex": MARGIN + 70 + swatch + 24,
        "name": MARGIN + 70 + swatch + 24 + 130,
        "pixels": PAGE_W - MARGIN - 100,
    }
    draw.rectangle(
        [MARGIN - 8, y - 8, PAGE_W - MARGIN + 8, y + 28],
        fill=(240, 238, 234),
    )
    draw.text((cols["needle"], y), "Needle", fill=(60, 60, 60), font=small)
    draw.text((cols["swatch"], y), "Color", fill=(60, 60, 60), font=small)
    draw.text((cols["hex"], y), "Hex", fill=(60, 60, 60), font=small)
    draw.text((cols["name"], y), "Name", fill=(60, 60, 60), font=small)
    draw.text((cols["pixels"], y), "Pixels", fill=(60, 60, 60), font=small)
    y += 36

    if not needles:
        draw.text((MARGIN, y), "No stitches — paint pixels first.", fill=(140, 60, 60), font=body)
        y += 40
    else:
        for i, n in enumerate(needles):
            if y + row_h > PAGE_H - 160:
                break
            if i % 2 == 1:
                draw.rectangle(
                    [MARGIN - 8, y - 6, PAGE_W - MARGIN + 8, y + row_h - 10],
                    fill=(250, 248, 245),
                )
            draw.text(
                (cols["needle"], y + 8),
                str(n["needle"]),
                fill=(20, 20, 20),
                font=h_font,
            )
            sx, sy = cols["swatch"], y
            draw.rectangle(
                [sx, sy, sx + swatch, sy + swatch],
                fill=n["rgb"],
                outline=(30, 30, 30),
                width=2,
            )
            draw.text((cols["hex"], y + 10), n["hex"], fill=(20, 20, 20), font=mono)
            draw.text((cols["name"], y + 10), n["name"][:28], fill=(40, 40, 40), font=body)
            draw.text(
                (cols["pixels"], y + 10),
                str(n["pixels"]),
                fill=(60, 60, 60),
                font=body,
            )
            y += row_h

    # Notes footer
    notes_y = max(y + 24, PAGE_H - 140)
    draw.line([(MARGIN, notes_y), (PAGE_W - MARGIN, notes_y)], fill=(200, 200, 200), width=1)
    notes_y += 16
    notes = [
        "Notes for operator:",
        "• Load threads in needle order shown above. DST color stops follow this order.",
        "• Use the swatch and hex code to pick the closest available thread.",
        "• Checkerboard / empty cells are not stitched (fabric shows through).",
        "• DST files do not store RGB colors — this sheet is the color authority.",
    ]
    for line in notes:
        draw.text((MARGIN, notes_y), line, fill=(70, 70, 70), font=small)
        notes_y += 22

    buf = BytesIO()
    page.save(buf, format="PDF", resolution=150.0)
    return buf.getvalue()


# Keep text export available for debugging / fallback
def render_setup_text(project: Project) -> str:
    from .stitch_engine import operator_summary

    _, stitch_count = build_pattern(project)
    return operator_summary(project, stitch_count)
