(() => {
  const EMPTY = -1;
  const cfg = window.PIXEL_STITCHER;

  /** @type {{name:string,width:number,height:number,size_mm:number,fill:string,max_threads:number,palette:Array<{hex:string,name:string}>,pixels:number[][]}} */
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
  const sizeUnitSelect = document.getElementById("size-unit");
  const maxThreadsInput = document.getElementById("max-threads");
  const threadMaxHint = document.getElementById("thread-max-hint");
  const addThreadBtn = document.getElementById("btn-add-thread");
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
  const cropMaxThreads = document.getElementById("crop-max-threads");

  const qrDialog = document.getElementById("qr-dialog");
  const qrText = document.getElementById("qr-text");
  const qrVersion = document.getElementById("qr-version");
  const qrError = document.getElementById("qr-error");
  const qrQuiet = document.getElementById("qr-quiet");
  const qrMeta = document.getElementById("qr-meta");
  const qrWarning = document.getElementById("qr-warning");
  const qrPreview = document.getElementById("qr-preview");
  const qrPreviewCtx = qrPreview.getContext("2d");
  let qrPending = null;
  let qrTimer = null;

  let cropImage = null;
  let cropFile = null;
  let cropState = { x: 0, y: 0, size: 100, dragging: false, lastX: 0, lastY: 0 };

  const TOKEN_KEY = "pixelStitcherAccessToken";
  const UNIT_KEY = "pixelStitcherUnit";
  const MM_PER_IN = cfg.mmPerInch || 25.4;
  let sizeUnit = localStorage.getItem(UNIT_KEY) === "in" ? "in" : "mm";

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

  /** Add a section `{id, title, intro?, entries:[{name, body}]}` to grow help later. */
  const HELP = [
    {
      id: "stitch-fills",
      title: "Stitch fills",
      intro:
        "Fill is how each painted pixel is sewn. The DST, stitch simulation, and setup sheet all use the same choice.",
      entries: [
        {
          name: "Block (default)",
          body: "Same-color pixels in a row are merged into one strip and filled with dense parallel stitches (about 1.2 mm long). Quick to sew, but a run of pixels reads as one bar instead of separate squares.",
        },
        {
          name: "Tatami",
          body: "The same merged-strip fill as Block, with stitch points offset (brick/stagger) on alternate rows so the surface looks like classic tatami.",
        },
        {
          name: "Satin",
          body: "Each pixel is its own square. Dense horizontal stitches, each one pull from the left edge to the right edge of that pixel.",
        },
        {
          name: "Long stitch",
          body: "Like satin, but sparse (about 1.2 mm between rows). Each stitch is still one pull across the pixel.",
        },
        {
          name: "DXP",
          body: "Double expression pixels: two diagonal hatches per square (including the long corner-to-corner). Same-color islands are path-planned to cut jumps. If the needle is not already on the next square’s edge, it walks the grooves between pixels and tacks the corners. Separate islands of the same color still trim when the hop is long.",
        },
      ],
    },
    {
      id: "size-units",
      title: "Size and units",
      intro:
        "The hoop size is stored in millimetres. Switch the size field to inches if you prefer; it is converted to mm before stitching.",
      entries: [
        {
          name: "Default 250 mm",
          body: "New designs start at 250 mm (about 9.84 in) square. You can go from 96 mm up to 1000 mm. Cell size is hoop size ÷ grid.",
        },
        {
          name: "Grid",
          body: "Square grids from 8×8 to 69×69. Version 11 QR codes need 69×69 once the quiet zone is included.",
        },
      ],
    },
    {
      id: "threads",
      title: "Threads",
      intro:
        "Palette slots are machine needles. Unused slots are dropped after image import so only colours that appear on the grid stay in the list.",
      entries: [
        {
          name: "Max colours",
          body: "Default is 10. The hard cap is 30. Set the max when importing an image, or change it in the Threads panel, then use Add colour.",
        },
        {
          name: "Needle order",
          body: "Slot 1 sews first, last slot sews last. Drag the handle or use the arrows. Put outlines at the bottom of the list so they stitch on top of fills.",
        },
        {
          name: "Remove colour",
          body: "The × on a needle drops that slot. Cells painted with it become transparent. You must keep at least one colour.",
        },
        {
          name: "Outline needle",
          body: "The optional pixel-grid outline is an extra colour change at the end. It reuses a fill colour but still needs that thread loaded on a separate needle.",
        },
      ],
    },
    {
      id: "qr-codes",
      title: "QR codes",
      intro:
        "QR mode builds a two-colour pixel grid (dark modules + light quiet zone) ready to stitch. Auto picks the smallest version that fits, then the highest error correction that still fits that version.",
      entries: [
        {
          name: "Versions 1–11",
          body: "Version 1 is 21×21 modules; version 11 is 61×61. Quiet zone (0–4, default 4) is added around the modules. Under 4 may not scan.",
        },
        {
          name: "Overrides",
          body: "You can lock a version and/or error level (L, M, Q, H). If the text cannot fit, you will get an error instead of a larger QR than version 11.",
        },
        {
          name: "Scanning",
          body: "Keep dark and light contrast high. Satin or DXP fills keep each module as its own square; Block may merge a run of modules into one bar.",
        },
      ],
    },
  ];

  function clampFill(value) {
    const v = (value || "block").toLowerCase();
    return FILLS.includes(v) ? v : "block";
  }

  function clampMaxThreads(value, paletteLen) {
    let n = Number(value);
    if (Number.isNaN(n)) n = cfg.defaultThreads;
    n = Math.min(cfg.maxThreads, Math.max(cfg.minThreads, Math.round(n)));
    const used = paletteLen ?? project?.palette?.length ?? 0;
    return Math.max(n, used);
  }

  function mmToDisplay(mm) {
    if (sizeUnit === "in") return Math.round((mm / MM_PER_IN) * 100) / 100;
    return Math.round(Number(mm) * 10) / 10;
  }

  function displayToMm(value) {
    const n = Number(value);
    if (Number.isNaN(n)) return cfg.defaultSize;
    return sizeUnit === "in" ? n * MM_PER_IN : n;
  }

  function clampSizeMm(mm) {
    return Math.min(cfg.maxSize, Math.max(cfg.minSize, mm));
  }

  function formatSize(mm) {
    return sizeUnit === "in" ? `${mmToDisplay(mm)} in` : `${Math.round(mm)} mm`;
  }

  function formatCell(mmPerPx) {
    if (sizeUnit === "in") return `${(mmPerPx / MM_PER_IN).toFixed(3)} in / pixel`;
    return `${mmPerPx.toFixed(2)} mm / pixel`;
  }

  function syncSizeBounds() {
    if (sizeUnit === "in") {
      sizeInput.min = (cfg.minSize / MM_PER_IN).toFixed(2);
      sizeInput.max = (cfg.maxSize / MM_PER_IN).toFixed(2);
      sizeInput.step = "0.05";
    } else {
      sizeInput.min = String(cfg.minSize);
      sizeInput.max = String(cfg.maxSize);
      sizeInput.step = "1";
    }
    sizeUnitSelect.value = sizeUnit;
  }

  function syncSizeControl() {
    syncSizeBounds();
    const mm = project ? project.size_mm : cfg.defaultSize;
    sizeInput.value = String(mmToDisplay(mm));
  }

  function syncThreadCap() {
    if (!project) return;
    project.max_threads = clampMaxThreads(project.max_threads, project.palette.length);
    maxThreadsInput.value = String(project.max_threads);
    threadMaxHint.textContent = `Max colours allowed is currently ${project.max_threads}.`;
    addThreadBtn.disabled = project.palette.length >= project.max_threads;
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
    if (project.max_threads == null) project.max_threads = cfg.defaultThreads;
    syncSizeControl();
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
    let size = clampSizeMm(displayToMm(sizeInput.value));
    sizeInput.value = String(mmToDisplay(size));
    project.size_mm = size;
    project.outline_grid = !!outlineGrid.checked;
    project.outline_slot = clampOutlineSlot(outlineSlot.value);
    project.fill = clampFill(fillSelect.value);
    project.max_threads = clampMaxThreads(maxThreadsInput.value, project.palette.length);
    const n = gridN();
    cellMm.textContent = formatCell(size / n);
    syncGridLabel();
    syncThreadCap();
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

      const grip = document.createElement("span");
      grip.className = "thread-grip";
      grip.draggable = true;
      grip.title = "Drag to reorder";
      grip.setAttribute("aria-label", `Drag needle ${i + 1}`);
      grip.textContent = "⋮⋮";
      grip.addEventListener("click", (e) => e.stopPropagation());
      grip.addEventListener("dragstart", (e) => {
        e.dataTransfer.setData("text/plain", String(i));
        e.dataTransfer.effectAllowed = "move";
        row.classList.add("dragging");
      });
      grip.addEventListener("dragend", clearThreadDropMarks);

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

      row.addEventListener("dragover", (e) => {
        e.preventDefault();
        const before = e.clientY < row.getBoundingClientRect().top + row.offsetHeight / 2;
        row.classList.toggle("drop-before", before);
        row.classList.toggle("drop-after", !before);
      });
      row.addEventListener("dragleave", () => {
        row.classList.remove("drop-before", "drop-after");
      });
      row.addEventListener("drop", (e) => {
        e.preventDefault();
        const from = Number(e.dataTransfer.getData("text/plain"));
        const before = e.clientY < row.getBoundingClientRect().top + row.offsetHeight / 2;
        let to = before ? i : i + 1;
        if (from < to) to -= 1;
        moveThread(from, to);
      });

      row.append(grip, needle, color, name);
      if (project.palette.length > 1) {
        const movers = document.createElement("span");
        movers.className = "thread-move";
        const up = document.createElement("button");
        up.type = "button";
        up.className = "ghost icon-btn thread-nudge";
        up.title = "Move up (sew earlier)";
        up.textContent = "▲";
        up.disabled = i === 0;
        up.addEventListener("click", (e) => {
          e.stopPropagation();
          moveThread(i, i - 1);
        });
        const down = document.createElement("button");
        down.type = "button";
        down.className = "ghost icon-btn thread-nudge";
        down.title = "Move down (sew later)";
        down.textContent = "▼";
        down.disabled = i === project.palette.length - 1;
        down.addEventListener("click", (e) => {
          e.stopPropagation();
          moveThread(i, i + 1);
        });
        movers.append(up, down);

        const del = document.createElement("button");
        del.type = "button";
        del.className = "ghost icon-btn thread-remove";
        del.title = `Remove needle ${i + 1}`;
        del.setAttribute("aria-label", `Remove needle ${i + 1}`);
        del.textContent = "×";
        del.addEventListener("click", (e) => {
          e.stopPropagation();
          removeThread(i);
        });
        row.append(movers, del);
      }
      row.addEventListener("click", () => {
        selectedThread = i;
        eraseMode = false;
        eraseBtn.classList.remove("active");
        renderThreads();
      });
      threadList.appendChild(row);
    });
    eraseBtn.classList.toggle("active", eraseMode);
    syncThreadCap();
    renderOutlineSlotOptions();
  }

  function clearThreadDropMarks() {
    threadList.querySelectorAll(".thread-row").forEach((el) => {
      el.classList.remove("dragging", "drop-before", "drop-after");
    });
  }

  function moveThread(from, to) {
    if (!project) return;
    const n = project.palette.length;
    if (from === to || from < 0 || to < 0 || from >= n || to >= n) {
      clearThreadDropMarks();
      return;
    }
    const order = project.palette.map((_, i) => i);
    const [moved] = order.splice(from, 1);
    order.splice(to, 0, moved);
    const remap = Array(n);
    order.forEach((oldPos, newPos) => {
      remap[oldPos] = newPos;
    });
    const [slot] = project.palette.splice(from, 1);
    project.palette.splice(to, 0, slot);
    project.pixels = project.pixels.map((row) =>
      row.map((v) => (v < 0 ? v : remap[v]))
    );
    project.outline_slot = remap[project.outline_slot] ?? 0;
    selectedThread = remap[selectedThread] ?? 0;
    clearHistory();
    renderThreads();
    drawGrid();
    schedulePreview();
  }

  function addThread() {
    if (!project) return;
    project.max_threads = clampMaxThreads(project.max_threads, project.palette.length);
    if (project.palette.length >= project.max_threads) return;
    const i = project.palette.length;
    const hex = (cfg.defaultPalette && cfg.defaultPalette[i]) || "#888888";
    project.palette.push({ hex, name: `Thread ${i + 1}` });
    selectedThread = i;
    eraseMode = false;
    renderThreads();
    schedulePreview();
  }

  function removeThread(index) {
    if (!project || project.palette.length <= 1) return;
    if (index < 0 || index >= project.palette.length) return;
    project.palette.splice(index, 1);
    project.pixels = project.pixels.map((row) =>
      row.map((v) => (v === index ? EMPTY : v > index ? v - 1 : v))
    );
    if (project.outline_slot === index) project.outline_slot = 0;
    else if (project.outline_slot > index) project.outline_slot -= 1;
    if (selectedThread === index) selectedThread = Math.min(index, project.palette.length - 1);
    else if (selectedThread > index) selectedThread -= 1;
    clearHistory();
    renderThreads();
    drawGrid();
    schedulePreview();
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
    statsEl.textContent = `${stats.stitch_count.toLocaleString()} stitches · ${formatSize(stats.size_mm)} · ${formatCell(stats.cell_mm)} · ${gridN()}×${gridN()}`;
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
      cropMaxThreads.value = String(
        clampMaxThreads(project?.max_threads ?? cfg.defaultThreads, 0)
      );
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
    fd.append("max_threads", String(clampMaxThreads(cropMaxThreads.value, 0)));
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
    project.size_mm = clampSizeMm(displayToMm(sizeInput.value));
    project.max_threads = clampMaxThreads(
      project.max_threads ?? cropMaxThreads.value,
      project.palette.length
    );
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
    syncSizeControl();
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
  sizeUnitSelect.addEventListener("change", () => {
    const mm = project ? project.size_mm : cfg.defaultSize;
    sizeUnit = sizeUnitSelect.value === "in" ? "in" : "mm";
    localStorage.setItem(UNIT_KEY, sizeUnit);
    project.size_mm = mm;
    syncSizeControl();
    schedulePreview();
  });
  addThreadBtn.addEventListener("click", addThread);
  maxThreadsInput.addEventListener("change", () => {
    project.max_threads = clampMaxThreads(maxThreadsInput.value, project.palette.length);
    syncThreadCap();
  });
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

  (function initQrVersions() {
    for (let v = 1; v <= (cfg.qrMaxVersion || 11); v += 1) {
      const opt = document.createElement("option");
      const modules = 21 + 4 * (v - 1);
      opt.value = String(v);
      opt.textContent = `${v} (${modules}×${modules})`;
      qrVersion.appendChild(opt);
    }
  })();

  function drawQrPreview(proj) {
    const n = proj.width;
    const css = 232;
    const dpr = Math.max(1, window.devicePixelRatio || 1);
    qrPreview.width = Math.round(css * dpr);
    qrPreview.height = Math.round(css * dpr);
    qrPreview.style.width = `${css}px`;
    qrPreview.style.height = `${css}px`;
    qrPreviewCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const s = css / n;
    for (let y = 0; y < n; y++) {
      for (let x = 0; x < n; x++) {
        const idx = proj.pixels[y][x];
        qrPreviewCtx.fillStyle = proj.palette[idx]?.hex || "#F5E6C8";
        qrPreviewCtx.fillRect(x * s, y * s, s, s);
      }
    }
  }

  async function previewQr() {
    const text = qrText.value.trim();
    qrPending = null;
    if (!text) {
      qrMeta.textContent = "";
      qrWarning.hidden = true;
      qrPreviewCtx.setTransform(1, 0, 0, 1, 0, 0);
      qrPreviewCtx.clearRect(0, 0, qrPreview.width, qrPreview.height);
      return;
    }
    const body = {
      text,
      version: qrVersion.value === "auto" ? null : Number(qrVersion.value),
      error: qrError.value === "auto" ? null : qrError.value,
      quiet_zone: Number(qrQuiet.value),
      name: nameInput.value.trim() || "qr",
      size_mm: project?.size_mm ?? cfg.defaultSize,
      max_threads: Math.max(2, project?.max_threads ?? cfg.defaultThreads),
    };
    const res = await apiFetch("/api/from-qr", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      qrWarning.textContent = err.detail || "Could not build QR code";
      qrWarning.hidden = false;
      qrMeta.textContent = "";
      return;
    }
    const data = await res.json();
    qrPending = data;
    const qz = data.quiet_zone;
    qrMeta.textContent = `Version ${data.version} · ${data.error} · ${data.grid}×${data.grid} grid · quiet zone ${qz}`;
    if (data.warning) {
      qrWarning.textContent = data.warning;
      qrWarning.hidden = false;
    } else {
      qrWarning.hidden = true;
    }
    drawQrPreview(data.project);
  }

  function scheduleQrPreview() {
    clearTimeout(qrTimer);
    qrTimer = setTimeout(previewQr, 280);
  }

  function applyQr() {
    if (!qrPending?.project) {
      previewQr().then(() => {
        if (qrPending?.project) applyQr();
      });
      return;
    }
    const keepOutline = outlineGrid.checked;
    const keepOutlineSlot = clampOutlineSlot(outlineSlot.value);
    const keepFill = clampFill(fillSelect.value);
    const keepSize = project?.size_mm ?? cfg.defaultSize;
    project = qrPending.project;
    project.size_mm = clampSizeMm(keepSize);
    project.outline_grid = keepOutline;
    project.outline_slot = Math.min(keepOutlineSlot, project.palette.length - 1);
    project.fill = keepFill;
    nameInput.value = project.name;
    gridSizeInput.value = String(project.width);
    if (qrPending.warning) {
      warningEl.textContent = qrPending.warning;
      warningEl.hidden = false;
    } else {
      warningEl.hidden = true;
    }
    selectedThread = 0;
    eraseMode = false;
    qrDialog.close();
    clearHistory();
    syncSizeControl();
    syncGridLabel();
    syncFillControl();
    syncOutlineControls();
    renderThreads();
    drawGrid();
    schedulePreview();
  }

  document.getElementById("btn-qr").addEventListener("click", () => {
    qrDialog.showModal();
    if (qrText.value.trim()) previewQr();
    else qrText.focus();
  });
  document.getElementById("qr-cancel").addEventListener("click", () => qrDialog.close());
  document.getElementById("qr-apply").addEventListener("click", applyQr);
  qrText.addEventListener("input", scheduleQrPreview);
  qrVersion.addEventListener("change", previewQr);
  qrError.addEventListener("change", previewQr);
  qrQuiet.addEventListener("change", previewQr);
  qrDialog.addEventListener("click", (ev) => {
    if (ev.target === qrDialog) qrDialog.close();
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
      if (project.max_threads == null) {
        project.max_threads = Math.max(cfg.defaultThreads, project.palette.length);
      }
      nameInput.value = project.name || "untitled";
      syncSizeControl();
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

  const helpDialog = document.getElementById("help-dialog");
  const helpNav = document.getElementById("help-nav");
  const helpBody = document.getElementById("help-body");

  function renderHelp() {
    helpNav.innerHTML = "";
    helpBody.innerHTML = "";
    HELP.forEach((section) => {
      const link = document.createElement("a");
      link.href = `#help-${section.id}`;
      link.textContent = section.title;
      helpNav.appendChild(link);

      const wrap = document.createElement("section");
      wrap.id = `help-${section.id}`;
      const h = document.createElement("h3");
      h.textContent = section.title;
      wrap.appendChild(h);
      if (section.intro) {
        const intro = document.createElement("p");
        intro.className = "hint";
        intro.textContent = section.intro;
        wrap.appendChild(intro);
      }
      (section.entries || []).forEach((entry) => {
        const name = document.createElement("h4");
        name.textContent = entry.name;
        wrap.appendChild(name);
        const body = document.createElement("p");
        body.textContent = entry.body;
        wrap.appendChild(body);
      });
      helpBody.appendChild(wrap);
    });
  }

  renderHelp();
  document.getElementById("btn-help").addEventListener("click", () => {
    helpDialog.showModal();
  });
  document.getElementById("help-close").addEventListener("click", () => {
    helpDialog.close();
  });
  helpDialog.addEventListener("click", (ev) => {
    if (ev.target === helpDialog) helpDialog.close();
  });

  loadNew();
})();
