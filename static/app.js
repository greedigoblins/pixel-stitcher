(() => {
  const EMPTY = -1;
  const cfg = window.PIXEL_STITCHER;

  /** @type {{name:string,width:number,height:number,size_mm:number,fill:string,palette:Array<{hex:string,name:string}>,pixels:number[][]}} */
  let project = null;
  let selectedThread = 0;
  let eraseMode = false;
  let painting = false;
  let previewTimer = null;
  /** @type {number[][][]} */
  let history = [];
  /** @type {number[][]|null} */
  let strokeSnapshot = null;
  let strokeDirty = false;
  const HISTORY_MAX = 50;

  const gridCanvas = document.getElementById("grid");
  const gridCtx = gridCanvas.getContext("2d");
  const previewImg = document.getElementById("preview");
  const threadList = document.getElementById("thread-list");
  const sizeInput = document.getElementById("size-mm");
  const gridSizeInput = document.getElementById("grid-size");
  const gridSizeLabel = document.getElementById("grid-size-label");
  const cellMm = document.getElementById("cell-mm");
  const nameInput = document.getElementById("design-name");
  const warningEl = document.getElementById("warning");
  const setupTable = document.getElementById("setup-table");
  const statsEl = document.getElementById("stats");
  const eraseBtn = document.getElementById("btn-erase");
  const undoBtn = document.getElementById("btn-undo");
  const resetGridBtn = document.getElementById("btn-reset-grid");
  const outlineGrid = document.getElementById("outline-grid");
  const outlineSlot = document.getElementById("outline-slot");
  const fillSelect = document.getElementById("fill-type");
  const simCanvas = document.getElementById("sim");
  const simCtx = simCanvas.getContext("2d");
  const simStatus = document.getElementById("sim-status");
  const simSpeed = document.getElementById("sim-speed");
  const simSpeedVal = document.getElementById("sim-speed-val");
  const simJumps = document.getElementById("sim-jumps");
  const simPlayBtn = document.getElementById("sim-play");
  const simPauseBtn = document.getElementById("sim-pause");
  const simRestartBtn = document.getElementById("sim-restart");
  const simExpandBtn = document.getElementById("sim-expand");
  const simHome = document.getElementById("sim-home");
  const simStage = document.getElementById("sim-stage");
  const simExpandDialog = document.getElementById("sim-expand-dialog");

  /** @type {{points:Array, colors:string[], bounds:object, stitch_count:number}|null} */
  let simData = null;
  let simIndex = 0;
  let simPlaying = false;
  let simRaf = 0;
  let simDrawnUntil = 0;

  const cropDialog = document.getElementById("crop-dialog");
  const cropCanvas = document.getElementById("crop-canvas");
  const cropCtx = cropCanvas.getContext("2d");
  const cropGridInput = document.getElementById("crop-grid-size");
  const cropGridLabel = document.getElementById("crop-grid-label");

  let cropImage = null;
  let cropFile = null;
  let cropState = { x: 0, y: 0, size: 100, dragging: false, lastX: 0, lastY: 0 };

  const TOKEN_KEY = "pixelStitcherAccessToken";

  function getAccessToken() {
    if (!cfg.accessTokenRequired) return "";
    return sessionStorage.getItem(TOKEN_KEY) || "";
  }

  function ensureAccessToken() {
    if (!cfg.accessTokenRequired) return true;
    let token = getAccessToken();
    if (token) return true;
    token = window.prompt("This server requires an access token. Paste it here:");
    if (!token) return false;
    sessionStorage.setItem(TOKEN_KEY, token.trim());
    return true;
  }

  async function apiFetch(url, options = {}) {
    if (cfg.accessTokenRequired && !ensureAccessToken()) {
      throw new Error("Access token required");
    }
    const headers = new Headers(options.headers || {});
    const token = getAccessToken();
    if (token) headers.set("X-Pixel-Stitcher-Token", token);
    const res = await fetch(url, { ...options, headers });
    if (res.status === 401 && cfg.accessTokenRequired) {
      sessionStorage.removeItem(TOKEN_KEY);
      if (ensureAccessToken()) {
        headers.set("X-Pixel-Stitcher-Token", getAccessToken());
        return fetch(url, { ...options, headers });
      }
    }
    return res;
  }

  const FILLS = ["block", "tatami", "satin", "long", "dxp"];

  function clampFill(value) {
    const v = (value || "block").toLowerCase();
    return FILLS.includes(v) ? v : "block";
  }

  function syncFillControl() {
    const fill = clampFill(project.fill);
    project.fill = fill;
    fillSelect.value = fill;
  }

  function gridN() {
    return project ? project.width : cfg.defaultGrid;
  }

  function emptyPixels(n) {
    return Array.from({ length: n }, () => Array(n).fill(EMPTY));
  }

  function resizePixels(pixels, newN) {
    const oldN = pixels.length;
    if (oldN === newN) return pixels.map((r) => r.slice());
    const out = emptyPixels(newN);
    if (newN > oldN) {
      const off = Math.floor((newN - oldN) / 2);
      for (let y = 0; y < oldN; y++) {
        for (let x = 0; x < oldN; x++) out[y + off][x + off] = pixels[y][x];
      }
    } else {
      const off = Math.floor((oldN - newN) / 2);
      for (let y = 0; y < newN; y++) {
        for (let x = 0; x < newN; x++) out[y][x] = pixels[y + off][x + off];
      }
    }
    return out;
  }

  async function loadNew() {
    const n = Number(gridSizeInput.value) || cfg.defaultGrid;
    const res = await apiFetch(`/api/new?grid=${n}`);
    project = await res.json();
    selectedThread = 0;
    eraseMode = false;
    nameInput.value = project.name;
    sizeInput.value = String(project.size_mm);
    gridSizeInput.value = String(project.width);
    if (project.outline_slot == null) project.outline_slot = 0;
    warningEl.hidden = true;
    clearHistory();
    syncGridLabel();
    syncFillControl();
    syncOutlineControls();
    renderThreads();
    drawGrid();
    schedulePreview();
  }

  function clonePixels(pixels) {
    return pixels.map((row) => row.slice());
  }

  function clearHistory() {
    history = [];
    updateUndoButton();
  }

  function pushHistory() {
    history.push(clonePixels(project.pixels));
    if (history.length > HISTORY_MAX) history.shift();
    updateUndoButton();
  }

  function updateUndoButton() {
    undoBtn.disabled = history.length === 0;
  }

  function undo() {
    if (!history.length) return;
    project.pixels = history.pop();
    updateUndoButton();
    drawGrid();
    schedulePreview();
  }

  function resetGrid() {
    const n = gridN();
    const hasPaint = project.pixels.some((row) => row.some((v) => v >= 0));
    if (!hasPaint) return;
    if (!confirm("Clear the entire grid?")) return;
    pushHistory();
    project.pixels = emptyPixels(n);
    drawGrid();
    schedulePreview();
  }

  function syncGridLabel() {
    const n = gridN();
    gridSizeLabel.textContent = `${n}×${n}`;
  }

  function syncNameSize() {
    project.name = nameInput.value.trim() || "untitled";
    let size = Number(sizeInput.value);
    if (Number.isNaN(size)) size = cfg.defaultSize;
    size = Math.min(cfg.maxSize, Math.max(cfg.minSize, size));
    sizeInput.value = String(size);
    project.size_mm = size;
    project.outline_grid = !!outlineGrid.checked;
    project.outline_slot = clampOutlineSlot(outlineSlot.value);
    project.fill = clampFill(fillSelect.value);
    const n = gridN();
    cellMm.textContent = `${(size / n).toFixed(2)} mm / pixel`;
    syncGridLabel();
  }

  function clampOutlineSlot(value, paletteLen) {
    let n = Number(value);
    if (Number.isNaN(n)) n = 0;
    const max = Math.max(0, (paletteLen ?? project?.palette?.length ?? 10) - 1);
    return Math.min(max, Math.max(0, Math.round(n)));
  }

  function migrateOutlineFromLegacy(proj) {
    if (proj.outline_slot != null) {
      proj.outline_slot = clampOutlineSlot(proj.outline_slot, proj.palette?.length);
      delete proj.outline_hex;
      return;
    }
    // Older .pixel.json used outline_hex — map to closest palette slot.
    const hex = (proj.outline_hex || "").toUpperCase();
    delete proj.outline_hex;
    if (!hex || !proj.palette?.length) {
      proj.outline_slot = 0;
      return;
    }
    const idx = proj.palette.findIndex((s) => (s.hex || "").toUpperCase() === hex);
    proj.outline_slot = idx >= 0 ? idx : 0;
  }

  function syncOutlineControls() {
    outlineGrid.checked = !!project.outline_grid;
    migrateOutlineFromLegacy(project);
    renderOutlineSlotOptions();
  }

  function renderOutlineSlotOptions() {
    if (!project?.palette) return;
    const selected = clampOutlineSlot(
      outlineSlot.value !== "" ? outlineSlot.value : project.outline_slot
    );
    project.outline_slot = selected;
    outlineSlot.innerHTML = "";
    project.palette.forEach((slot, i) => {
      const opt = document.createElement("option");
      opt.value = String(i);
      const label = slot.name || `Thread ${i + 1}`;
      opt.textContent = `Needle ${i + 1} — ${label} (${slot.hex})`;
      outlineSlot.appendChild(opt);
    });
    outlineSlot.value = String(selected);
  }

  function applyGridSize(newN, { recordHistory = true } = {}) {
    newN = Math.min(cfg.maxGrid, Math.max(cfg.minGrid, newN));
    if (!project || newN === project.width) {
      gridSizeInput.value = String(newN);
      syncGridLabel();
      return;
    }
    if (recordHistory) pushHistory();
    project.pixels = resizePixels(project.pixels, newN);
    project.width = newN;
    project.height = newN;
    gridSizeInput.value = String(newN);
    syncNameSize();
    drawGrid();
    schedulePreview();
  }

  function renderThreads() {
    threadList.innerHTML = "";
    project.palette.forEach((slot, i) => {
      const row = document.createElement("div");
      row.className = "thread-row" + (!eraseMode && selectedThread === i ? " selected" : "");
      row.dataset.index = String(i);

      const needle = document.createElement("span");
      needle.className = "needle";
      needle.textContent = String(i + 1);

      const color = document.createElement("input");
      color.type = "color";
      color.value = slot.hex;
      color.title = `Needle ${i + 1}`;
      color.addEventListener("click", (e) => e.stopPropagation());
      color.addEventListener("input", () => {
        project.palette[i].hex = color.value.toUpperCase();
        renderOutlineSlotOptions();
        drawGrid();
        schedulePreview();
      });

      const name = document.createElement("input");
      name.type = "text";
      name.value = slot.name || `Thread ${i + 1}`;
      name.maxLength = 24;
      name.addEventListener("click", (e) => e.stopPropagation());
      name.addEventListener("change", () => {
        project.palette[i].name = name.value.trim() || `Thread ${i + 1}`;
        renderOutlineSlotOptions();
        schedulePreview();
      });

      row.append(needle, color, name);
      row.addEventListener("click", () => {
        selectedThread = i;
        eraseMode = false;
        eraseBtn.classList.remove("active");
        renderThreads();
      });
      threadList.appendChild(row);
    });
    eraseBtn.classList.toggle("active", eraseMode);
    renderOutlineSlotOptions();
  }

  function cellFromEvent(ev) {
    const n = gridN();
    const rect = gridCanvas.getBoundingClientRect();
    const x = Math.floor(((ev.clientX - rect.left) / rect.width) * n);
    const y = Math.floor(((ev.clientY - rect.top) / rect.height) * n);
    if (x < 0 || y < 0 || x >= n || y >= n) return null;
    return { x, y };
  }

  function paintAt(ev) {
    const cell = cellFromEvent(ev);
    if (!cell) return;
    const value = eraseMode ? EMPTY : selectedThread;
    if (project.pixels[cell.y][cell.x] !== value) {
      project.pixels[cell.y][cell.x] = value;
      strokeDirty = true;
      drawGrid();
      schedulePreview();
    }
  }

  function drawGrid() {
    const n = gridN();
    const w = gridCanvas.width;
    const h = gridCanvas.height;
    const cw = w / n;
    const ch = h / n;

    for (let y = 0; y < n; y++) {
      for (let x = 0; x < n; x++) {
        const odd = (x + y) % 2 === 0;
        gridCtx.fillStyle = odd ? "#2a241e" : "#322b24";
        gridCtx.fillRect(x * cw, y * ch, cw, ch);
      }
    }

    for (let y = 0; y < n; y++) {
      for (let x = 0; x < n; x++) {
        const idx = project.pixels[y][x];
        if (idx < 0) continue;
        gridCtx.fillStyle = project.palette[idx]?.hex || "#888";
        gridCtx.fillRect(x * cw, y * ch, cw, ch);
      }
    }

    gridCtx.strokeStyle = "rgba(243,235,225,0.22)";
    gridCtx.lineWidth = 1;
    for (let i = 0; i <= n; i++) {
      gridCtx.beginPath();
      gridCtx.moveTo(i * cw + 0.5, 0);
      gridCtx.lineTo(i * cw + 0.5, h);
      gridCtx.stroke();
      gridCtx.beginPath();
      gridCtx.moveTo(0, i * ch + 0.5);
      gridCtx.lineTo(w, i * ch + 0.5);
      gridCtx.stroke();
    }
  }

  function schedulePreview() {
    syncNameSize();
    clearTimeout(previewTimer);
    previewTimer = setTimeout(refreshPreview, 180);
  }

  async function refreshPreview() {
    syncNameSize();
    const body = JSON.stringify(project);
    const headers = { "Content-Type": "application/json" };
    const [prevRes, statsRes, stitchRes] = await Promise.all([
      apiFetch("/api/preview.png", { method: "POST", headers, body }),
      apiFetch("/api/stats", { method: "POST", headers, body }),
      apiFetch("/api/stitches", { method: "POST", headers, body }),
    ]);
    if (prevRes.ok) {
      const blob = await prevRes.blob();
      previewImg.src = URL.createObjectURL(blob);
    }
    if (statsRes.ok) {
      const stats = await statsRes.json();
      renderSetup(stats);
    }
    if (stitchRes.ok) {
      simData = await stitchRes.json();
      simRestart({ autoplay: simPlaying });
    }
  }

  function sizeSimCanvas() {
    const rect = simCanvas.getBoundingClientRect();
    const w = Math.max(1, Math.round(rect.width));
    const h = Math.max(1, Math.round(rect.height));
    if (simCanvas.width === w && simCanvas.height === h) return;
    simCanvas.width = w;
    simCanvas.height = h;
    simRedraw();
  }

  function simSps(speed) {
    const n = Math.max(1, Number(speed) || 12);
    // 1–4: that many stitches/sec (2 = two stitches a second). Then ramps up.
    if (n <= 4) return n;
    return (n * n * n) / 4;
  }

  function simMap() {
    const b = simData.bounds;
    const pad = 16;
    const w = simCanvas.width;
    const h = simCanvas.height;
    const bw = Math.max(1, b.max_x - b.min_x);
    const bh = Math.max(1, b.max_y - b.min_y);
    const scale = Math.min((w - pad * 2) / bw, (h - pad * 2) / bh);
    const ox = (w - bw * scale) / 2 - b.min_x * scale;
    const oy = (h - bh * scale) / 2 - b.min_y * scale;
    return (x, y) => ({
      x: ox + x * scale,
      y: oy + y * scale,
    });
  }

  function simClear() {
    simCtx.fillStyle = "#141210";
    simCtx.fillRect(0, 0, simCanvas.width, simCanvas.height);
  }

  function simDrawRange(from, to) {
    if (!simData || !simData.points.length) return;
    const map = simMap();
    const showJumps = simJumps.checked;
    let last = null;
    // Need last drawable point before `from` for continuity
    for (let i = 0; i < from; i++) {
      const p = simData.points[i];
      if (p.cmd === "stitch" || p.cmd === "jump") last = p;
    }
    for (let i = from; i < to; i++) {
      const p = simData.points[i];
      if (p.cmd === "color" || p.cmd === "trim") {
        last = null;
        continue;
      }
      const pt = map(p.x, p.y);
      if (last) {
        const a = map(last.x, last.y);
        if (p.cmd === "stitch") {
          simCtx.strokeStyle = simData.colors[p.c] || "#ccc";
          simCtx.lineWidth = 1.6;
          simCtx.setLineDash([]);
          simCtx.globalAlpha = 1;
          simCtx.beginPath();
          simCtx.moveTo(a.x, a.y);
          simCtx.lineTo(pt.x, pt.y);
          simCtx.stroke();
        } else if (p.cmd === "jump" && showJumps) {
          simCtx.strokeStyle = "rgba(232, 184, 74, 0.55)";
          simCtx.lineWidth = 1;
          simCtx.setLineDash([4, 4]);
          simCtx.globalAlpha = 1;
          simCtx.beginPath();
          simCtx.moveTo(a.x, a.y);
          simCtx.lineTo(pt.x, pt.y);
          simCtx.stroke();
          simCtx.setLineDash([]);
        }
      }
      if (p.cmd === "stitch" || p.cmd === "jump") last = p;
    }
    simCtx.globalAlpha = 1;
    simCtx.setLineDash([]);
  }

  function simDrawNeedle() {
    if (!simData || simIndex <= 0) return;
    let p = null;
    for (let i = simIndex - 1; i >= 0; i--) {
      const q = simData.points[i];
      if (q.cmd === "stitch" || q.cmd === "jump") {
        p = q;
        break;
      }
    }
    if (!p) return;
    const pt = simMap()(p.x, p.y);
    simCtx.fillStyle = "#f3ebe1";
    simCtx.beginPath();
    simCtx.arc(pt.x, pt.y, 3.5, 0, Math.PI * 2);
    simCtx.fill();
    simCtx.strokeStyle = "#d4783c";
    simCtx.lineWidth = 1.5;
    simCtx.stroke();
  }

  function simUpdateStatus() {
    if (!simData || !simData.points.length) {
      simStatus.textContent = "No stitches yet.";
      return;
    }
    const total = simData.points.length;
    const pct = Math.min(100, Math.round((simIndex / total) * 100));
    simStatus.textContent = `${simIndex.toLocaleString()} / ${total.toLocaleString()} steps · ${pct}% · ${simData.stitch_count.toLocaleString()} stitches`;
  }

  function simRedraw() {
    simClear();
    simDrawnUntil = 0;
    simDrawRange(0, simIndex);
    simDrawnUntil = simIndex;
    simDrawNeedle();
    simUpdateStatus();
  }

  function simRestart({ autoplay = false } = {}) {
    cancelAnimationFrame(simRaf);
    simIndex = 0;
    simDrawnUntil = 0;
    simPlaying = false;
    simClear();
    simUpdateStatus();
    if (!simData || !simData.points.length) {
      simPlayBtn.disabled = true;
      return;
    }
    simPlayBtn.disabled = false;
    if (autoplay) simPlay();
  }

  function simPlay() {
    if (!simData || !simData.points.length) return;
    if (simIndex >= simData.points.length) simIndex = 0;
    simPlaying = true;
    let acc = 0;
    let lastTs = 0;
    const tick = (now) => {
      if (!simPlaying) return;
      if (!lastTs) lastTs = now;
      const dt = Math.min(0.05, (now - lastTs) / 1000);
      lastTs = now;
      acc += simSps(simSpeed.value) * dt;
      const steps = Math.floor(acc);
      acc -= steps;
      if (steps > 0) {
        simIndex = Math.min(simData.points.length, simIndex + steps);
        simClear();
        simDrawRange(0, simIndex);
        simDrawNeedle();
        simUpdateStatus();
      }
      if (simIndex >= simData.points.length) {
        simPlaying = false;
        return;
      }
      simRaf = requestAnimationFrame(tick);
    };
    simRaf = requestAnimationFrame(tick);
  }

  function simPause() {
    simPlaying = false;
    cancelAnimationFrame(simRaf);
    simRedraw();
  }

  simPlayBtn.addEventListener("click", () => {
    if (simPlaying) return;
    simPlay();
  });
  simPauseBtn.addEventListener("click", simPause);
  simRestartBtn.addEventListener("click", () => simRestart({ autoplay: false }));
  simJumps.addEventListener("change", () => {
    const was = simPlaying;
    simPause();
    simRedraw();
    if (was) simPlay();
  });
  simSpeed.addEventListener("input", () => {
    simSpeedVal.textContent = simSpeed.value;
  });
  simExpandBtn.addEventListener("click", () => {
    if (simExpandDialog.open) {
      simExpandDialog.close();
      return;
    }
    simExpandDialog.appendChild(simStage);
    simExpandBtn.textContent = "Close";
    simExpandDialog.showModal();
    requestAnimationFrame(sizeSimCanvas);
  });
  simExpandDialog.addEventListener("close", () => {
    simHome.appendChild(simStage);
    simExpandBtn.textContent = "Expand";
    requestAnimationFrame(sizeSimCanvas);
  });
  simExpandDialog.addEventListener("click", (ev) => {
    if (ev.target === simExpandDialog) simExpandDialog.close();
  });
  new ResizeObserver(sizeSimCanvas).observe(simCanvas.parentElement);

  function renderSetup(stats) {
    if (!stats.needles.length) {
      setupTable.innerHTML = "<p class='hint'>No stitches yet.</p>";
      statsEl.textContent = "";
      return;
    }
    const rows = stats.needles
      .map(
        (n) =>
          `<tr><td>${n.needle}</td><td><span class="swatch" style="background:${n.hex}"></span>${escapeHtml(n.name)}</td><td>${n.hex}</td><td>${n.pixels}</td></tr>`
      )
      .join("");
    setupTable.innerHTML = `<table><thead><tr><th>#</th><th>Thread</th><th>Hex</th><th>Px</th></tr></thead><tbody>${rows}</tbody></table>`;
    statsEl.textContent = `${stats.stitch_count.toLocaleString()} stitches · ${stats.size_mm} mm · ${stats.cell_mm.toFixed(2)} mm/px · ${gridN()}×${gridN()}`;
  }

  function escapeHtml(s) {
    return String(s)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  async function download(url, fallbackName) {
    syncNameSize();
    const res = await apiFetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(project),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      alert(err.detail || "Export failed");
      return;
    }
    const blob = await res.blob();
    const cd = res.headers.get("Content-Disposition") || "";
    const match = /filename="([^"]+)"/.exec(cd);
    const name = match ? match[1] : fallbackName;
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = name;
    a.click();
    URL.revokeObjectURL(a.href);
  }

  // --- Crop UI ---
  function syncCropGridLabel(n) {
    cropGridLabel.textContent = `${n}×${n}`;
  }

  function cropGridN() {
    return clampGridValue(cropGridInput.value);
  }

  function setCropGridValue(n, { redraw = true } = {}) {
    n = clampGridValue(n);
    cropGridInput.value = String(n);
    syncCropGridLabel(n);
    if (redraw && cropImage) drawCrop();
  }

  function openCrop(file) {
    cropFile = file;
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      cropImage = img;
      const maxSide = Math.min(img.width, img.height);
      // Start smaller than full frame so the crop + grid are obvious
      cropState.size = maxSide * 0.72;
      cropState.x = (img.width - cropState.size) / 2;
      cropState.y = (img.height - cropState.size) / 2;
      clampCrop();
      // Seed import grid from current editor size, then allow changing on this screen
      setCropGridValue(gridSizeInput.value || cfg.defaultGrid, { redraw: false });
      drawCrop();
      cropDialog.showModal();
      URL.revokeObjectURL(url);
    };
    img.src = url;
  }

  function drawCrop() {
    if (!cropImage) return;
    const n = cropGridN();

    // Always render at a large on-screen size so grid lines stay sharp
    // (tiny source images used to be CSS-upscaled into one blurry block).
    const maxCssW = Math.min(720, Math.floor(window.innerWidth * 0.85));
    const maxCssH = Math.floor(window.innerHeight * 0.55);
    const fit = Math.min(maxCssW / cropImage.width, maxCssH / cropImage.height);
    const cssW = Math.max(1, Math.round(cropImage.width * fit));
    const cssH = Math.max(1, Math.round(cropImage.height * fit));
    const dpr = Math.min(2.5, window.devicePixelRatio || 1);

    cropCanvas.style.width = `${cssW}px`;
    cropCanvas.style.height = `${cssH}px`;
    cropCanvas.width = Math.round(cssW * dpr);
    cropCanvas.height = Math.round(cssH * dpr);
    cropCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
    cropCtx.imageSmoothingEnabled = true;

    cropCtx.clearRect(0, 0, cssW, cssH);
    cropCtx.drawImage(cropImage, 0, 0, cssW, cssH);

    const scale = fit; // image pixels → CSS pixels
    const sx = cropState.x * scale;
    const sy = cropState.y * scale;
    const ss = cropState.size * scale;

    // Dim outside crop
    cropCtx.fillStyle = "rgba(0, 0, 0, 0.65)";
    cropCtx.fillRect(0, 0, cssW, Math.max(0, sy));
    cropCtx.fillRect(0, sy + ss, cssW, Math.max(0, cssH - (sy + ss)));
    cropCtx.fillRect(0, sy, Math.max(0, sx), ss);
    cropCtx.fillRect(sx + ss, sy, Math.max(0, cssW - (sx + ss)), ss);

    const cell = ss / n;
    cropCtx.save();
    cropCtx.beginPath();
    cropCtx.rect(sx, sy, ss, ss);
    cropCtx.clip();

    // Checker tint so cells read clearly on any photo
    for (let y = 0; y < n; y++) {
      for (let x = 0; x < n; x++) {
        if ((x + y) % 2 === 0) continue;
        cropCtx.fillStyle = "rgba(212, 120, 60, 0.22)";
        cropCtx.fillRect(sx + x * cell, sy + y * cell, cell, cell);
      }
    }

    // High-contrast grid lines (dark + light)
    const lineW = Math.max(1.25, Math.min(2.5, cell * 0.06));
    for (let i = 1; i < n; i++) {
      const px = sx + i * cell;
      const py = sy + i * cell;
      cropCtx.lineWidth = lineW;
      cropCtx.strokeStyle = "rgba(0, 0, 0, 0.75)";
      cropCtx.beginPath();
      cropCtx.moveTo(px, sy);
      cropCtx.lineTo(px, sy + ss);
      cropCtx.stroke();
      cropCtx.beginPath();
      cropCtx.moveTo(sx, py);
      cropCtx.lineTo(sx + ss, py);
      cropCtx.stroke();

      cropCtx.strokeStyle = "rgba(255, 255, 255, 0.9)";
      cropCtx.lineWidth = Math.max(1, lineW * 0.55);
      cropCtx.beginPath();
      cropCtx.moveTo(px + 0.8, sy);
      cropCtx.lineTo(px + 0.8, sy + ss);
      cropCtx.stroke();
      cropCtx.beginPath();
      cropCtx.moveTo(sx, py + 0.8);
      cropCtx.lineTo(sx + ss, py + 0.8);
      cropCtx.stroke();
    }
    cropCtx.restore();

    // Crop border on top
    cropCtx.strokeStyle = "#d4783c";
    cropCtx.lineWidth = 3;
    cropCtx.strokeRect(sx + 1.5, sy + 1.5, ss - 3, ss - 3);

    // Label
    const label = `${n}×${n} grid`;
    cropCtx.font = "600 13px IBM Plex Mono, monospace";
    const tw = cropCtx.measureText(label).width + 16;
    const ly = Math.max(4, sy - 26);
    cropCtx.fillStyle = "rgba(28, 25, 22, 0.92)";
    cropCtx.fillRect(sx, ly, tw, 22);
    cropCtx.fillStyle = "#f3ebe1";
    cropCtx.fillText(label, sx + 8, ly + 15);
  }

  function clampCrop() {
    const maxSize = Math.min(cropImage.width, cropImage.height);
    cropState.size = Math.min(Math.max(16, cropState.size), maxSize);
    cropState.x = Math.min(Math.max(0, cropState.x), cropImage.width - cropState.size);
    cropState.y = Math.min(Math.max(0, cropState.y), cropImage.height - cropState.size);
  }

  function cropPointer(ev) {
    const rect = cropCanvas.getBoundingClientRect();
    const scaleX = cropImage.width / rect.width;
    const scaleY = cropImage.height / rect.height;
    return {
      x: (ev.clientX - rect.left) * scaleX,
      y: (ev.clientY - rect.top) * scaleY,
      // image-pixel delta per canvas css pixel
      scale: 1,
      imgScaleX: scaleX,
      imgScaleY: scaleY,
    };
  }

  async function applyCrop() {
    if (!cropFile) return;
    const n = cropGridN();
    cropGridInput.value = String(n);
    gridSizeInput.value = String(n);
    syncGridLabel();
    const fd = new FormData();
    fd.append("file", cropFile);
    fd.append("x", String(cropState.x));
    fd.append("y", String(cropState.y));
    fd.append("size", String(cropState.size));
    fd.append("grid", String(n));
    fd.append(
      "name",
      nameInput.value.trim() || cropFile.name.replace(/\.[^.]+$/, "") || "untitled"
    );
    const res = await apiFetch("/api/from-image", { method: "POST", body: fd });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      alert(err.detail || "Could not process image");
      return;
    }
    const data = await res.json();
    const keepOutline = outlineGrid.checked;
    const keepOutlineSlot = clampOutlineSlot(outlineSlot.value);
    const keepFill = clampFill(fillSelect.value);
    project = data.project;
    project.size_mm = Number(sizeInput.value) || cfg.defaultSize;
    project.outline_grid = keepOutline;
    project.outline_slot = keepOutlineSlot;
    project.fill = keepFill;
    delete project.outline_hex;
    nameInput.value = project.name;
    gridSizeInput.value = String(project.width);
    if (data.warning) {
      warningEl.textContent = data.warning;
      warningEl.hidden = false;
    } else {
      warningEl.hidden = true;
    }
    selectedThread = 0;
    eraseMode = false;
    cropDialog.close();
    clearHistory();
    syncGridLabel();
    syncFillControl();
    syncOutlineControls();
    renderThreads();
    drawGrid();
    schedulePreview();
  }

  function commitStroke() {
    if (painting && strokeDirty && strokeSnapshot) {
      history.push(strokeSnapshot);
      if (history.length > HISTORY_MAX) history.shift();
      updateUndoButton();
    }
    painting = false;
    strokeSnapshot = null;
    strokeDirty = false;
  }

  gridCanvas.addEventListener("pointerdown", (ev) => {
    painting = true;
    strokeDirty = false;
    strokeSnapshot = clonePixels(project.pixels);
    gridCanvas.setPointerCapture(ev.pointerId);
    paintAt(ev);
  });
  gridCanvas.addEventListener("pointermove", (ev) => {
    if (painting) paintAt(ev);
  });
  gridCanvas.addEventListener("pointerup", commitStroke);
  gridCanvas.addEventListener("pointercancel", commitStroke);

  eraseBtn.addEventListener("click", () => {
    eraseMode = !eraseMode;
    renderThreads();
  });

  undoBtn.addEventListener("click", undo);
  resetGridBtn.addEventListener("click", resetGrid);

  gridSizeInput.addEventListener("input", () => {
    const n = clampGridValue(gridSizeInput.value);
    gridSizeLabel.textContent = `${n}×${n}`;
  });
  gridSizeInput.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") {
      ev.preventDefault();
      applyGridSize(Number(gridSizeInput.value));
    }
  });
  document.getElementById("grid-dec").addEventListener("click", () => {
    const n = clampGridValue(Number(gridSizeInput.value) - 1);
    gridSizeInput.value = String(n);
    applyGridSize(n);
  });
  document.getElementById("grid-inc").addEventListener("click", () => {
    const n = clampGridValue(Number(gridSizeInput.value) + 1);
    gridSizeInput.value = String(n);
    applyGridSize(n);
  });
  document.getElementById("grid-set").addEventListener("click", () => {
    applyGridSize(Number(gridSizeInput.value));
  });

  function clampGridValue(value) {
    let n = Number(value);
    if (Number.isNaN(n)) n = cfg.defaultGrid;
    return Math.min(cfg.maxGrid, Math.max(cfg.minGrid, Math.round(n)));
  }
  document.addEventListener("keydown", (ev) => {
    if ((ev.metaKey || ev.ctrlKey) && ev.key.toLowerCase() === "z" && !ev.shiftKey) {
      const tag = (ev.target && ev.target.tagName) || "";
      if (tag === "INPUT" || tag === "TEXTAREA") return;
      ev.preventDefault();
      undo();
    }
  });

  sizeInput.addEventListener("change", schedulePreview);
  fillSelect.addEventListener("change", schedulePreview);
  nameInput.addEventListener("change", () => {
    project.name = nameInput.value.trim() || "untitled";
  });
  outlineGrid.addEventListener("change", schedulePreview);
  outlineSlot.addEventListener("change", () => {
    project.outline_slot = clampOutlineSlot(outlineSlot.value);
    schedulePreview();
  });

  document.getElementById("btn-new").addEventListener("click", () => {
    if (confirm("Start a blank grid?")) loadNew();
  });

  document.getElementById("btn-upload").addEventListener("click", () => {
    const input = document.createElement("input");
    input.type = "file";
    input.accept = "image/*";
    input.onchange = () => {
      if (input.files?.[0]) openCrop(input.files[0]);
    };
    input.click();
  });

  document.getElementById("load-json").addEventListener("change", async (ev) => {
    const file = ev.target.files?.[0];
    if (!file) return;
    try {
      const text = await file.text();
      const data = JSON.parse(text);
      if (!data.pixels || !data.palette) throw new Error("Not a Pixel Stitcher project");
      project = data;
      if (!project.width) project.width = project.pixels.length;
      if (!project.height) project.height = project.pixels.length;
      migrateOutlineFromLegacy(project);
      nameInput.value = project.name || "untitled";
      sizeInput.value = String(project.size_mm || cfg.defaultSize);
      gridSizeInput.value = String(project.width);
      warningEl.hidden = true;
      clearHistory();
      syncGridLabel();
      syncFillControl();
      syncOutlineControls();
      renderThreads();
      drawGrid();
      schedulePreview();
    } catch (err) {
      alert(err.message || "Invalid JSON");
    }
    ev.target.value = "";
  });

  document.getElementById("btn-dst").addEventListener("click", () => download("/api/export/dst", "design.dst"));
  document.getElementById("btn-setup").addEventListener("click", () => download("/api/export/setup", "setup.pdf"));
  document.getElementById("btn-json").addEventListener("click", () => download("/api/export/json", "design.pixel.json"));

  cropCanvas.addEventListener("pointerdown", (ev) => {
    cropState.dragging = true;
    const p = cropPointer(ev);
    cropState.lastX = p.x;
    cropState.lastY = p.y;
    cropCanvas.setPointerCapture(ev.pointerId);
  });
  cropCanvas.addEventListener("pointermove", (ev) => {
    if (!cropState.dragging) return;
    const p = cropPointer(ev);
    cropState.x += p.x - cropState.lastX;
    cropState.y += p.y - cropState.lastY;
    cropState.lastX = p.x;
    cropState.lastY = p.y;
    clampCrop();
    drawCrop();
  });
  cropCanvas.addEventListener("pointerup", () => {
    cropState.dragging = false;
  });
  cropCanvas.addEventListener(
    "wheel",
    (ev) => {
      ev.preventDefault();
      const factor = ev.deltaY > 0 ? 1.06 : 0.94;
      const old = cropState.size;
      cropState.size *= factor;
      cropState.x -= (cropState.size - old) / 2;
      cropState.y -= (cropState.size - old) / 2;
      clampCrop();
      drawCrop();
    },
    { passive: false }
  );

  document.getElementById("crop-grid-dec").addEventListener("click", () => {
    setCropGridValue(cropGridN() - 1);
  });
  document.getElementById("crop-grid-inc").addEventListener("click", () => {
    setCropGridValue(cropGridN() + 1);
  });
  cropGridInput.addEventListener("input", () => {
    syncCropGridLabel(cropGridN());
    if (cropImage) drawCrop();
  });
  cropGridInput.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") {
      ev.preventDefault();
      setCropGridValue(cropGridInput.value);
    }
  });
  cropGridInput.addEventListener("change", () => {
    setCropGridValue(cropGridInput.value);
  });

  document.getElementById("crop-cancel").addEventListener("click", () => cropDialog.close());
  document.getElementById("crop-apply").addEventListener("click", applyCrop);

  loadNew();
})();
