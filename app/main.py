from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from PIL import Image
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.httpsredirect import HTTPSRedirectMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request

from . import config
from .export import export_dst, export_setup_pdf, export_stats, export_stitch_path
from .image_pipeline import project_from_image, render_flat_preview
from .models import (
    DEFAULT_GRID,
    DEFAULT_PALETTE,
    DEFAULT_SIZE_MM,
    DEFAULT_THREADS,
    MAX_GRID,
    MAX_SIZE_MM,
    MAX_THREADS,
    MIN_GRID,
    MIN_SIZE_MM,
    MIN_THREADS,
    MM_PER_INCH,
    QR_EC_LEVELS,
    QR_MAX_VERSION,
    CropRequest,
    Project,
    QrRequest,
    empty_project,
)
from .qr import project_from_qr
from .security import (
    AccessTokenMiddleware,
    BodySizeLimitMiddleware,
    RateLimitMiddleware,
    SecurityHeadersMiddleware,
)

ROOT = Path(__file__).resolve().parent.parent

# Cap Pillow decompression bombs before any upload is decoded.
Image.MAX_IMAGE_PIXELS = config.MAX_IMAGE_PIXELS

app = FastAPI(
    title="Pixel Stitcher",
    docs_url="/docs" if config.ENABLE_DOCS else None,
    redoc_url="/redoc" if config.ENABLE_DOCS else None,
    openapi_url="/openapi.json" if config.ENABLE_DOCS else None,
)

if config.FORCE_HTTPS:
    app.add_middleware(HTTPSRedirectMiddleware)

if config.ALLOWED_HOSTS != ["*"]:
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=config.ALLOWED_HOSTS)

app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(BodySizeLimitMiddleware)
if config.RATE_LIMIT_PER_MINUTE > 0:
    app.add_middleware(RateLimitMiddleware, per_minute=config.RATE_LIMIT_PER_MINUTE)
if config.ACCESS_TOKEN:
    app.add_middleware(AccessTokenMiddleware)

app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
templates = Jinja2Templates(directory=str(ROOT / "templates"))


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    detail = exc.detail
    if config.IS_PUBLIC and exc.status_code >= 500:
        detail = "Internal server error"
    return JSONResponse({"detail": detail}, status_code=exc.status_code)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    if config.IS_PUBLIC:
        return JSONResponse({"detail": "Invalid request"}, status_code=422)
    return JSONResponse({"detail": exc.errors()}, status_code=422)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    if config.IS_PUBLIC:
        return JSONResponse({"detail": "Internal server error"}, status_code=500)
    return JSONResponse({"detail": str(exc)}, status_code=500)


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "min_size": MIN_SIZE_MM,
            "max_size": MAX_SIZE_MM,
            "default_size": DEFAULT_SIZE_MM,
            "min_grid": MIN_GRID,
            "max_grid": MAX_GRID,
            "default_grid": DEFAULT_GRID,
            "min_threads": MIN_THREADS,
            "max_threads": MAX_THREADS,
            "default_threads": DEFAULT_THREADS,
            "default_palette": DEFAULT_PALETTE,
            "mm_per_inch": MM_PER_INCH,
            "qr_max_version": QR_MAX_VERSION,
            "qr_ec_levels": list(QR_EC_LEVELS),
            "access_token_required": bool(config.ACCESS_TOKEN),
            "public_mode": config.PUBLIC_MODE,
        },
    )


@app.get("/api/new")
async def new_project(grid: int = DEFAULT_GRID):
    grid = max(MIN_GRID, min(MAX_GRID, grid))
    return empty_project(grid=grid).model_dump()


@app.post("/api/from-image")
async def from_image(
    file: UploadFile = File(...),
    x: float = Form(...),
    y: float = Form(...),
    size: float = Form(...),
    name: str = Form("untitled"),
    grid: int = Form(DEFAULT_GRID),
    max_threads: int = Form(DEFAULT_THREADS),
):
    data = await file.read(config.MAX_UPLOAD_BYTES + 1)
    if not data:
        raise HTTPException(400, "Empty upload")
    if len(data) > config.MAX_UPLOAD_BYTES:
        raise HTTPException(
            413, f"Image too large (max {config.MAX_UPLOAD_BYTES // (1024 * 1024)} MB)"
        )
    if not _looks_like_image(data, file.content_type):
        raise HTTPException(400, "Upload must be an image (PNG, JPEG, GIF, or WebP)")

    grid = max(MIN_GRID, min(MAX_GRID, int(grid)))
    max_threads = max(MIN_THREADS, min(MAX_THREADS, int(max_threads)))
    try:
        result = project_from_image(
            data,
            CropRequest(x=x, y=y, size=size),
            name=_safe_name(name),
            grid=grid,
            max_threads=max_threads,
        )
    except Image.DecompressionBombError as exc:
        raise HTTPException(400, "Image dimensions too large") from exc
    except Exception as exc:
        msg = "Could not process image"
        if not config.IS_PUBLIC:
            msg = f"{msg}: {exc}"
        raise HTTPException(400, msg) from exc
    return result


@app.post("/api/from-qr")
async def from_qr(body: QrRequest):
    try:
        return project_from_qr(
            body.text,
            version=body.version,
            error=body.error,
            name=_safe_name(body.name or "qr"),
            size_mm=body.size_mm,
            max_threads=body.max_threads,
            quiet_zone=body.quiet_zone,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        msg = "Could not build QR code"
        if not config.IS_PUBLIC:
            msg = f"{msg}: {exc}"
        raise HTTPException(400, msg) from exc


@app.post("/api/preview.png")
async def preview_png(project: Project):
    png = render_flat_preview(project)
    return Response(content=png, media_type="image/png")


@app.post("/api/stats")
async def stats(project: Project):
    return export_stats(project)


@app.post("/api/stitches")
async def stitches(project: Project):
    return export_stitch_path(project)


@app.post("/api/export/dst")
async def api_export_dst(project: Project):
    if not any(idx >= 0 for row in project.pixels for idx in row):
        raise HTTPException(400, "Nothing to stitch — paint some pixels first")
    data = export_dst(project)
    filename = f"{_safe_name(project.name)}.dst"
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/api/export/setup")
async def api_export_setup(project: Project):
    if not any(idx >= 0 for row in project.pixels for idx in row):
        raise HTTPException(400, "Nothing to stitch — paint some pixels first")
    data = export_setup_pdf(project)
    filename = f"{_safe_name(project.name)}-setup.pdf"
    return Response(
        content=data,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/api/export/json")
async def api_export_json(project: Project):
    filename = f"{_safe_name(project.name)}.pixel.json"
    body = json.dumps(project.model_dump(), indent=2)
    return Response(
        content=body,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _safe_name(name: str) -> str:
    cleaned = "".join(c if c.isalnum() or c in "-_" else "-" for c in name.strip())
    return (cleaned or "untitled")[:48]


def _looks_like_image(data: bytes, content_type: str | None) -> bool:
    ct = (content_type or "").split(";")[0].strip().lower()
    if ct and ct not in {
        "image/png",
        "image/jpeg",
        "image/jpg",
        "image/gif",
        "image/webp",
        "application/octet-stream",
    }:
        return False
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return True
    if data.startswith(b"\xff\xd8\xff"):
        return True
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return True
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return True
    return False
