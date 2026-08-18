"""
engine.py
------------------------------------------------------------------
Core analytical engine for the Intelligent Data Quality Inspector.

Everything the assignment brief asked for lives here, in one place,
so it is easy to point to during an evaluation:

  PANDAS  : read_csv, read_excel, isnull, dropna, drop_duplicates,
            groupby, describe, filtering, sorting, merging,
            exporting reports (csv / xlsx / json)

  NUMPY   : array construction, mean, median, std, percentiles,
            outlier detection (IQR + Z-score), min/max/sum/range,
            general vectorised math operations

  LOGGING : every operation is appended to a structured JSON log
            (data/logs/activity_log.json) with a timestamp, so the
            whole pipeline is auditable end-to-end.
------------------------------------------------------------------
"""

import os
import json
import time
import uuid
from datetime import datetime

import numpy as np
import pandas as pd

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UPLOAD_DIR = os.path.join(BASE_DIR, "data", "uploads")
EXPORT_DIR = os.path.join(BASE_DIR, "data", "exports")
LOG_PATH = os.path.join(BASE_DIR, "data", "logs", "activity_log.json")

os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(EXPORT_DIR, exist_ok=True)
os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)


# ------------------------------------------------------------------
# JSON activity logger
# ------------------------------------------------------------------
class ActivityLogger:
    """Appends structured events to a JSON log file (list of records)."""

    def __init__(self, path=LOG_PATH):
        self.path = path
        if not os.path.exists(self.path):
            with open(self.path, "w") as f:
                json.dump([], f)

    def log(self, level, operation, message, meta=None):
        record = {
            "id": str(uuid.uuid4())[:8],
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "level": level,          # INFO | WARN | ERROR | SUCCESS
            "operation": operation,  # e.g. "READ_CSV", "OUTLIER_SCAN"
            "message": message,
            "meta": meta or {},
        }
        try:
            with open(self.path, "r") as f:
                data = json.load(f)
        except (json.JSONDecodeError, FileNotFoundError):
            data = []
        data.append(record)
        data = data[-500:]  # keep the log bounded
        with open(self.path, "w") as f:
            json.dump(data, f, indent=2)
        return record

    def recent(self, limit=100):
        try:
            with open(self.path, "r") as f:
                data = json.load(f)
        except (json.JSONDecodeError, FileNotFoundError):
            data = []
        return list(reversed(data[-limit:]))


logger = ActivityLogger()


# ------------------------------------------------------------------
# In-memory dataset registry (dataset_id -> DataFrame + metadata)
# For a real deployment this would be Redis / a DB; in-memory keeps
# the reference implementation dependency-free.
# ------------------------------------------------------------------
_REGISTRY = {}


def _register(df: pd.DataFrame, source_name: str) -> str:
    dataset_id = str(uuid.uuid4())[:10]
    _REGISTRY[dataset_id] = {
        "df": df,
        "source_name": source_name,
        "created": datetime.utcnow().isoformat() + "Z",
    }
    return dataset_id


def get_dataset(dataset_id: str) -> pd.DataFrame:
    if dataset_id not in _REGISTRY:
        raise KeyError(f"Unknown dataset_id '{dataset_id}'")
    return _REGISTRY[dataset_id]["df"]


# ------------------------------------------------------------------
# Ingestion  (pandas: read_csv / read_excel)
# ------------------------------------------------------------------
def load_file(filepath: str, original_name: str) -> str:
    ext = original_name.lower().rsplit(".", 1)[-1]
    t0 = time.time()

    if ext == "csv":
        df = pd.read_csv(filepath)
        logger.log("INFO", "READ_CSV", f"Loaded '{original_name}' via pandas.read_csv",
                    {"rows": len(df), "cols": df.shape[1]})
    elif ext in ("xlsx", "xls"):
        df = pd.read_excel(filepath, engine="openpyxl")
        logger.log("INFO", "READ_EXCEL", f"Loaded '{original_name}' via pandas.read_excel (openpyxl)",
                    {"rows": len(df), "cols": df.shape[1]})
    elif ext == "json":
        df = pd.read_json(filepath)
        logger.log("INFO", "READ_JSON", f"Loaded '{original_name}' via pandas.read_json",
                    {"rows": len(df), "cols": df.shape[1]})
    else:
        logger.log("ERROR", "LOAD_FAILED", f"Unsupported file extension '.{ext}'")
        raise ValueError(f"Unsupported file type: .{ext}")

    dataset_id = _register(df, original_name)
    logger.log("SUCCESS", "DATASET_REGISTERED", f"Dataset registered as {dataset_id}",
                {"elapsed_ms": round((time.time() - t0) * 1000, 2)})
    return dataset_id


