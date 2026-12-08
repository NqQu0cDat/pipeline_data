"""Persist completed cleaning runs and their metadata in local DuckDB."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from uuid import uuid4

import duckdb
import pandas as pd

DB_PATH = Path("data/pipeline.db")
_LOCK = Lock()
_RUN_COLUMNS = [
    "run_id",
    "upload_time",
    "original_filename",
    "table_name",
    "rows_before",
    "rows_after",
    "quality_score",
    "columns_after",
]


@dataclass(frozen=True)
class RunMetadata:
    """Summarize the input and quality score for a completed run."""

    original_filename: str
    rows_before: int
    quality_score: float


def save_clean_data(
    df: pd.DataFrame,
    name: str,
    metadata: RunMetadata,
    *,
    db_path: Path | None = None,
) -> str:
    """Save a uniquely named dataset and its metadata atomically, returning the run ID."""
    path = db_path if db_path is not None else DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    run_id = uuid4().hex
    slug = re.sub(r"[^a-z0-9]+", "_", name.casefold()).strip("_")[:50] or "dataset"
    table_name = f"run_{slug}_{run_id}"
    # DuckDB requires at least one column. Preserve row count for zero-column runs.
    source = df if len(df.columns) else pd.DataFrame({"__pipeline_row__": range(len(df))})
    # DuckDB infers one SQL type per column and matches column names case-insensitively.
    source = source.copy(deep=False)
    names = []
    used: set[str] = set()
    for column in source.columns:
        label = str(column).replace("\x00", "_") or "cot"
        candidate = label
        number = 2
        while candidate.casefold() in used:
            candidate = f"{label}_{number}"
            number += 1
        names.append(candidate)
        used.add(candidate.casefold())
    source.columns = names
    for column, series in source.items():
        if pd.api.types.is_object_dtype(series) and pd.api.types.infer_dtype(
            series,
            skipna=True,
        ).startswith("mixed"):
            source[column] = series.astype("string")

    with _LOCK, duckdb.connect(str(path)) as conn:
        conn.register("pipeline_source", source)
        conn.execute("BEGIN")
        try:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS pipeline_runs (
                    run_id VARCHAR PRIMARY KEY, upload_time TIMESTAMPTZ NOT NULL,
                    original_filename VARCHAR NOT NULL, table_name VARCHAR NOT NULL,
                    rows_before BIGINT NOT NULL, rows_after BIGINT NOT NULL,
                    quality_score DOUBLE NOT NULL, columns_after BIGINT NOT NULL
                )
            """)
            conn.execute(f'CREATE TABLE "{table_name}" AS SELECT * FROM pipeline_source')
            conn.execute(
                "INSERT INTO pipeline_runs VALUES (?, current_timestamp, ?, ?, ?, ?, ?, ?)",
                [
                    run_id,
                    metadata.original_filename,
                    table_name,
                    metadata.rows_before,
                    len(df),
                    metadata.quality_score,
                    len(df.columns),
                ],
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    return run_id


def list_runs(*, db_path: Path | None = None) -> pd.DataFrame:
    """Return stored runs newest first, or an empty table before the first run."""
    path = db_path if db_path is not None else DB_PATH
    with _LOCK:
        if not path.exists():
            return pd.DataFrame(columns=_RUN_COLUMNS)
        with duckdb.connect(str(path), read_only=True) as conn:
            tables = conn.execute("SELECT table_name FROM information_schema.tables").fetchall()
            if ("pipeline_runs",) not in tables:
                return pd.DataFrame(columns=_RUN_COLUMNS)
            return conn.execute(
                "SELECT * FROM pipeline_runs ORDER BY upload_time DESC, run_id DESC",
            ).fetchdf()
