# AGENTS.md — Pixel Stitcher

Context for coding agents working in this repo. Prefer this over re-exploring from scratch.

## What this is

Local (optionally public) FastAPI app that turns **pixel art → Tajima DST** for a **Ricoma PV1501** (15-needle). UI paints/imports a square grid, assigns up to **10 thread colors**, exports DST + operator setup PDF + `.pixel.json`.

Target machine: multi-needle; DST stores stitch deltas + color-change stops, **not** RGB. Setup PDF is the color authority.

## Stack

| Layer | Tech |
| --- | --- |
| Backend | Python 3.10+, FastAPI, Pillow, pyembroidery, Pydantic v2, Jinja2 |
| Frontend | Vanilla JS + Canvas (`static/app.js`), CSS, `templates/index.html` |
| Run | `./run.sh` (local `127.0.0.1`), `./run-public.sh` (internet hardening) |

No React, no DB, no auth beyond optional shared `ACCESS_TOKEN`.

## Layout

```
app/
  main.py            # Routes, upload validation, exception handlers
  config.py          # Env: PIXEL_STITCHER_ENV, ALLOWED_HOSTS, ACCESS_TOKEN, limits
  security.py        # Headers, body size, rate limit, token middleware
  models.py          # Project, ThreadSlot, grid/size constants, outline helpers
  image_pipeline.py  # Crop, quantize ≤10 colors, flat PNG preview
  stitch_engine.py   # Pixels → EmbPattern (fills + optional outline)
  export.py          # DST, stats, stitch-path JSON for sim
  setup_sheet.py     # Operator PDF (Pillow)
static/app.js        # Editor, crop UI, stitch sim, apiFetch + token
templates/index.html
```

## Hard product limits

- Grid: square only, **8–32** (`MIN_GRID` / `MAX_GRID`), default 16
- Size: **96–250 mm** total; cell size = `size_mm / width`
- Threads: **≤10** palette slots; pixels use palette index or `-1` (transparent / no stitch)
- Outline: optional last needle; color from `outline_slot` (0-based palette index), **not** a free hex
- Fill: tatami-ish filled squares; transparent cells unstitched

## Key model fields (`Project`)

- `pixels[y][x]` → palette index or `-1`
- `palette[]` → `{hex, name}` (needle order for used colors = sorted unique indices as machine stops 1…N)
- `outline_grid`, `outline_slot` — outline is always an **extra COLOR_CHANGE stop** at the end (reuse a fill color still needs that physical needle loaded again)
- Helpers: `outline_hex(project)`, `outline_thread_name(project)`, `cell_mm(project)`
- Legacy `.pixel.json` may have `outline_hex`; frontend migrates to `outline_slot`. Backend ignores unknown extras.

## Stitch engine gotchas (do not regress)

- Coordinates: screen y=0 → machine y=0 (**no Y flip**); earlier flip rendered designs upside-down on the Ricoma
- Pathing: connected components → row strips → serpentine; long travels get `TRIM` + `JUMP`
- Density knobs: `ROW_SPACING_MM`, `STITCH_LEN_MM` in `stitch_engine.py`
- pyembroidery: put design name in `pattern.extras`, **not** `pattern.metadata` (not assignable)
- After building: `pattern.move_center_to_origin()`
- Outline stitches grid edges only around **filled** cells

## Frontend notes

- Single source of truth: in-memory `project`; POST JSON to `/api/*`
- Use `apiFetch` (adds `X-Pixel-Stitcher-Token` when `accessTokenRequired`)
- Crop dialog has its own grid size controls; send `grid` with `/api/from-image`
- Stitch sim consumes `/api/stitches` (same path as DST)
- Keep crop overlay sharp: set canvas buffer size with DPR; don’t CSS-stretch a tiny canvas into blur

## API surface

| Method | Path | Notes |
| --- | --- | --- |
| GET | `/` | UI |
| GET | `/api/new?grid=` | Blank project |
| POST | `/api/from-image` | multipart + crop form fields |
| POST | `/api/preview.png` | Flat preview |
| POST | `/api/stats` | Needles + stitch count |
| POST | `/api/stitches` | Sim path |
| POST | `/api/export/{dst,setup,json}` | Downloads |

## Public / security

When `PIXEL_STITCHER_ENV=public|production|prod`:

- Docs/OpenAPI off (unless `ENABLE_DOCS=true`)
- `TrustedHostMiddleware` via `ALLOWED_HOSTS`
- Rate limit default 60/min/IP
- Generic 5xx/422 messages

Always available via env: upload/JSON size caps, image edge/pixel caps, optional `ACCESS_TOKEN`, security headers in `security.py`. Prefer TLS at a reverse proxy.

## Conventions for changes

- Keep the app small: stdlib + existing deps before adding packages
- Touch stitch math carefully; verify orientation + outline needle assignment on any pathing change
- Update UI + `Project` + export/setup/sim together when changing project schema
- Don’t commit secrets, `.dst`, `*-setup.pdf`, or `.pixel.json` samples unless asked
- User must ask before git commit/push

## Quick verify

```bash
./run.sh   # http://127.0.0.1:8000
.venv/bin/python -c "from app.models import empty_project; from app.export import export_dst; p=empty_project(8); p.pixels[0][0]=0; print(len(export_dst(p)))"
```

For public checks: set `ACCESS_TOKEN` / `ALLOWED_HOSTS` and use `./run-public.sh`.
