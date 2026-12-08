"""Infer column types and compute summary statistics and data-quality metrics."""

from __future__ import annotations

import re
from typing import Any, Literal

import numpy as np
import pandas as pd
from pandas.api.types import is_bool_dtype, is_datetime64_any_dtype, is_numeric_dtype

ColumnType = Literal["numeric", "categorical", "datetime", "text", "boolean", "id_like"]
EMPTY_TOKENS = frozenset({"", "n/a", "na", "null", "none", "-", "?"})
BOOLEAN_VALUES = {"true": True, "false": False, "yes": True, "no": False}
_CONFIDENCE = 0.8
_NUMERIC_PATTERN = r"^[+-]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$"
_DATE_PATTERN = (
    r"(?i)^(?:\d{4}[-/]\d{1,2}[-/]\d{1,2}|"
    r"\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|"
    r"\d{1,2}[ -][a-z]{3,9}[ -]\d{2,4}|"
    r"[a-z]{3,9} \d{1,2},? \d{4})(?:[T ].*)?$"
)
_ID_NAME = re.compile(r"(?:^|[\W_])(?:id|uuid|guid)(?:$|[\W_])", re.I)


def _text(series: pd.Series) -> pd.Series:
    return series.astype("string").str.strip()


def _usable(series: pd.Series) -> pd.Series:
    present = series.dropna()
    return present[~_text(present).str.casefold().isin(EMPTY_TOKENS)]


def parse_numeric(series: pd.Series) -> pd.Series:
    """Parse conventional decimal, thousands, currency and percent formats."""
    if is_numeric_dtype(series) and not is_bool_dtype(series):
        return pd.to_numeric(series, errors="coerce").replace([np.inf, -np.inf], np.nan)
    values = _text(series).str.lower()
    percentages = values.str.endswith("%", na=False)
    values = (
        values.str.replace(r"%$", "", regex=True)
        .str.replace(r"^\((.+)\)$", r"-\1", regex=True)
        .str.replace(r"(?:usd|vnd|eur|gbp)$|^(?:usd|vnd|eur|gbp)|[$€£₫¥]", "", regex=True)
        .str.strip()
    )
    valid = values.str.fullmatch(_NUMERIC_PATTERN, na=False)
    result = pd.to_numeric(values.where(valid).str.replace(",", ""), errors="coerce")
    if percentages.any():
        result = result.astype("Float64")
        result = result.where(~percentages, result / 100)
    return result.replace([np.inf, -np.inf], np.nan)


def parse_datetime(series: pd.Series) -> pd.Series:
    """Parse ISO dates first and day-first ambiguous dates, normalized to UTC."""
    if is_datetime64_any_dtype(series):
        return pd.to_datetime(series, errors="coerce", utc=True).dt.tz_localize(None)
    values = _text(series)
    candidates = values.where(values.str.match(_DATE_PATTERN, na=False))
    iso = candidates.str.match(r"^\d{4}[-/]", na=False)
    parsed_iso = pd.to_datetime(
        candidates.where(iso), format="mixed", errors="coerce", utc=True
    )
    parsed_other = pd.to_datetime(
        candidates.where(~iso),
        format="mixed",
        dayfirst=True,
        errors="coerce",
        utc=True,
    )
    return parsed_iso.fillna(parsed_other).dt.tz_localize(None)


def iqr_bounds(series: pd.Series) -> tuple[float, float] | None:
    """Return 1.5-IQR fences for columns with at least four finite observations."""
    values = series.dropna()
    if len(values) < 4:
        return None
    q1, q3 = values.quantile([0.25, 0.75])
    width = q3 - q1
    if not np.isfinite(width):
        return None
    return float(q1 - 1.5 * width), float(q3 + 1.5 * width)


