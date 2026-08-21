from __future__ import annotations

from pydantic import BaseModel, Field, field_validator, model_validator

MAX_GRID = 32
MIN_GRID = 8
DEFAULT_GRID = 16
MIN_SIZE_MM = 96.0
MAX_SIZE_MM = 250.0
DEFAULT_SIZE_MM = 160.0
MAX_THREADS = 10
EMPTY = -1

FILL_BLOCK = "block"
FILL_TATAMI = "tatami"
FILL_SATIN = "satin"
FILL_LONG = "long"
FILL_DXP = "dxp"
FILL_LABELS = {
    FILL_BLOCK: "Block",
    FILL_TATAMI: "Tatami",
    FILL_SATIN: "Satin",
    FILL_LONG: "Long stitch",
    FILL_DXP: "DXP",
}

# Back-compat alias
GRID = MAX_GRID

DEFAULT_PALETTE = [
    "#C41E3A",
    "#1A1A2E",
    "#F5E6C8",
    "#2F6B3A",
    "#1E5F8A",
    "#E8A838",
    "#6B4C9A",
    "#8B4513",
    "#F0F0F0",
    "#4A4A4A",
]


class ThreadSlot(BaseModel):
    hex: str = "#888888"
    name: str = ""

    @field_validator("hex")
    @classmethod
    def normalize_hex(cls, value: str) -> str:
        value = value.strip()
        if not value.startswith("#"):
            value = f"#{value}"
        if len(value) != 7:
            raise ValueError("hex must be #RRGGBB")
        int(value[1:], 16)
        return value.upper()


class Project(BaseModel):
    name: str = "untitled"
    width: int = DEFAULT_GRID
    height: int = DEFAULT_GRID
    size_mm: float = DEFAULT_SIZE_MM
    palette: list[ThreadSlot] = Field(default_factory=list)
    pixels: list[list[int]] = Field(default_factory=list)
    outline_grid: bool = False
    # Which thread slot (0-based) supplies color for the optional grid outline needle.
    outline_slot: int = 0
    fill: str = FILL_BLOCK

    @field_validator("size_mm")
    @classmethod
    def clamp_size(cls, value: float) -> float:
        if value < MIN_SIZE_MM or value > MAX_SIZE_MM:
            raise ValueError(f"size_mm must be between {MIN_SIZE_MM} and {MAX_SIZE_MM}")
        return value

    @field_validator("outline_slot")
    @classmethod
    def clamp_outline_slot(cls, value: int) -> int:
        if value < 0 or value >= MAX_THREADS:
            raise ValueError(f"outline_slot must be between 0 and {MAX_THREADS - 1}")
        return value

    @field_validator("fill")
    @classmethod
    def normalize_fill(cls, value: str) -> str:
        v = (value or FILL_BLOCK).strip().lower()
        if v not in FILL_LABELS:
            raise ValueError(f"fill must be one of {', '.join(FILL_LABELS)}")
        return v

    @field_validator("width", "height")
    @classmethod
    def clamp_grid(cls, value: int) -> int:
        if value < MIN_GRID or value > MAX_GRID:
            raise ValueError(f"grid must be between {MIN_GRID} and {MAX_GRID}")
        return value

    @model_validator(mode="after")
    def square_and_shaped(self) -> Project:
        if self.width != self.height:
            raise ValueError("grid must be square")
        expected = self.width
        if len(self.pixels) != expected:
            raise ValueError(f"pixels height must be {expected}")
        for row in self.pixels:
            if len(row) != expected:
                raise ValueError(f"pixels width must be {expected}")
        if self.palette and self.outline_slot >= len(self.palette):
            raise ValueError("outline_slot out of range for palette")
        return self


class CropRequest(BaseModel):
    """Square crop in image pixel space."""

    x: float = Field(ge=0)
    y: float = Field(ge=0)
    size: float = Field(gt=0)


def empty_pixels(n: int) -> list[list[int]]:
    return [[EMPTY for _ in range(n)] for _ in range(n)]


def empty_project(name: str = "untitled", grid: int = DEFAULT_GRID) -> Project:
    grid = max(MIN_GRID, min(MAX_GRID, grid))
    palette = [
        ThreadSlot(hex=color, name=f"Thread {i + 1}")
        for i, color in enumerate(DEFAULT_PALETTE)
    ]
    return Project(
        name=name,
        width=grid,
        height=grid,
        palette=palette,
        pixels=empty_pixels(grid),
    )


def cell_mm(project: Project) -> float:
    return project.size_mm / project.width


def outline_hex(project: Project) -> str:
    """Hex color for the optional pixel-grid outline needle."""
    if not project.palette:
        return "#1A1A1A"
    idx = max(0, min(len(project.palette) - 1, project.outline_slot))
    return project.palette[idx].hex


def outline_thread_name(project: Project) -> str:
    if not project.palette:
        return "Pixel grid"
    idx = max(0, min(len(project.palette) - 1, project.outline_slot))
    slot = project.palette[idx]
    base = (slot.name or f"Thread {idx + 1}").strip()
    return f"{base} (grid)"


def resize_pixels(pixels: list[list[int]], new_n: int) -> list[list[int]]:
    """Center crop or pad to a new square size."""
    old_n = len(pixels)
    if old_n == new_n:
        return [row[:] for row in pixels]
    out = empty_pixels(new_n)
    if new_n > old_n:
        offset = (new_n - old_n) // 2
        for y in range(old_n):
            for x in range(old_n):
                out[y + offset][x + offset] = pixels[y][x]
    else:
        offset = (old_n - new_n) // 2
        for y in range(new_n):
            for x in range(new_n):
                out[y][x] = pixels[y + offset][x + offset]
    return out