# ------------------------------------------------------------------
# Helper: numpy-safe JSON conversion
# ------------------------------------------------------------------
def _clean(obj):
    """Recursively convert numpy/pandas types into JSON-serialisable ones."""
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating,)):
        val = float(obj)
        return None if (np.isnan(val) or np.isinf(val)) else val
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if isinstance(obj, np.ndarray):
        return _clean(obj.tolist())
    if isinstance(obj, pd.Timestamp):
        return obj.isoformat()
    if isinstance(obj, float):
        return None if (np.isnan(obj) or np.isinf(obj)) else obj
    return obj


# ------------------------------------------------------------------
# 1) STRUCTURAL PROFILE  (pandas: dtypes, shape, describe, isnull)
# ------------------------------------------------------------------
def profile_structure(df: pd.DataFrame) -> dict:
    logger.log("INFO", "PROFILE_STRUCTURE", "Building structural profile of dataset")

    null_counts = df.isnull().sum()
    null_pct = (df.isnull().mean() * 100).round(2)

    dtype_map = {c: str(t) for c, t in df.dtypes.items()}
    numeric_cols = df.select_dtypes(include=np.number).columns.tolist()
    describe_block = df.describe(include="all").fillna("").to_dict()

    profile = {
        "shape": {"rows": df.shape[0], "cols": df.shape[1]},
        "columns": list(df.columns),
        "dtypes": dtype_map,
        "numeric_columns": numeric_cols,
        "null_counts": null_counts.to_dict(),
        "null_percent": null_pct.to_dict(),
        "duplicate_rows": int(df.duplicated().sum()),
        "describe": describe_block,
        "memory_kb": round(df.memory_usage(deep=True).sum() / 1024, 2),
    }
    logger.log("SUCCESS", "PROFILE_STRUCTURE",
               f"Profiled {df.shape[0]} rows x {df.shape[1]} cols, "
               f"{profile['duplicate_rows']} duplicate rows detected")
    return _clean(profile)


# ------------------------------------------------------------------
# 2) CLEANING OPERATIONS  (pandas: dropna, drop_duplicates, filtering)
# ------------------------------------------------------------------
def cleaning_report(df: pd.DataFrame) -> dict:
    logger.log("INFO", "CLEAN_SCAN", "Running dropna / drop_duplicates simulation")

    rows_with_nulls = df[df.isnull().any(axis=1)]
    after_dropna = df.dropna()
    after_dedupe = df.drop_duplicates()
    after_both = df.dropna().drop_duplicates()

    report = {
        "original_rows": len(df),
        "rows_with_any_null": len(rows_with_nulls),
        "rows_after_dropna": len(after_dropna),
        "rows_after_drop_duplicates": len(after_dedupe),
        "rows_after_full_clean": len(after_both),
        "rows_removed_total": len(df) - len(after_both),
        "sample_null_rows": _clean(rows_with_nulls.head(5).to_dict(orient="records")),
    }
    logger.log("SUCCESS", "CLEAN_SCAN",
               f"{report['rows_removed_total']} rows would be removed by a full clean")
    return _clean(report)


