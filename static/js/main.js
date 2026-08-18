/* ==========================================================================
   SIGNAL — frontend controller
   Talks to the Flask API (/api/*), renders the diagnostic dashboard,
   and streams the JSON activity log into the console panel.
   ========================================================================== */

(() => {
  "use strict";

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => document.querySelectorAll(sel);

  // ---------------- state ----------------
  let currentDatasetId = null;
  let currentColumns = [];
  let currentNumericCols = [];
  let lastLogId = null;
  let logPollTimer = null;

  // ---------------- element refs ----------------
  const dropzone = $("#dropzone");
  const fileInput = $("#fileInput");
  const browseLink = $("#browseLink");
  const fileChip = $("#fileChip");
  const fileChipName = $("#fileChipName");
  const fileChipClear = $("#fileChipClear");
  const sampleBtn = $("#sampleBtn");
  const configPanel = $("#configPanel");
  const groupColSelect = $("#groupColSelect");
  const aggColSelect = $("#aggColSelect");
  const runAnalysisBtn = $("#runAnalysisBtn");
  const scanLoading = $("#scanLoading");
  const scanReadout = $("#scanReadout");
  const resultsSection = $("#results");
  const engineStatusDot = $("#engineStatusDot");
  const engineStatusText = $("#engineStatusText");
  const chartColSelect = $("#chartColSelect");
  const consoleBody = $("#consoleBody");

  // ---------------- helpers ----------------
  function setEngineStatus(state, label) {
    engineStatusDot.className = "status-dot " + state;
    engineStatusText.textContent = label;
  }

  function fmt(n, digits = 2) {
    if (n === null || n === undefined || Number.isNaN(n)) return "—";
    if (typeof n !== "number") return n;
    return Number(n).toLocaleString(undefined, { maximumFractionDigits: digits });
  }

  async function apiPost(url, body) {
    const res = await fetch(url, {
      method: "POST",
      headers: body instanceof FormData ? undefined : { "Content-Type": "application/json" },
      body: body instanceof FormData ? body : JSON.stringify(body || {}),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ error: res.statusText }));
      throw new Error(err.error || "Request failed");
    }
    return res.json();
  }

  async function apiGet(url) {
    const res = await fetch(url);
    if (!res.ok) {
      const err = await res.json().catch(() => ({ error: res.statusText }));
      throw new Error(err.error || "Request failed");
    }
    return res.json();
  }

  // ---------------- activity log polling ----------------
  function renderLog(records) {
    // records come newest-first from the API
    consoleBody.innerHTML = "";
    records.forEach((r) => {
      const line = document.createElement("div");
      line.className = "log-line";
      const t = new Date(r.timestamp).toLocaleTimeString();
      line.innerHTML = `<span class="log-time">${t}</span><span class="log-tag ${r.level}">${r.level}</span><span class="log-msg">${r.operation} — ${r.message}</span>`;
      consoleBody.appendChild(line);
    });
  }

  async function pollLogs() {
    try {
      const records = await apiGet("/api/logs?limit=80");
      renderLog(records);
    } catch (e) { /* silent */ }
  }

  function startLogPolling() {
    pollLogs();
    if (logPollTimer) clearInterval(logPollTimer);
    logPollTimer = setInterval(pollLogs, 2500);
  }

  // ---------------- upload flow ----------------
  function bindDropzone() {
    dropzone.addEventListener("click", () => fileInput.click());
    browseLink.addEventListener("click", (e) => { e.stopPropagation(); fileInput.click(); });

    ["dragenter", "dragover"].forEach((evt) =>
      dropzone.addEventListener(evt, (e) => { e.preventDefault(); dropzone.classList.add("dragover"); })
    );
    ["dragleave", "drop"].forEach((evt) =>
      dropzone.addEventListener(evt, (e) => { e.preventDefault(); dropzone.classList.remove("dragover"); })
    );
    dropzone.addEventListener("drop", (e) => {
      const file = e.dataTransfer.files[0];
      if (file) handleFile(file);
    });
    fileInput.addEventListener("change", () => {
      if (fileInput.files[0]) handleFile(fileInput.files[0]);
    });
    fileChipClear.addEventListener("click", (e) => {
      e.stopPropagation();
      resetIntake();
    });
    sampleBtn.addEventListener("click", loadSample);
  }

  function resetIntake() {
    currentDatasetId = null;
    fileInput.value = "";
    fileChip.hidden = true;
    dropzone.classList.remove("file-ready");
    configPanel.hidden = true;
    resultsSection.hidden = true;
    setEngineStatus("", "ENGINE IDLE");
  }

  async function handleFile(file) {
    setEngineStatus("busy", "UPLOADING…");
    fileChip.hidden = false;
    fileChipName.textContent = `${file.name} · ${(file.size / 1024).toFixed(1)} KB`;

    const formData = new FormData();
    formData.append("file", file);
    try {
      const data = await apiPost("/api/upload", formData);
      onDatasetReady(data);
    } catch (e) {
      setEngineStatus("", "UPLOAD FAILED");
      alert("Upload failed: " + e.message);
    }
  }

  async function loadSample() {
    setEngineStatus("busy", "LOADING SAMPLE…");
    try {
      const data = await apiGet("/api/sample");
      fileChip.hidden = false;
      fileChipName.textContent = `${data.filename} (bundled demo)`;
      onDatasetReady(data);
    } catch (e) {
      setEngineStatus("", "SAMPLE LOAD FAILED");
      alert("Could not load sample dataset: " + e.message);
    }
  }

  function onDatasetReady(data) {
    currentDatasetId = data.dataset_id;
    currentColumns = data.columns;
    dropzone.classList.add("file-ready");
    setEngineStatus("ready", `LOADED · ${data.rows} ROWS × ${data.cols} COLS`);
    populateConfig();
    configPanel.hidden = false;
    configPanel.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function populateConfig() {
    groupColSelect.innerHTML = currentColumns.map((c) => `<option value="${c}">${c}</option>`).join("");
    aggColSelect.innerHTML = currentColumns.map((c) => `<option value="${c}">${c}</option>`).join("");
  }

  // ---------------- run analysis ----------------
  runAnalysisBtnHandler();
  function runAnalysisBtnHandler() {
    runAnalysisBtn.addEventListener("click", runAnalysis);
  }

  const scanMessages = [
    "INITIALISING PANDAS PIPELINE…",
    "READING FRAME · CHECKING DTYPES…",
    "SCANNING FOR NULLS & DUPLICATES…",
    "COMPUTING NUMPY STATISTICS…",
    "DETECTING OUTLIERS (IQR / Z-SCORE)…",
    "RUNNING GROUPBY · SORT · MERGE…",
    "COMPOSITING QUALITY SCORE…",
  ];

  async function runAnalysis() {
    if (!currentDatasetId) return;
    resultsSection.hidden = true;
    scanLoading.hidden = false;
    scanLoading.scrollIntoView({ behavior: "smooth", block: "center" });
    setEngineStatus("busy", "ANALYSING…");
    runAnalysisBtn.disabled = true;

    let msgIdx = 0;
    const msgTimer = setInterval(() => {
      msgIdx = (msgIdx + 1) % scanMessages.length;
      scanReadout.textContent = scanMessages[msgIdx];
    }, 550);

    try {
      const body = { group_col: groupColSelect.value, agg_col: aggColSelect.value };
      const [analysis] = await Promise.all([
        apiPost(`/api/analyze/${currentDatasetId}`, body),
        new Promise((r) => setTimeout(r, 1900)), // let the scan animation breathe
      ]);
      clearInterval(msgTimer);
      scanLoading.hidden = true;
      renderResults(analysis);
      resultsSection.hidden = false;
      resultsSection.scrollIntoView({ behavior: "smooth", block: "start" });
      setEngineStatus("ready", "ANALYSIS COMPLETE");
    } catch (e) {
      clearInterval(msgTimer);
      scanLoading.hidden = true;
      setEngineStatus("", "ANALYSIS FAILED");
      alert("Analysis failed: " + e.message);
    } finally {
      runAnalysisBtn.disabled = false;
    }
  }

  // ---------------- rendering ----------------
  function renderResults(a) {
    renderScore(a.quality);
    renderStructureTiles(a.structure, a.cleaning);
    renderStatsTable(a.statistics);
    renderGroupTable(a.groups);
    renderPreviewTable(a.preview);
    setupChartColumnSelect(a.statistics);
    loadAllCharts();
  }

  function renderScore(q) {
    const circumference = 477.5;
    const pct = Math.max(0, Math.min(100, q.overall_score));
    const offset = circumference - (pct / 100) * circumference;
    const dial = $("#dialFill");
    dial.style.strokeDashoffset = String(circumference);
    // force reflow then animate
    requestAnimationFrame(() => { dial.style.strokeDashoffset = String(offset); });
    const colorMap = { A: "var(--green)", B: "var(--blue)", C: "var(--amber)", D: "var(--red)" };
    dial.style.stroke = colorMap[q.grade] || "var(--amber)";

    $("#scoreNumber").textContent = fmt(q.overall_score, 1);
    $("#scoreGrade").textContent = "GRADE " + q.grade;
    $("#verdictText").textContent = q.verdict;

    setBar("Completeness", q.components.completeness_pct);
    setBar("Uniqueness", q.components.uniqueness_pct);
    setBar("Consistency", q.components.consistency_pct);
  }

  function setBar(name, value) {
    const id = "bar" + name;
    const valId = "val" + name;
    const bar = document.getElementById(id);
    const val = document.getElementById(valId);
    requestAnimationFrame(() => { bar.style.width = value + "%"; });
    val.textContent = fmt(value, 1) + "%";
  }

  function renderStructureTiles(structure, cleaning) {
    const tiles = [
      { label: "Rows", value: structure.shape.rows, cls: "" },
      { label: "Columns", value: structure.shape.cols, cls: "" },
      { label: "Duplicate rows", value: structure.duplicate_rows, cls: structure.duplicate_rows > 0 ? "warn" : "ok" },
      { label: "Rows w/ nulls", value: cleaning.rows_with_any_null, cls: cleaning.rows_with_any_null > 0 ? "warn" : "ok" },
      { label: "Would remove on clean", value: cleaning.rows_removed_total, cls: cleaning.rows_removed_total > 0 ? "warn" : "ok" },
      { label: "Memory (KB)", value: fmt(structure.memory_kb, 1), cls: "" },
    ];
    const grid = $("#structureTiles");
    grid.innerHTML = tiles.map((t) => `
      <div class="tile">
        <div class="tile-label">${t.label}</div>
        <div class="tile-value ${t.cls}">${t.value}</div>
      </div>`).join("");
  }

  function renderStatsTable(stats) {
    const body = $("#statsTableBody");
    const cols = Object.keys(stats);
    if (cols.length === 0) {
      body.innerHTML = `<tr><td colspan="9">No numeric columns detected.</td></tr>`;
      return;
    }
    body.innerHTML = cols.map((col) => {
      const s = stats[col];
      return `<tr>
        <td>${col}</td>
        <td>${fmt(s.mean)}</td>
        <td>${fmt(s.median)}</td>
        <td>${fmt(s.std)}</td>
        <td>${fmt(s.percentiles.p25)}</td>
        <td>${fmt(s.percentiles.p75)}</td>
        <td>${fmt(s.percentiles.p99)}</td>
        <td class="${s.iqr_outlier_count > 0 ? "cell-flag" : ""}">${s.iqr_outlier_count}</td>
        <td class="${s.zscore_outlier_count > 0 ? "cell-flag" : ""}">${s.zscore_outlier_count}</td>
      </tr>`;
    }).join("");
  }

  function renderGroupTable(groups) {
    const sub = $("#groupSubtext");
    const body = $("#groupTableBody");
    if (!groups.available) {
      sub.textContent = "Not enough categorical + numeric columns to compute a group-by summary.";
      body.innerHTML = "";
      return;
    }
    sub.textContent = `Grouped by "${groups.group_col}", aggregating "${groups.agg_col}". ${groups.rows_above_group_average} rows exceed their own group's average.`;
    body.innerHTML = groups.grouped_table.map((row) => `
      <tr>
        <td>${row[groups.group_col]}</td>
        <td>${row.count}</td>
        <td>${fmt(row.mean)}</td>
        <td>${fmt(row.median)}</td>
        <td>${fmt(row.std)}</td>
        <td>${fmt(row.min)}</td>
        <td>${fmt(row.max)}</td>
        <td>${fmt(row.sum)}</td>
      </tr>`).join("");
  }

  function renderPreviewTable(preview) {
    const head = $("#previewTableHead");
    const body = $("#previewTableBody");
    if (!preview.length) { head.innerHTML = ""; body.innerHTML = ""; return; }
    const cols = Object.keys(preview[0]);
    head.innerHTML = `<tr>${cols.map((c) => `<th>${c}</th>`).join("")}</tr>`;
    body.innerHTML = preview.map((row) => `<tr>${cols.map((c) => `<td>${row[c] === null ? "∅" : row[c]}</td>`).join("")}</tr>`).join("");
  }

  function setupChartColumnSelect(stats) {
    currentNumericCols = Object.keys(stats);
    chartColSelect.innerHTML = currentNumericCols.map((c) => `<option value="${c}">${c}</option>`).join("");
    chartColSelect.onchange = loadAllCharts;
  }

  async function loadOneChart(kind, imgId, loadId, col) {
    const img = document.getElementById(imgId);
    const loader = document.getElementById(loadId);
    img.classList.remove("loaded");
    loader.classList.remove("hidden");
    loader.textContent = "rendering…";
    try {
      const url = `/api/chart/${currentDatasetId}/${kind}` + (col ? `?col=${encodeURIComponent(col)}` : "");
      const data = await apiGet(url);
      img.src = "data:image/png;base64," + data.image;
      img.onload = () => img.classList.add("loaded");
      loader.classList.add("hidden");
    } catch (e) {
      loader.textContent = "unavailable — " + e.message;
    }
  }

  function loadAllCharts() {
    const col = chartColSelect.value || currentNumericCols[0];
    loadOneChart("missingness", "chartMissing", "loadMissing");
    loadOneChart("distribution", "chartDist", "loadDist", col);
    loadOneChart("boxplot", "chartBox", "loadBox", col);
    loadOneChart("correlation", "chartCorr", "loadCorr");
  }

  // ---------------- exports ----------------
  function bindExports() {
    $$(".export-panel [data-fmt]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (!currentDatasetId) return;
        window.location.href = `/api/export/${currentDatasetId}/${btn.dataset.fmt}`;
      });
    });
  }

  // ---------------- init ----------------
  function init() {
    bindDropzone();
    bindExports();
    startLogPolling();
  }

  document.addEventListener("DOMContentLoaded", init);
})();
