# Pixel Stitcher

Turn pixel art into machine embroidery.

Pixel Stitcher is a local web app that converts a pixel grid (up to **69×69**, **≤30 colors**, default cap 10) into a **Tajima DST** file your embroidery machine can sew — built and tested with a **Ricoma PV1501** (15-needle) workflow in mind.

Paint on a grid, import an image through a square crop, preview the flat design, simulate the stitch path, then download DST plus an operator setup PDF for threading needles.

![image editor](readme_assets/images_edit.jpeg)
![qr editor](readme_assets/qr_edit.jpeg)

---

## Features

- **Pixel editor** — paint with up to 30 thread colors (default cap 10); erase for transparent (unstitched) cells
- **Image import** — square crop with a live cell grid; set import resolution (8–69) and max colours on the crop screen
- **QR mode** — generate a QR code (versions 1–11, quiet zone included) as the pixel grid
- **Design size** — 96–1000 mm total (default 250 mm); inches in the UI convert to mm internally
- **Stitch engine** — filled pixel squares, contiguous same-color runs, denser tatami-style fill
- **Optional pixel grid outline** — final needle stitches a retro grid only over filled cells; pick which thread slot supplies the color
- **Stitch simulation** — animate the DST path (stitches, jumps, color changes) before you sew
- **Exports**
  - `.dst` — machine file
  - `-setup.pdf` — preview + needle/color swatches + hex codes for thread matching
  - `.pixel.json` — editable project (grid, palette, size, outline settings)
- **Public hardening** — upload limits, rate limits, security headers, optional access token for internet exposure

---

## Requirements

- Python **3.10+** (3.12–3.14 fine)
- A modern browser
- Optional: USB / network transfer to your embroidery machine

---

## Quick start

```bash
git clone <your-repo-url> pixel-stitcher
cd pixel-stitcher

python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

./run.sh
# or:
# uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000**

---

## Typical workflow

1. **New** blank grid, or **Upload image** and align a square crop (set **Cells** on the import screen).
2. Adjust **thread colors** and names — needle order = slot order (1…N).
3. Set physical **Size mm** and grid **Cells** as needed.
4. Optionally enable **Pixel grid outline** and choose which **Outline needle** (thread slot) holds the color you want on that last machine stop.
5. Use **Stitch simulation → Play** to verify travel, jumps, and color order.
6. **Download DST** and **Download setup PDF**.
7. On the machine: load threads in the PDF needle order, then load the DST.

DST does **not** store RGB colors — only color-change stops. The setup PDF is the color authority. The outline is always a **separate** needle stop at the end (even if you reuse a fill color — load that same thread on the outline needle).

---

## Machine notes (Ricoma / DST)

| Topic | Detail |
| --- | --- |
| Format | Tajima **DST** (widely supported; Ricoma PV1501 lists DST among others) |
| Colors | Up to 30 fill threads, default cap 10 (+ optional outline needle) |
| Transparent cells | Not stitched — fabric shows through |
| Hoop | Design capped at 1000 mm (default 250 mm); machine area varies |
| Operator sheet | PDF lists needle #, swatch, hex, pixel count |

Always do a scrap-fabric test after changing density, size, or outline settings.

---

## Project layout

```
app/
  main.py             # FastAPI routes + UI
  config.py           # Env-based limits / public mode
  security.py         # Headers, rate limit, optional token
  models.py           # Project / grid / palette
  image_pipeline.py   # Upload, crop, quantize, flat preview
  qr.py               # QR text → pixel project
  stitch_engine.py    # Pixels → embroidery pattern
  export.py           # DST, stats, stitch path for simulation
  setup_sheet.py      # Operator PDF
static/               # Editor JS + CSS
templates/            # index.html
run.sh                # Local server (127.0.0.1)
run-public.sh         # Internet-facing helper
Dockerfile            # Public image
docker-compose.yml
requirements.txt
```

---

## Hosting on the internet

Local-only by default (`./run.sh` → `127.0.0.1`). For friends/family over the net, put TLS in front (Caddy/nginx) and run:

```bash
export PIXEL_STITCHER_ENV=public
export ALLOWED_HOSTS=stitch.example.com
export ACCESS_TOKEN="$(openssl rand -hex 16)"   # strongly recommended
./run-public.sh
```

Useful env vars:

| Variable | Default (public) | Purpose |
| --- | --- | --- |
| `PIXEL_STITCHER_ENV` | `public` via `run-public.sh` | Stricter errors, no OpenAPI docs |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1` | Host header allow-list (set your domain) |
| `ACCESS_TOKEN` | unset | If set, `/api/*` needs `X-Pixel-Stitcher-Token` (UI prompts once) |
| `RATE_LIMIT_PER_MINUTE` | `60` | Per-IP API cap (`0` disables) |
| `MAX_UPLOAD_BYTES` | `5_242_880` | Image upload cap (~5 MB) |
| `FORCE_HTTPS` | `false` | Redirect HTTP→HTTPS (usually leave to the proxy) |

This is still a small app — not a multi-tenant SaaS. Prefer a reverse proxy, keep `ACCESS_TOKEN` on, and do not expose docs (`ENABLE_DOCS=false` in public mode).

### Docker

The image starts in public mode (`PIXEL_STITCHER_ENV=public`). Put TLS on Caddy/nginx in front.

```bash
docker build -t pixel-stitcher .
docker run --rm -p 8000:8000 \
  -e ALLOWED_HOSTS=stitch.example.com \
  -e ACCESS_TOKEN="$(openssl rand -hex 16)" \
  pixel-stitcher
```

Or:

```bash
export ALLOWED_HOSTS=stitch.example.com
export ACCESS_TOKEN="$(openssl rand -hex 16)"
docker compose up --build -d
```

Unset `ALLOWED_HOSTS` only accepts `localhost` / `127.0.0.1`. Unset `ACCESS_TOKEN` leaves `/api/*` open to anyone who can reach the container.

---

## API

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/` | Web UI |
| `GET` | `/api/new?grid=` | Blank project |
| `POST` | `/api/from-image` | Crop + quantize upload |
| `POST` | `/api/from-qr` | QR text → pixel project |
| `POST` | `/api/preview.png` | Flat color preview |
| `POST` | `/api/stitches` | Path for simulation |
| `POST` | `/api/stats` | Needle / stitch stats |
| `POST` | `/api/export/dst` | Download DST |
| `POST` | `/api/export/setup` | Download setup PDF |
| `POST` | `/api/export/json` | Download project JSON |

---

## Limits (v1)

- Square grids only, **8–69** cells per side  
- **≤30** fill colors (default cap 10; extra source colors are quantized with a warning)  
- Local use by default (`127.0.0.1`); public mode available via `run-public.sh`  

---

## License

Licensed under the MIT License. See Licence file for more details.