# ------------------------------------------------------------------
# 3) GROUP BY + SORT + FILTER + MERGE  (pandas)
# ------------------------------------------------------------------
def group_summary(df: pd.DataFrame, group_col: str = None, agg_col: str = None) -> dict:
    numeric_cols = df.select_dtypes(include=np.number).columns.tolist()
    categorical_cols = [c for c in df.columns if c not in numeric_cols]

    if group_col is None:
        group_col = categorical_cols[0] if categorical_cols else None
    if agg_col is None and numeric_cols:
        agg_col = numeric_cols[0]

    if group_col is None or agg_col is None:
        logger.log("WARN", "GROUPBY", "Not enough categorical/numeric columns to group by")
        return {"available": False}

    logger.log("INFO", "GROUPBY", f"Grouping by '{group_col}', aggregating '{agg_col}'")

    grouped = (
        df.groupby(group_col)[agg_col]
        .agg(["count", "mean", "median", "std", "min", "max", "sum"])
        .reset_index()
        .sort_values(by="mean", ascending=False)  # pandas: sorting
    )

    # pandas: merge demo -> attach group-level mean back onto a filtered slice of the raw rows
    merged = df.merge(
        grouped[[group_col, "mean"]].rename(columns={"mean": f"{agg_col}_group_mean"}),
        on=group_col,
        how="left",
    )
    # pandas: filtering -> rows performing above their own group average
    above_avg = merged[merged[agg_col] > merged[f"{agg_col}_group_mean"]]

    result = {
        "available": True,
        "group_col": group_col,
        "agg_col": agg_col,
        "grouped_table": _clean(grouped.to_dict(orient="records")),
        "rows_above_group_average": int(len(above_avg)),
        "merged_sample": _clean(merged.head(5).to_dict(orient="records")),
    }
    logger.log("SUCCESS", "GROUPBY",
               f"{len(grouped)} groups computed; {result['rows_above_group_average']} rows exceed their group mean")
    return result


# ------------------------------------------------------------------
# 4) NUMPY STATISTICS  (mean, median, std, percentiles, outliers, math ops)
# ------------------------------------------------------------------
def numeric_statistics(df: pd.DataFrame) -> dict:
    numeric_cols = df.select_dtypes(include=np.number).columns.tolist()
    logger.log("INFO", "NUMPY_STATS", f"Computing NumPy statistics for {len(numeric_cols)} numeric columns")

    stats = {}
    for col in numeric_cols:
        arr = df[col].dropna().to_numpy(dtype=float)  # numpy: array construction
        if arr.size == 0:
            continue

        mean = np.mean(arr)
        median = np.median(arr)
        std = np.std(arr)
        var = np.var(arr)
        p25, p50, p75, p90, p99 = np.percentile(arr, [25, 50, 75, 90, 99])
        minimum, maximum = np.min(arr), np.max(arr)
        rng = np.ptp(arr)          # numpy: range (max - min)
        skew_proxy = float(np.mean(((arr - mean) / std) ** 3)) if std > 0 else 0.0

        # Outlier detection — IQR method
        iqr = p75 - p25
        lower_fence = p25 - 1.5 * iqr
        upper_fence = p75 + 1.5 * iqr
        iqr_outliers = arr[(arr < lower_fence) | (arr > upper_fence)]

        # Outlier detection — Z-score method
        z_scores = (arr - mean) / std if std > 0 else np.zeros_like(arr)
        z_outliers = arr[np.abs(z_scores) > 3]

        stats[col] = {
            "count": int(arr.size),
            "mean": float(mean),
            "median": float(median),
            "std": float(std),
            "variance": float(var),
            "min": float(minimum),
            "max": float(maximum),
            "range": float(rng),
            "percentiles": {"p25": float(p25), "p50": float(p50), "p75": float(p75),
                             "p90": float(p90), "p99": float(p99)},
            "skew_proxy": skew_proxy,
            "iqr_bounds": {"lower": float(lower_fence), "upper": float(upper_fence)},
            "iqr_outlier_count": int(iqr_outliers.size),
            "zscore_outlier_count": int(z_outliers.size),
            "sum": float(np.sum(arr)),
            "cumulative_sum_tail": _clean(np.cumsum(arr)[-5:]),
            "sqrt_mean": float(np.sqrt(np.abs(mean))),
            "log1p_mean": float(np.log1p(np.abs(mean))),
        }

    logger.log("SUCCESS", "NUMPY_STATS", f"Statistics computed for columns: {', '.join(stats.keys())}")
    return _clean(stats)


