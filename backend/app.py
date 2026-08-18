"""
app.py
------------------------------------------------------------------
Flask backend for the Intelligent Data Quality Inspector.

Routes:
  GET  /                          -> serves the frontend (index.html)
  POST /api/upload                -> upload CSV / Excel / JSON, returns dataset_id
  POST /api/analyze/<dataset_id>  -> runs the full pandas/NumPy pipeline
  GET  /api/chart/<dataset_id>/<kind> -> matplotlib chart, returned as PNG (base64 JSON)
  GET  /api/export/<dataset_id>/<fmt> -> download CSV / XLSX / JSON report
  GET  /api/logs                  -> JSON activity log (for the live console panel)
  GET  /api/sample                -> loads the bundled sample dataset (demo button)
------------------------------------------------------------------
"""

import os
import io
import base64
import sys

from flask import Flask, request, jsonify, send_file, render_template

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import engine  # noqa: E402

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

app = Flask(
    __name__,
    template_folder=os.path.join(BASE_DIR, "templates"),
    static_folder=os.path.join(BASE_DIR, "static"),
)
app.config["MAX_CONTENT_LENGTH"] = 25 * 1024 * 1024  # 25 MB

ALLOWED_EXT = {"csv", "xlsx", "xls", "json"}

# cache of last analysis per dataset, so chart endpoints don't recompute
_LAST_ANALYSIS = {}


def _allowed(filename):
    return "." in filename and filename.rsplit(".", 1)[-1].lower() in ALLOWED_EXT


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/upload", methods=["POST"])
def upload():
    if "file" not in request.files:
        return jsonify({"error": "No file part in request"}), 400
    file = request.files["file"]
    if file.filename == "":
        return jsonify({"error": "No file selected"}), 400
    if not _allowed(file.filename):
        engine.logger.log("ERROR", "UPLOAD_REJECTED", f"Rejected file '{file.filename}' (unsupported type)")
        return jsonify({"error": "Unsupported file type. Use CSV, XLSX, XLS or JSON."}), 400

    save_path = os.path.join(engine.UPLOAD_DIR, file.filename)
    file.save(save_path)

    try:
        dataset_id = engine.load_file(save_path, file.filename)
    except Exception as exc:
        engine.logger.log("ERROR", "UPLOAD_FAILED", str(exc))
        return jsonify({"error": str(exc)}), 400

    df = engine.get_dataset(dataset_id)
    return jsonify({
        "dataset_id": dataset_id,
        "filename": file.filename,
        "rows": int(df.shape[0]),
        "cols": int(df.shape[1]),
        "columns": list(df.columns),
    })


@app.route("/api/sample", methods=["GET"])
def sample():
    sample_path = os.path.join(BASE_DIR, "sample_data.csv")
    dataset_id = engine.load_file(sample_path, "sample_data.csv")
    df = engine.get_dataset(dataset_id)
    return jsonify({
        "dataset_id": dataset_id,
        "filename": "sample_data.csv",
        "rows": int(df.shape[0]),
        "cols": int(df.shape[1]),
        "columns": list(df.columns),
    })


@app.route("/api/analyze/<dataset_id>", methods=["POST"])
def analyze(dataset_id):
    body = request.get_json(silent=True) or {}
    group_col = body.get("group_col")
    agg_col = body.get("agg_col")
    try:
        result = engine.run_full_analysis(dataset_id, group_col, agg_col)
    except KeyError as exc:
        return jsonify({"error": str(exc)}), 404
    except Exception as exc:
        engine.logger.log("ERROR", "ANALYZE_FAILED", str(exc))
        return jsonify({"error": str(exc)}), 500

    _LAST_ANALYSIS[dataset_id] = result
    return jsonify(result)


def _fig_to_base64(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150, bbox_inches="tight", transparent=True)
    plt.close(fig)
    buf.seek(0)
    return base64.b64encode(buf.read()).decode("utf-8")


# ---- dark, on-brand matplotlib styling ---------------------------------
def _style_axes(ax, fig):
    fig.patch.set_alpha(0)
    ax.set_facecolor("#0f1420")
    ax.tick_params(colors="#9fb0c3", labelsize=9)
    for spine in ax.spines.values():
        spine.set_color("#2a3346")
    ax.xaxis.label.set_color("#c9d4e2")
    ax.yaxis.label.set_color("#c9d4e2")
    ax.title.set_color("#e9eef5")
    ax.grid(True, color="#1c2434", linewidth=0.6, alpha=0.7)