def infer_column_type(series: pd.Series) -> ColumnType:
    """Infer an analytical type while protecting identifiers and leading zeros."""
    if _ID_NAME.search(str(series.name)):
        return "id_like"
    if is_bool_dtype(series):
        return "boolean"
    if is_datetime64_any_dtype(series):
        return "datetime"
    if is_numeric_dtype(series):
        return "numeric"

    values = _usable(series)
    if values.empty:
        return "text"
    sample = values.iloc[:1000]
    strings = _text(sample)
    distinct = strings.nunique()
    if strings.str.casefold().isin(BOOLEAN_VALUES).mean() >= _CONFIDENCE:
        return "boolean"
    if strings.str.fullmatch(r"0\d+", na=False).any() and (
        strings.str.fullmatch(r"\d+", na=False).mean() >= _CONFIDENCE
    ):
        return "id_like"
    if parse_numeric(sample).notna().mean() >= _CONFIDENCE:
        return "numeric"
    if parse_datetime(sample).notna().mean() >= _CONFIDENCE:
        return "datetime"
    if strings.str.fullmatch(r"[A-Za-z]+[-_]?\d+", na=False).mean() >= 0.9 and (
        len(sample) >= 4 and distinct / len(sample) >= 0.9
    ):
        return "id_like"
    if distinct <= 50 and (len(sample) < 10 or distinct / len(sample) <= 0.5):
        return "categorical"
    return "text"


def _safe_stat(value: Any) -> float | None:
    return float(value) if pd.notna(value) and np.isfinite(value) else None


def duplicate_mask(df: pd.DataFrame) -> pd.Series:
    """Mark duplicate rows, treating all null representations as equivalent."""
    if not len(df.columns):
        return pd.Series(False, index=df.index, dtype=bool)
    if len(df.columns) == 1:
        column = df.iloc[:, 0]
        return column.mask(column.isna(), np.nan).duplicated()
    return df.duplicated()


def profile_dataframe(df: pd.DataFrame) -> dict[str, Any]:
    """Profile a frame and score it using four weighted ratios.

    Score is 100 × max(0, 1 − (0.40 × missing cells / cells
    + 0.25 × duplicate rows / rows + 0.20 × outliers / parsed numeric
    observations + 0.15 × incompatible cells / usable typed observations)).
    Zero denominators contribute zero. Missing counts use actual null values.
    Outliers use the 1.5-IQR fences, including for parseable numeric strings.
    """
    n_rows, n_cols = df.shape
    duplicates = int(duplicate_mask(df).sum())
    missing_cells = outliers = numeric_cells = incompatible = typed_cells = 0
    columns = []
    stats = {}
    outlier_counts = {}
    for name, series in df.items():
        inferred = infer_column_type(series)
        missing = int(series.isna().sum())
        missing_cells += missing
        values = _usable(series)
        columns.append(
            {
                "column": name,
                "dtype": str(series.dtype),
                "inferred_type": inferred,
                "missing_count": missing,
                "missing_pct": 100 * missing / n_rows if n_rows else 0.0,
                "n_unique": int(series.nunique()),
                "sample_values": [str(value) for value in series.dropna().unique()[:5]],
            }
        )
        if inferred == "numeric":
            parsed = parse_numeric(values).dropna()
            numeric_cells += len(parsed)
            bounds = iqr_bounds(parsed)
            count = int((~parsed.between(*bounds)).sum()) if bounds is not None else 0
            outliers += count
            outlier_counts[name] = count
            stats[name] = {
                stat: _safe_stat(getattr(parsed, stat)())
                for stat in ("mean", "median", "std", "min", "max", "skew")
            }
            invalid = len(values) - len(parsed)
        elif inferred == "datetime":
            invalid = int(parse_datetime(values).isna().sum())
        elif inferred == "boolean":
            invalid = int((~_text(values).str.casefold().isin(BOOLEAN_VALUES)).sum())
        else:
            continue
        typed_cells += len(values)
        incompatible += invalid

    missing_ratio = missing_cells / (n_rows * n_cols) if n_rows and n_cols else 0.0
    penalties = (
        0.40 * missing_ratio
        + 0.25 * (duplicates / n_rows if n_rows else 0)
        + 0.20 * (outliers / numeric_cells if numeric_cells else 0)
        + 0.15 * (incompatible / typed_cells if typed_cells else 0)
    )
    return {
        "n_rows": n_rows,
        "n_cols": n_cols,
        "memory_mb": float(df.memory_usage(deep=True).sum() / 1024**2),
        "duplicate_rows": duplicates,
        "total_missing_pct": 100 * missing_ratio,
        "columns": columns,
        "numeric_stats": stats,
        "outlier_counts": outlier_counts,
        "data_quality_score": round(100 * max(0, 1 - penalties), 2),
    }
