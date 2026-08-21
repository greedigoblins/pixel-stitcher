from __future__ import annotations

import segno

from .models import (
    DEFAULT_SIZE_MM,
    QR_EC_LEVELS,
    QR_MAX_VERSION,
    QR_QUIET_ZONE,
    Project,
    ThreadSlot,
    compact_unused_palette,
)


def qr_modules(version: int) -> int:
    return 21 + 4 * (version - 1)


def qr_grid_size(version: int, quiet: int = QR_QUIET_ZONE) -> int:
    return qr_modules(version) + 2 * quiet


def _encode(text: str, version: int | None, error: str | None) -> segno.QRCode:
    # Smallest version that fits, then the highest EC that still fits that version.
    if version is None and error is None:
        for ver in range(1, QR_MAX_VERSION + 1):
            for ec in reversed(QR_EC_LEVELS):
                try:
                    return segno.make(
                        text, version=ver, error=ec.lower(), micro=False, boost_error=False
                    )
                except segno.DataOverflowError:
                    continue
        raise ValueError(
            f"Text is too long for QR version {QR_MAX_VERSION} (even at level L)"
        )

    if version is None:
        for ver in range(1, QR_MAX_VERSION + 1):
            try:
                return segno.make(
                    text, version=ver, error=error.lower(), micro=False, boost_error=False
                )
            except segno.DataOverflowError:
                continue
        raise ValueError(
            f"Text is too long for QR version {QR_MAX_VERSION} at error {error}"
        )

    if error is None:
        for ec in reversed(QR_EC_LEVELS):
            try:
                return segno.make(
                    text, version=version, error=ec.lower(), micro=False, boost_error=False
                )
            except segno.DataOverflowError:
                continue
        raise ValueError(f"Text is too long for QR version {version}")

    try:
        return segno.make(
            text, version=version, error=error.lower(), micro=False, boost_error=False
        )
    except segno.DataOverflowError as exc:
        raise ValueError(f"Text is too long for QR version {version} at error {error}") from exc


def project_from_qr(
    text: str,
    version: int | None = None,
    error: str | None = None,
    name: str = "qr",
    size_mm: float = DEFAULT_SIZE_MM,
    max_threads: int = 10,
    quiet_zone: int = QR_QUIET_ZONE,
) -> dict:
    if not text:
        raise ValueError("Enter text or a URL for the QR code")
    quiet = max(0, min(QR_QUIET_ZONE, int(quiet_zone)))
    qr = _encode(text, version, error)
    matrix = qr.matrix
    n = qr_grid_size(qr.version, quiet)
    pixels: list[list[int]] = []
    for y in range(n):
        row: list[int] = []
        for x in range(n):
            mx, my = x - quiet, y - quiet
            if mx < 0 or my < 0 or mx >= len(matrix[0]) or my >= len(matrix):
                row.append(1)  # quiet zone = light thread
            else:
                row.append(0 if matrix[my][mx] else 1)
        pixels.append(row)

    palette = [
        ThreadSlot(hex="#1A1A1A", name="QR dark"),
        ThreadSlot(hex="#F5E6C8", name="QR light"),
    ]
    palette, pixels = compact_unused_palette(palette, pixels)
    cap = max(len(palette), min(max_threads, 30))
    project = Project(
        name=name or "qr",
        width=n,
        height=n,
        size_mm=size_mm,
        palette=palette,
        pixels=pixels,
        max_threads=cap,
    )
    warning = None
    if quiet < QR_QUIET_ZONE:
        warning = (
            f"Quiet zone is {quiet} (spec is 4). Scanners may fail; that's your call."
        )
    return {
        "project": project.model_dump(),
        "version": qr.version,
        "error": (qr.error or "L").upper(),
        "modules": qr_modules(qr.version),
        "grid": n,
        "quiet_zone": quiet,
        "warning": warning,
    }
