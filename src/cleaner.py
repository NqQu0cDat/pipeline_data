"""Auditable, composable DataFrame cleaning operations."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Iterable, Literal

import numpy as np
import pandas as pd

from .profiler import (
    BOOLEAN_VALUES,
    EMPTY_TOKENS,
    ColumnType,
    duplicate_mask,
    infer_column_type,
    iqr_bounds,
    parse_datetime,
    parse_numeric,
)

MissingStrategy = Literal["drop_rows", "mean", "median", "mode", "constant", "none"]
OutlierStrategy = Literal["none", "flag", "clip", "remove"]
Log = list[dict[str, Any]]


@dataclass
class CleaningOptions:
    """Configure cleaning steps, typed fill values and per-column aliases."""

    standardize_columns: bool = True
    strip_whitespace: bool = True
    normalize_empty_strings: bool = True
    drop_duplicates: bool = True
    drop_empty_rows_cols: bool = True
    drop_col_missing_threshold: float = 0.9
    convert_types: bool = True
    missing_strategy: dict[ColumnType, MissingStrategy] = field(
        default_factory=lambda: {
            "numeric": "median",
            "categorical": "mode",
            "datetime": "none",
            "text": "constant",
            "boolean": "none",
            "id_like": "none",
        }
    )
    missing_constants: dict[ColumnType, Any] = field(
        default_factory=lambda: {"text": "Unknown"}
    )
    outlier_strategy: OutlierStrategy = "flag"
    standardize_categories: bool = True
    category_aliases: dict[str, dict[str, str]] = field(
        default_factory=lambda: {
            "city": {"hcm": "Ho Chi Minh", "ho chi minh": "Ho Chi Minh"},
            "thanh_pho": {"hcm": "Ho Chi Minh", "ho chi minh": "Ho Chi Minh"},
        }
    )


def _slug(value: Any) -> str:
    normalized = unicodedata.normalize("NFKD", str(value).replace("đ", "d").replace("Đ", "D"))
    text = "".join(char for char in normalized if not unicodedata.combining(char))
    text = re.sub(r"([A-Z])([A-Z][a-z])", r"\1_\2", text)
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", text)
    return re.sub(r"[^a-z0-9]+", "_", text.casefold()).strip("_") or "cot"


def _unique_name(name: str, used: set[str]) -> str:
    candidate = name
    number = 2
    while candidate in used:
        candidate = f"{name}_{number}"
        number += 1
    used.add(candidate)
    return candidate


def standardize_column_names(columns: Iterable[Any]) -> list[str]:
    """Convert labels to unique snake_case names and remove diacritics."""
    used: set[str] = set()
    return [_unique_name(_slug(column), used) for column in columns]


def _entry(step: str, column: Any, action: str, count: int, details: str) -> dict[str, Any]:
    return {
        "step": step,
        "column": str(column) if column is not None else None,
        "action": action,
        "rows_affected": int(count),
        "details": details,
    }


def _rename(df: pd.DataFrame) -> tuple[pd.DataFrame, Log]:
    names = standardize_column_names(df.columns)
    log = [
        _entry("Tên cột", old, "Đổi tên", 0, f"{old} → {new}")
        for old, new in zip(df.columns, names)
        if old != new
    ]
    return df.set_axis(names, axis=1), log


def _changed_cells(before: pd.Series, after: pd.Series) -> int:
    comparable = before.notna() & after.notna()
    different = before[comparable].astype(object).ne(after[comparable].astype(object))
    new_nulls = before.notna() & after.isna()
    return int(different.sum() + new_nulls.sum())


def _normalize_text(
    df: pd.DataFrame,
    *,
    strip: bool,
) -> tuple[pd.DataFrame, Log]:
    result = df.copy(deep=False)
    log = []
    for name, series in df.items():
        if not (
            pd.api.types.is_object_dtype(series)
            or pd.api.types.is_string_dtype(series.dtype)
            or isinstance(series.dtype, pd.CategoricalDtype)
        ):
            continue

        def normalize(value: Any) -> Any:
            if not isinstance(value, str):
                return value
            if strip:
                return " ".join(value.split())
            return pd.NA if value.strip().casefold() in EMPTY_TOKENS else value

        updated = series.map(normalize)
        changed = _changed_cells(series, updated)
        if changed:
            result[name] = updated
            detail = "Thu gọn khoảng trắng" if strip else "Đổi ký hiệu rỗng thành null"
            log.append(
                _entry(
                    "Khoảng trắng" if strip else "Giá trị rỗng", name, detail, changed, detail
                )
            )
    return result, log


def _drop_empty(df: pd.DataFrame, threshold: float) -> tuple[pd.DataFrame, Log]:
    without_empty = df.dropna(how="all")
    count = len(df) - len(without_empty)
    log = [_entry("Dòng và cột rỗng", None, "Xóa dòng", count, "Dòng chỉ chứa null")]
    base = without_empty if len(without_empty) else df
    ratios = base.isna().mean()
    removed = ratios[(ratios > threshold) | (ratios == 1)]
    for name, ratio in removed.items():
        log.append(_entry("Dòng và cột rỗng", name, "Xóa cột", 0, f"{ratio:.1%} ô rỗng"))
    return without_empty.drop(columns=removed.index), log


def _convert(
    df: pd.DataFrame,
    types: dict[Any, ColumnType],
) -> tuple[pd.DataFrame, Log]:
    result = df.copy(deep=False)
    log = []
    for name, inferred in types.items():
        source = df[name]
        if inferred == "numeric":
            parsed = parse_numeric(source)
        elif inferred == "datetime":
            parsed = parse_datetime(source)
        elif inferred == "boolean":
            parsed = source.astype("string").str.strip().str.casefold().map(BOOLEAN_VALUES)
            parsed = parsed.astype("boolean")
        else:
            continue
        invalid = int((source.notna() & parsed.isna()).sum())
        changed = int(source.notna().sum()) if parsed.dtype != source.dtype else invalid
        if changed or parsed.dtype != source.dtype:
            result[name] = parsed
            log.append(
                _entry(
                    "Kiểu dữ liệu",
                    name,
                    "Chuyển kiểu",
                    changed,
                    f"{source.dtype} → {parsed.dtype}. {invalid} giá trị không đọc được",
                )
            )
    return result, log


def _standardize_categories(
    df: pd.DataFrame,
    types: dict[Any, ColumnType],
    aliases: dict[str, dict[str, str]],
) -> tuple[pd.DataFrame, Log]:
    result = df.copy(deep=False)
    log = []
    for name, inferred in types.items():
        configured = {
            key.strip().casefold(): value for key, value in aliases.get(_slug(name), {}).items()
        }
        if inferred not in {"categorical", "text"} or (inferred == "text" and not configured):
            continue
        series = df[name]
        strings = series.map(lambda value: value.strip() if isinstance(value, str) else value)
        keys = strings.map(lambda value: value.casefold() if isinstance(value, str) else value)
        preferred: dict[str, str] = {}
        for spelling in strings.value_counts(sort=True).index:
            if isinstance(spelling, str):
                preferred.setdefault(spelling.casefold(), spelling)

        def canonical(key: Any) -> Any:
            if not isinstance(key, str):
                return key
            return configured.get(key, preferred[key])

        updated = keys.map(canonical)
        changed = _changed_cells(series, updated)
        if changed:
            result[name] = updated
            log.append(
                _entry(
                    "Danh mục",
                    name,
                    "Gộp biến thể",
                    changed,
                    "Chuẩn hóa cách viết và bí danh",
                )
            )
    return result, log


def _fill_value(
    series: pd.Series,
    inferred: ColumnType,
    strategy: MissingStrategy,
    constants: dict[ColumnType, Any],
) -> Any:
    if strategy == "constant":
        value = constants.get(inferred, pd.NA)
        if inferred == "numeric":
            return parse_numeric(pd.Series([value])).iloc[0]
        if inferred == "datetime":
            return parse_datetime(pd.Series([value])).iloc[0]
        if inferred == "boolean":
            return BOOLEAN_VALUES.get(str(value).strip().casefold(), pd.NA)
        return value
    if strategy == "mode":
        counts = series.value_counts()
        return counts.index[0] if len(counts) else pd.NA
    if strategy in {"mean", "median"} and inferred == "numeric":
        parsed = parse_numeric(series).dropna()
        if len(parsed):
            return parsed.mean() if strategy == "mean" else parsed.median()
    return pd.NA


def _handle_missing(
    df: pd.DataFrame,
    types: dict[Any, ColumnType],
    options: CleaningOptions,
) -> tuple[pd.DataFrame, Log]:
    result = df.copy(deep=False)
    log = []
    for name, inferred in types.items():
        strategy = options.missing_strategy.get(inferred, "none")
        series = result[name]
        missing = int(series.isna().sum())
        if not missing or strategy == "none":
            continue
        if strategy == "drop_rows":
            result = result.loc[series.notna()]
            log.append(_entry("Dữ liệu thiếu", name, "Xóa dòng", missing, strategy))
            continue
        value = _fill_value(series, inferred, strategy, options.missing_constants)
        if pd.isna(value):
            log.append(
                _entry("Dữ liệu thiếu", name, "Bỏ qua", 0, f"{strategy}: thiếu giá trị điền")
            )
            continue
        try:
            result[name] = series.fillna(value)
        except (TypeError, ValueError):
            # Integer arrays reject fractional means, and string arrays reject numbers.
            target = "Float64" if pd.api.types.is_numeric_dtype(series) else object
            result[name] = series.astype(target).fillna(value)
        log.append(
            _entry("Dữ liệu thiếu", name, "Điền giá trị", missing, f"{strategy}: {value}")
        )
    return result, log


def _handle_outliers(
    df: pd.DataFrame,
    types: dict[Any, ColumnType],
    strategy: OutlierStrategy,
) -> tuple[pd.DataFrame, Log]:
    result = df.copy(deep=False)
    to_remove = np.zeros(len(df), dtype=bool)
    log = []
    used = set(df.columns)
    for name, inferred in types.items():
        if inferred != "numeric":
            continue
        source = df[name]
        numeric = parse_numeric(source)
        bounds = iqr_bounds(numeric)
        flags = (
            numeric.notna() & ~numeric.between(*bounds) if bounds else numeric.notna() & False
        )
        count = int(flags.sum())
        if strategy == "flag":
            target = _unique_name(f"{name}_is_outlier", used)
            result[target] = flags.astype(bool)
            details = f"Cột cờ: {target}"
        elif strategy == "clip":
            if bounds and count:
                clipped = numeric.astype("Float64").clip(*bounds)
                base = source.astype(
                    "Float64" if pd.api.types.is_numeric_dtype(source) else object
                )
                result[name] = base.mask(flags, clipped)
            details = "Đưa giá trị về biên IQR gần nhất"
        else:
            to_remove |= flags.to_numpy(dtype=bool)
            details = "Đánh dấu dòng cần xóa theo biên IQR"
        if bounds:
            details += f" ({bounds[0]:.4g}, {bounds[1]:.4g})"
        log.append(_entry("Ngoại lệ", name, strategy, count, details))
    if strategy == "remove":
        result = result.iloc[~to_remove]
        log.append(_entry("Ngoại lệ", None, "Xóa dòng", to_remove.sum(), "Hợp của các cờ IQR"))
    return result, log


def _drop_duplicates(df: pd.DataFrame) -> tuple[pd.DataFrame, Log]:
    result = df.loc[~duplicate_mask(df)]
    count = len(df) - len(result)
    return result, [
        _entry("Dòng trùng", None, "Xóa dòng", count, "Giữ dòng xuất hiện đầu tiên")
    ]


def clean_dataframe(
    df: pd.DataFrame,
    options: CleaningOptions,
) -> tuple[pd.DataFrame, Log]:
    """Run configured cleaning steps on a copy and return the full audit log."""
    if not 0 <= options.drop_col_missing_threshold <= 1:
        raise ValueError("Ngưỡng cột thiếu phải nằm trong khoảng 0–100%.")
    if options.outlier_strategy not in {"none", "flag", "clip", "remove"}:
        raise ValueError("Cách xử lý ngoại lệ không hợp lệ.")
    if any(
        value not in {"drop_rows", "mean", "median", "mode", "constant", "none"}
        for value in options.missing_strategy.values()
    ):
        raise ValueError("Cách xử lý dữ liệu thiếu không hợp lệ.")

    result = df.copy(deep=True)
    log: Log = []

    def record(step: str, output: tuple[pd.DataFrame, Log]) -> None:
        nonlocal result
        result, entries = output
        log.extend(entries or [_entry(step, None, "Giữ nguyên", 0, "Không có thay đổi")])

    if options.standardize_columns:
        record("Tên cột", _rename(result))
    if options.strip_whitespace:
        record("Khoảng trắng", _normalize_text(result, strip=True))
    if options.normalize_empty_strings:
        record("Giá trị rỗng", _normalize_text(result, strip=False))
    if options.drop_empty_rows_cols:
        record("Dòng và cột rỗng", _drop_empty(result, options.drop_col_missing_threshold))
    types = {name: infer_column_type(series) for name, series in result.items()}
    if options.convert_types:
        record("Kiểu dữ liệu", _convert(result, types))
    if options.standardize_categories:
        record("Danh mục", _standardize_categories(result, types, options.category_aliases))
    record("Dữ liệu thiếu", _handle_missing(result, types, options))
    if options.outlier_strategy != "none":
        record("Ngoại lệ", _handle_outliers(result, types, options.outlier_strategy))
    if options.drop_duplicates:
        record("Dòng trùng", _drop_duplicates(result))
    return result.reset_index(drop=True), log
