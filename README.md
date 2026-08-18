# SIGNAL — Intelligent Data Quality Inspector

A full-stack web application that runs an uploaded CSV / Excel / JSON dataset
through a complete **pandas + NumPy** diagnostic pipeline and renders the
result as a live, animated dashboard — quality score, missingness, outliers,
distributions, correlations, group behaviour, and downloadable reports.

Built for an AI/Data Developer role evaluation: every requested library and
function is genuinely used in the pipeline (see the checklist below), not
just imported for show.

---

## Stack

| Layer      | Technology |
|------------|------------|
| Backend    | Python, Flask (REST API) |
| Analysis   | pandas, NumPy |
| Charts     | Matplotlib (server-rendered PNG, base64-streamed to the browser) |
| I/O        | CSV, Excel (openpyxl), JSON |
| Logging    | Structured JSON activity log, streamed live to the UI |
| Frontend   | Vanilla HTML / CSS / JS — no build step required |

## Project structure

```
dq_inspector/
├── backend/
│   ├── app.py          # Flask app & REST routes
│   └── engine.py        # pandas/NumPy analysis engine + JSON logger
├── templates/
│   └── index.html       # single-page dashboard UI
├── static/
│   ├── css/style.css     # "instrument console" design system
│   └── js/main.js        # frontend controller (fetch, render, poll logs)
├── data/
│   ├── uploads/          # uploaded files land here
│   ├── exports/          # generated reports land here
│   └── logs/activity_log.json
├── sample_data.csv       # bundled demo dataset (sales data w/ nulls, dupes, outliers)
└── requirements.txt
```

## Run it

```bash
cd dq_inspector
pip install -r requirements.txt
python backend/app.py
```

Then open **http://127.0.0.1:5000**. Click **"Load sample dataset"** for an
instant demo, or drag your own CSV/XLSX/JSON file into the scanner.

## Feature checklist (what covers what)

**Pandas** — `engine.py`
- `read_csv` / `read_excel` (openpyxl engine) / `read_json` — `load_file()`
- `isnull()`, `.dropna()`, `.drop_duplicates()` — `cleaning_report()`
- `.groupby()`, `.sort_values()`, `.merge()`, boolean filtering — `group_summary()`
- `.describe()`, dtypes, shape — `profile_structure()`
- Exporting reports — `.to_csv()`, `.to_excel()` (multi-sheet via `ExcelWriter`), `json.dump()` — `export_report()`

**NumPy** — `numeric_statistics()` in `engine.py`
- Array construction (`to_numpy`), `mean`, `median`, `std`, `var`
- `percentile` (P25/P50/P75/P90/P99), `min`, `max`, `ptp` (range)
- Outlier detection via **IQR fences** and **Z-score** methods
- Vectorised math: `sum`, `cumsum`, `sqrt`, `log1p`

**Matplotlib** — `app.py` (`/api/chart/<id>/<kind>`)
- Missingness bar chart, histogram + mean line, IQR boxplot, correlation heatmap
- Rendered server-side, dark-themed to match the UI, streamed as base64 PNG

**JSON logging**
- Every backend operation (load, clean, group, stats, export, chart) is
  appended to `data/logs/activity_log.json` with timestamp/level/message
  and streamed live into the console panel on the right of the UI.

## Design notes

The UI is styled as a diagnostic instrument console rather than a generic
dashboard: dark navy base, phosphor-amber accent, monospace data readouts,
an ambient scan-line sweep, an animated scan sequence while the pipeline
runs, and a live streaming activity log — reinforcing the "inspector"
metaphor the project is named for.