# ------------------------------------------------------------------
# 5) QUALITY SCORE  — composite index blending everything above
# ------------------------------------------------------------------
def quality_score(structure: dict, cleaning: dict, stats: dict) -> dict:
    total_cells = structure["shape"]["rows"] * max(structure["shape"]["cols"], 1)
    total_nulls = sum(structure["null_counts"].values())
    completeness = 1 - (total_nulls / total_cells if total_cells else 0)

    dup_ratio = structure["duplicate_rows"] / max(structure["shape"]["rows"], 1)
    uniqueness = 1 - dup_ratio

    total_outliers = sum(v["iqr_outlier_count"] for v in stats.values()) if stats else 0
    total_numeric_vals = sum(v["count"] for v in stats.values()) if stats else 1
    outlier_ratio = total_outliers / max(total_numeric_vals, 1)
    consistency = 1 - min(outlier_ratio, 1)

    score = round((0.45 * completeness + 0.30 * uniqueness + 0.25 * consistency) * 100, 1)

    if score >= 90:
        grade, verdict = "A", "Excellent — production ready"
    elif score >= 75:
        grade, verdict = "B", "Good — minor cleanup recommended"
    elif score >= 60:
        grade, verdict = "C", "Fair — needs targeted cleaning"
    else:
        grade, verdict = "D", "Poor — significant remediation required"

    result = {
        "overall_score": score,
        "grade": grade,
        "verdict": verdict,
        "components": {
            "completeness_pct": round(completeness * 100, 2),
            "uniqueness_pct": round(uniqueness * 100, 2),
            "consistency_pct": round(consistency * 100, 2),
        },
    }
    logger.log("SUCCESS", "QUALITY_SCORE", f"Composite quality score: {score} (grade {grade})")
    return result


# ------------------------------------------------------------------
# FULL PIPELINE
# ------------------------------------------------------------------
def run_full_analysis(dataset_id: str, group_col: str = None, agg_col: str = None) -> dict:
    df = get_dataset(dataset_id)
    logger.log("INFO", "PIPELINE_START", f"Running full analysis pipeline on dataset {dataset_id}")

    structure = profile_structure(df)
    cleaning = cleaning_report(df)
    groups = group_summary(df, group_col, agg_col)
    stats = numeric_statistics(df)
    score = quality_score(structure, cleaning, stats)

    result = {
        "dataset_id": dataset_id,
        "source_name": _REGISTRY[dataset_id]["source_name"],
        "structure": structure,
        "cleaning": cleaning,
        "groups": groups,
        "statistics": stats,
        "quality": score,
        "preview": _clean(df.head(10).to_dict(orient="records")),
    }
    logger.log("SUCCESS", "PIPELINE_COMPLETE", f"Full analysis complete for dataset {dataset_id}")
    return result


# ------------------------------------------------------------------
# EXPORTS  (pandas: to_csv / to_excel / json.dump)
# ------------------------------------------------------------------
def export_report(dataset_id: str, analysis: dict, fmt: str) -> str:
    df = get_dataset(dataset_id)
    stamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    fname = f"quality_report_{dataset_id}_{stamp}.{fmt}"
    path = os.path.join(EXPORT_DIR, fname)

    if fmt == "csv":
        summary_rows = []
        for col, s in analysis["statistics"].items():
            summary_rows.append({"column": col, **{k: v for k, v in s.items()
                                                     if not isinstance(v, dict) and not isinstance(v, list)}})
        pd.DataFrame(summary_rows).to_csv(path, index=False)
        logger.log("SUCCESS", "EXPORT_CSV", f"Exported statistics summary to {fname}")

    elif fmt == "xlsx":
        with pd.ExcelWriter(path, engine="openpyxl") as writer:
            df.head(500).to_excel(writer, sheet_name="Raw Data (sample)", index=False)
            pd.DataFrame(analysis["structure"]["describe"]).to_excel(writer, sheet_name="Describe")
            summary_rows = []
            for col, s in analysis["statistics"].items():
                summary_rows.append({"column": col, **{k: v for k, v in s.items()
                                                         if not isinstance(v, dict) and not isinstance(v, list)}})
            pd.DataFrame(summary_rows).to_excel(writer, sheet_name="NumPy Statistics", index=False)
            if analysis["groups"].get("available"):
                pd.DataFrame(analysis["groups"]["grouped_table"]).to_excel(
                    writer, sheet_name="Group Summary", index=False)
        logger.log("SUCCESS", "EXPORT_EXCEL", f"Exported multi-sheet workbook to {fname} via openpyxl")

    elif fmt == "json":
        with open(path, "w") as f:
            json.dump(_clean(analysis), f, indent=2)
        logger.log("SUCCESS", "EXPORT_JSON", f"Exported full analysis JSON to {fname}")

    else:
        logger.log("ERROR", "EXPORT_FAILED", f"Unsupported export format '{fmt}'")
        raise ValueError(f"Unsupported export format: {fmt}")

    return path
