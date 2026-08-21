from __future__ import annotations

from io import BytesIO

from PIL import Image, ImageDraw

from .models import (
    DEFAULT_GRID,
    DEFAULT_THREADS,
    EMPTY,
    MAX_THREADS,
    CropRequest,
    Project,
    ThreadSlot,
    compact_unused_palette,
    empty_project,
    outline_hex,
)


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    return f"#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}"


def _color_distance(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    return sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5


def open_image(data: bytes) -> Image.Image:
    from . import config

    img = Image.open(BytesIO(data))
    img.load()
    w, h = img.size
    if w > config.MAX_IMAGE_EDGE or h > config.MAX_IMAGE_EDGE:
        raise ValueError(
            f"Image too large ({w}×{h}); max edge is {config.MAX_IMAGE_EDGE}px"
        )
    return img.convert("RGBA")


def count_opaque_colors(img: Image.Image, alpha_threshold: int = 16) -> int:
    """Count distinct opaque colors (quantized lightly to reduce noise)."""
    small = img.copy()
    small.thumbnail((256, 256))
    colors: set[tuple[int, int, int]] = set()
    for r, g, b, a in small.getdata():
        if a < alpha_threshold:
            continue
        colors.add((r // 8 * 8, g // 8 * 8, b // 8 * 8))
    return len(colors)


def square_crop(img: Image.Image, crop: CropRequest) -> Image.Image:
    w, h = img.size
    size = min(crop.size, w, h)
    x = max(0.0, min(crop.x, w - size))
    y = max(0.0, min(crop.y, h - size))
    box = (int(x), int(y), int(x + size), int(y + size))
    return img.crop(box)


def sample_grid(
    img: Image.Image, grid: int
) -> list[list[tuple[int, int, int, int]]]:
    """Average RGBA per cell from a square image."""
    square = img.resize((grid, grid), Image.Resampling.BOX).convert("RGBA")
    pixels: list[list[tuple[int, int, int, int]]] = []
    for y in range(grid):
        row: list[tuple[int, int, int, int]] = []
        for x in range(grid):
            row.append(square.getpixel((x, y)))
        pixels.append(row)
    return pixels


def build_palette_from_samples(
    samples: list[list[tuple[int, int, int, int]]],
    max_threads: int = DEFAULT_THREADS,
    alpha_threshold: int = 32,
) -> tuple[list[ThreadSlot], list[list[int]], int]:
    """
    Quantize opaque cell colors to <= max_threads, map to thread slots.
    Unused slots are dropped.
    """
    max_threads = max(1, min(MAX_THREADS, max_threads))
    opaque: list[tuple[int, int, int]] = []
    for row in samples:
        for r, g, b, a in row:
            if a >= alpha_threshold:
                opaque.append((r, g, b))

    unique_before = len({c for c in opaque})
    grid = len(samples)

    if not opaque:
        project = empty_project(grid=grid, max_threads=max_threads)
        return project.palette, project.pixels, 0

    swatch = Image.new("RGB", (len(opaque), 1))
    swatch.putdata(opaque)
    n_colors = min(max_threads, unique_before)
    quantized = swatch.quantize(colors=n_colors, method=Image.Quantize.MEDIANCUT)
    palette_raw = quantized.getpalette() or []
    used_indices = sorted({idx for idx in quantized.getdata()})

    thread_colors: list[tuple[int, int, int]] = []
    for idx in used_indices:
        r = palette_raw[idx * 3]
        g = palette_raw[idx * 3 + 1]
        b = palette_raw[idx * 3 + 2]
        thread_colors.append((r, g, b))

    freq = {c: 0 for c in thread_colors}
    qdata = list(quantized.getdata())
    idx_to_rgb = {
        idx: (palette_raw[idx * 3], palette_raw[idx * 3 + 1], palette_raw[idx * 3 + 2])
        for idx in used_indices
    }
    for qidx in qdata:
        rgb = idx_to_rgb[qidx]
        freq[rgb] = freq.get(rgb, 0) + 1

    ordered = sorted(thread_colors, key=lambda c: freq.get(c, 0), reverse=True)

    palette: list[ThreadSlot] = [
        ThreadSlot(hex=_rgb_to_hex(c), name=f"Thread {i + 1}")
        for i, c in enumerate(ordered)
    ]

    pixels: list[list[int]] = []
    active = ordered
    for row in samples:
        out_row: list[int] = []
        for r, g, b, a in row:
            if a < alpha_threshold:
                out_row.append(EMPTY)
                continue
            best_i = 0
            best_d = float("inf")
            for i, tc in enumerate(active):
                d = _color_distance((r, g, b), tc)
                if d < best_d:
                    best_d = d
                    best_i = i
            out_row.append(best_i)
        pixels.append(out_row)

    palette, pixels = compact_unused_palette(palette, pixels)
    return palette, pixels, unique_before


def project_from_image(
    data: bytes,
    crop: CropRequest,
    name: str = "untitled",
    grid: int = DEFAULT_GRID,
    max_threads: int = DEFAULT_THREADS,
) -> dict:
    max_threads = max(1, min(MAX_THREADS, int(max_threads)))
    img = open_image(data)
    source_colors = count_opaque_colors(img)
    cropped = square_crop(img, crop)
    samples = sample_grid(cropped, grid)
    palette, pixels, unique_in_crop = build_palette_from_samples(
        samples, max_threads=max_threads
    )

    warning = None
    detected = unique_in_crop
    if unique_in_crop > max_threads or source_colors > max_threads:
        detected = max(unique_in_crop, source_colors)
        warning = (
            f"This image area has about {detected} colors. "
            f"It was reduced to {len(palette)} for stitching."
        )

    project = Project(
        name=name,
        width=grid,
        height=grid,
        palette=palette,
        pixels=pixels,
        max_threads=max_threads,
    )
    return {
        "project": project.model_dump(),
        "warning": warning,
        "colors_detected": detected,
    }


def render_flat_preview(project: Project, scale: int = 12) -> bytes:
    """Flat-color pixel preview (not stitch paths)."""
    n = project.width
    img = Image.new("RGBA", (n * scale, n * scale), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    palette_rgb = [_hex_to_rgb(t.hex) for t in project.palette]
    for y, row in enumerate(project.pixels):
        for x, idx in enumerate(row):
            if idx < 0 or idx >= len(palette_rgb):
                continue
            r, g, b = palette_rgb[idx]
            draw.rectangle(
                [x * scale, y * scale, (x + 1) * scale - 1, (y + 1) * scale - 1],
                fill=(r, g, b, 255),
            )
    if project.outline_grid:
        outline = _hex_to_rgb(outline_hex(project))
        # Draw grid lines only on edges that touch a filled cell
        for y in range(n):
            for x in range(n):
                if project.pixels[y][x] < 0:
                    continue
                x0, y0 = x * scale, y * scale
                x1, y1 = (x + 1) * scale - 1, (y + 1) * scale - 1
                draw.rectangle([x0, y0, x1, y1], outline=outline)
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
