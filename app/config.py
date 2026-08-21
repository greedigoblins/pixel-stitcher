from __future__ import annotations

import os


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError:
        return default


# local | public — public enables stricter defaults (no docs, trusted hosts required)
ENV = os.getenv("PIXEL_STITCHER_ENV", "local").strip().lower()
IS_PUBLIC = ENV in {"public", "production", "prod"}

# Comma-separated hostnames. Empty in local = allow any. Public defaults to localhost only
# until you set ALLOWED_HOSTS (e.g. stitch.example.com,www.stitch.example.com).
_allowed = os.getenv("ALLOWED_HOSTS", "").strip()
if _allowed:
    ALLOWED_HOSTS = [h.strip() for h in _allowed.split(",") if h.strip()]
elif IS_PUBLIC:
    ALLOWED_HOSTS = ["localhost", "127.0.0.1"]
else:
    ALLOWED_HOSTS = ["*"]

# Optional shared secret. If set, every /api/* request needs Authorization: Bearer <token>
# or X-Pixel-Stitcher-Token: <token>. The HTML UI still loads; browsers must send the token
# (set PIXEL_STITCHER_TOKEN in the page via env for local embeds, or use a reverse proxy).
ACCESS_TOKEN = os.getenv("ACCESS_TOKEN", "").strip() or None

MAX_UPLOAD_BYTES = _env_int("MAX_UPLOAD_BYTES", 5 * 1024 * 1024)
MAX_JSON_BYTES = _env_int("MAX_JSON_BYTES", 512 * 1024)
MAX_IMAGE_PIXELS = _env_int("MAX_IMAGE_PIXELS", 25_000_000)
MAX_IMAGE_EDGE = _env_int("MAX_IMAGE_EDGE", 4096)

# Simple in-memory rate limit (per client IP). 0 disables.
RATE_LIMIT_PER_MINUTE = _env_int("RATE_LIMIT_PER_MINUTE", 60 if IS_PUBLIC else 0)

ENABLE_DOCS = _env_bool("ENABLE_DOCS", not IS_PUBLIC)
FORCE_HTTPS = _env_bool("FORCE_HTTPS", False)

# Shown in UI when ACCESS_TOKEN is set so operators know the server is locked down.
PUBLIC_MODE = IS_PUBLIC
