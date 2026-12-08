"""Read local CSV, JSON and XLSX files while preserving raw values for profiling."""

from __future__ import annotations

import codecs
import csv
import io
import json
import warnings
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import BinaryIO, NoReturn

import chardet
import pandas as pd

MAX_UPLOAD_MB = 200
MAX_FILE_SIZE = MAX_UPLOAD_MB * 1024**2
SUPPORTED_FILE_TYPES = ("json", "csv", "xlsx")
FileSource = str | Path | BinaryIO


@contextmanager
def _open_source(source: FileSource) -> Iterator[tuple[BinaryIO, str]]:
    with ExitStack() as stack:
        try:
            if isinstance(source, (str, Path)):
                path = Path(source)
                file = stack.enter_context(path.open("rb"))
                name = path.name
            else:
                file = source
                name = getattr(file, "name", "data.csv")
            position = file.tell()
            stack.callback(file.seek, position)
            size = file.seek(0, io.SEEK_END)
            file.seek(0)
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            raise ValueError("Không thể đọc tệp đã chọn.") from exc

        if size > MAX_FILE_SIZE:
            raise ValueError(f"Tệp vượt quá giới hạn {MAX_UPLOAD_MB} MB.")
        if not size:
            raise ValueError("Tệp không có dữ liệu.")
        suffix = Path(name).suffix.lower()
        if suffix.removeprefix(".") not in SUPPORTED_FILE_TYPES:
            raise ValueError("Chỉ hỗ trợ tệp JSON, CSV và XLSX.")
        yield file, suffix


def _decode_csv(data: bytes) -> str:
    if data.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
        return data.decode("utf-32")
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        detected = chardet.detect(data[:65536]).get("encoding")
        if not detected:
            raise ValueError("Không xác định được bảng mã CSV.")
        return data.decode(detected)


def _read_csv(data: bytes) -> pd.DataFrame:
    content = _decode_csv(data)
    if not content or content.isspace():
        raise pd.errors.EmptyDataError("Tệp CSV không có dữ liệu.")
    if "\x00" in content:
        raise ValueError("Tệp CSV chứa ký tự nhị phân không hợp lệ.")
    try:
        delimiter = csv.Sniffer().sniff(content[:16384], delimiters=",;\t").delimiter
    except csv.Error:
        # A quoted comma inside a numeric value must not count as a separator.
        header = next((line for line in io.StringIO(content) if line.strip()), "")
        delimiter = max(",;\t", key=lambda sep: len(next(csv.reader([header], delimiter=sep))))

    with warnings.catch_warnings():
        # Pandas can otherwise warn and truncate fields when data is wider than the header.
        warnings.simplefilter("error", pd.errors.ParserWarning)
        return pd.read_csv(
            io.StringIO(content),
            sep=delimiter,
            dtype=str,
            keep_default_na=False,
            na_values=[""],
            index_col=False,
        )


def _reject_json_constant(value: str) -> NoReturn:
    raise ValueError(f"Giá trị {value} không hợp lệ trong JSON.")


def _read_json(data: bytes) -> pd.DataFrame:
    try:
        content = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("Tệp JSON phải dùng mã hóa UTF-8.") from exc
    if not content or content.isspace():
        raise ValueError("Tệp JSON không có dòng dữ liệu.")
    try:
        records = json.loads(content, parse_constant=_reject_json_constant)
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON sai cú pháp ở dòng {exc.lineno}, cột {exc.colno}.") from exc
    except RecursionError as exc:
        raise ValueError("JSON lồng quá sâu. Hãy dùng mảng các đối tượng phẳng.") from exc
    if not isinstance(records, list):
        raise ValueError("JSON phải là một mảng các đối tượng phẳng.")
    if not records:
        raise ValueError("Tệp JSON không có dòng dữ liệu.")
    for index, record in enumerate(records, start=1):
        if not isinstance(record, dict):
            raise ValueError(f"Bản ghi JSON số {index} phải là một đối tượng.")
        for key, value in record.items():
            if isinstance(value, (dict, list)):
                raise ValueError(f"Bản ghi JSON số {index} có trường lồng {key!r}.")
    # Preserve JSON scalar values even when other records omit the column.
    frame = pd.DataFrame(records, dtype=object)
    if frame.empty:
        raise ValueError("Tệp JSON không có cột dữ liệu.")
    return frame


def load_file(uploaded_file: FileSource, sheet_name: str | None = None) -> pd.DataFrame:
    """Load CSV, a flat JSON record array, or an XLSX sheet with Vietnamese errors."""
    with _open_source(uploaded_file) as (file, suffix):
        if suffix == ".json":
            return _read_json(file.read())
        try:
            if suffix == ".csv":
                frame = _read_csv(file.read())
            else:
                frame = pd.read_excel(
                    file,
                    sheet_name=0 if sheet_name is None else sheet_name,
                    engine="openpyxl",
                    dtype=object,
                    keep_default_na=False,
                    na_values=[""],
                )
        except pd.errors.EmptyDataError as exc:
            raise ValueError("Tệp không có dữ liệu.") from exc
        except Exception as exc:
            raise ValueError(
                "Không thể đọc tệp. Hãy kiểm tra định dạng hoặc tên trang tính."
            ) from exc
    if frame.empty:
        raise ValueError("Tệp hoặc trang tính không có dòng dữ liệu.")
    return frame


def list_sheets(uploaded_file: FileSource) -> list[str]:
    """Return XLSX sheet names without loading their data."""
    with _open_source(uploaded_file) as (file, suffix):
        if suffix != ".xlsx":
            raise ValueError("Chỉ tệp XLSX mới có trang tính.")
        try:
            with pd.ExcelFile(file, engine="openpyxl") as workbook:
                return workbook.sheet_names
        except Exception as exc:
            raise ValueError("Không thể đọc danh sách trang tính Excel.") from exc