@app.route("/api/chart/<dataset_id>/<kind>", methods=["GET"])
def chart(dataset_id, kind):
    try:
        df = engine.get_dataset(dataset_id)
    except KeyError as exc:
        return jsonify({"error": str(exc)}), 404

    numeric_cols = df.select_dtypes(include=np.number).columns.tolist()
    col = request.args.get("col", numeric_cols[0] if numeric_cols else None)

    fig, ax = plt.subplots(figsize=(6, 3.6))

    if kind == "missingness":
        pct = (df.isnull().mean() * 100).sort_values(ascending=False)
        colors = ["#ff6b6b" if v > 0 else "#3ddc97" for v in pct.values]
        ax.bar(pct.index.astype(str), pct.values, color=colors)
        ax.set_ylabel("% missing")
        ax.set_title("Missing Values by Column")
        plt.setp(ax.get_xticklabels(), rotation=40, ha="right")

    elif kind == "distribution" and col:
        arr = df[col].dropna().to_numpy(dtype=float)
        ax.hist(arr, bins=25, color="#5b8cff", edgecolor="#0f1420", alpha=0.9)
        mean = np.mean(arr)
        ax.axvline(mean, color="#ffb454", linestyle="--", linewidth=1.4, label=f"mean={mean:.2f}")
        ax.set_title(f"Distribution — {col}")
        ax.set_xlabel(col)
        ax.set_ylabel("frequency")
        ax.legend(facecolor="#131a29", edgecolor="#2a3346", labelcolor="#e9eef5", fontsize=8)

    elif kind == "boxplot" and col:
        arr = df[col].dropna().to_numpy(dtype=float)
        bp = ax.boxplot(arr, vert=False, patch_artist=True,
                         boxprops=dict(facecolor="#5b8cff", color="#c9d4e2"),
                         medianprops=dict(color="#ffb454", linewidth=2),
                         whiskerprops=dict(color="#c9d4e2"),
                         capprops=dict(color="#c9d4e2"),
                         flierprops=dict(markerfacecolor="#ff6b6b", marker="o", markersize=5,
                                          markeredgecolor="none"))
        ax.set_title(f"Outlier Scan (IQR) — {col}")
        ax.set_yticks([])

    elif kind == "correlation":
        num_df = df.select_dtypes(include=np.number)
        if num_df.shape[1] < 2:
            return jsonify({"error": "Need at least 2 numeric columns for correlation"}), 400
        corr = num_df.corr().to_numpy()
        im = ax.imshow(corr, cmap="coolwarm", vmin=-1, vmax=1)
        ax.set_xticks(range(len(num_df.columns)))
        ax.set_yticks(range(len(num_df.columns)))
        ax.set_xticklabels(num_df.columns, rotation=45, ha="right", fontsize=8)
        ax.set_yticklabels(num_df.columns, fontsize=8)
        ax.set_title("Correlation Matrix")
        cbar = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
        cbar.ax.tick_params(colors="#9fb0c3", labelsize=8)

    else:
        plt.close(fig)
        return jsonify({"error": f"Unknown chart kind or missing numeric column: {kind}"}), 400

    _style_axes(ax, fig)
    fig.tight_layout()
    img_b64 = _fig_to_base64(fig)
    engine.logger.log("INFO", "CHART_RENDER", f"Rendered '{kind}' chart" + (f" for column '{col}'" if col else ""))
    return jsonify({"image": img_b64, "kind": kind, "col": col})


@app.route("/api/export/<dataset_id>/<fmt>", methods=["GET"])
def export(dataset_id, fmt):
    analysis = _LAST_ANALYSIS.get(dataset_id)
    if analysis is None:
        try:
            analysis = engine.run_full_analysis(dataset_id)
        except KeyError as exc:
            return jsonify({"error": str(exc)}), 404

    try:
        path = engine.export_report(dataset_id, analysis, fmt)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    return send_file(path, as_attachment=True, download_name=os.path.basename(path))


@app.route("/api/logs", methods=["GET"])
def logs():
    limit = int(request.args.get("limit", 60))
    return jsonify(engine.logger.recent(limit))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
   