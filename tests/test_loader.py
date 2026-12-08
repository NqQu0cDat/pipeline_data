"""CSV, JSON and workbook loading tests."""

import io
import tomllib
from pathlib import Path

import pandas as pd
import pytest

from src.loader import MAX_FILE_SIZE, MAX_UPLOAD_MB, list_sheets, load_file


def _upload(name, content):
    buffer = io.BytesIO(content)
    buffer.name = name
    return buffer


@pytest.mark.parametrize("delimiter", [",", ";", "\t"])
def test_csv_delimiters_and_leading_zero(delimiter):
    content = f'mã{delimiter}giá\n0012{delimiter}"1,234.50"\n'
    frame = load_file(_upload("sample.CSV", content.encode("utf-8-sig")))
    assert frame.iloc[0].to_dict() == {"mã": "0012", "giá": "1,234.50"}


@pytest.mark.parametrize("encoding", ["latin-1", "utf-16", "utf-32"])
def test_csv_encodings(encoding):
    file = _upload("grocery.csv", "name;price\ncafé;2\n".encode(encoding))
    file.seek(3)
    assert load_file(file).loc[0, "name"] == "café"
    assert file.tell() == 3


def test_single_column_and_raw_missing_tokens():
    frame = load_file(_upload("single.csv", b"city\nHCM\nN/A\n-\n"))
    assert frame["city"].tolist() == ["HCM", "N/A", "-"]


@pytest.mark.parametrize("data", [b"", b"\n \t", b"only_header\n"])
def test_empty_file(data):
    with pytest.raises(ValueError, match="không có"):
        load_file(_upload("empty.csv", data))


def test_size_limit(monkeypatch):
    content = b'[{"x": 1}]'
    monkeypatch.setattr("src.loader.MAX_FILE_SIZE", len(content))
    assert load_file(_upload("exact.json", content)).loc[0, "x"] == 1
    too_large = _upload("too_large.json", content + b" ")
    too_large.seek(3)
    with pytest.raises(ValueError, match="200 MB"):
        load_file(too_large)
    assert too_large.tell() == 3


def test_streamlit_transport_can_fit_the_exact_200_mib_file_limit():
    config = tomllib.loads(Path(".streamlit/config.toml").read_text(encoding="utf-8"))
    assert MAX_UPLOAD_MB == 200
    assert MAX_FILE_SIZE == MAX_UPLOAD_MB * 1024**2
    assert config["server"]["maxUploadSize"] == (MAX_FILE_SIZE + 999_999) // 1_000_000


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig"])
def test_json_preserves_scalar_values_and_missing_fields(encoding):
    content = (
        '[{"ma_don":"00123","số_lượng":2,"active":true},{"ma_don":"00124","số_lượng":null}]'
    )
    file = _upload("orders.JSON", content.encode(encoding))
    file.seek(5)
    frame = load_file(file)
    assert list(frame.columns) == ["ma_don", "số_lượng", "active"]
    assert frame["ma_don"].tolist() == ["00123", "00124"]
    assert frame.loc[0, "số_lượng"] == 2
    assert frame.loc[0, "active"] is True
    assert frame.iloc[1].isna().to_dict() == {"ma_don": False, "số_lượng": True, "active": True}
    assert file.tell() == 5


@pytest.mark.parametrize(
    "content, message",
    [
        (b"[]", "không có dòng dữ liệu"),
        (b"  \n", "không có dòng dữ liệu"),
        (b"[{}]", "không có cột dữ liệu"),
        (b'{"data": [{"id": 1}]}', "mảng các đối tượng phẳng"),
        (b'[{"id": 1}, null]', "số 2 phải là một đối tượng"),
        (b'[{"id": 1}, {"tags": ["a"]}]', "số 2 có trường lồng 'tags'"),
        (b'[{"details": {"x": 1}}]', "số 1 có trường lồng 'details'"),
        (b'[{"x": NaN}]', "NaN không hợp lệ"),
        (b'[\n {"x": }]\n', "dòng 2, cột"),
        (b'[{"x": "\xff"}]', "UTF-8"),
    ],
)
def test_rejects_invalid_json(content, message):
    with pytest.raises(ValueError, match=message):
        load_file(_upload("invalid.json", content))


def test_workbook_sheet_selection():
    buffer = _upload("input.XLSX", b"")
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        pd.DataFrame({"x": [1]}).to_excel(writer, sheet_name="Đầu", index=False)
        pd.DataFrame({"x": [9]}).to_excel(writer, sheet_name="Cuối", index=False)
    assert list_sheets(buffer) == ["Đầu", "Cuối"]
    assert load_file(buffer).loc[0, "x"] == 1
    assert load_file(buffer, sheet_name="Cuối").loc[0, "x"] == 9
    assert not buffer.closed
    with pytest.raises(ValueError, match="trang tính"):
        load_file(buffer, sheet_name="Không có")


def test_unreadable_workbook():
    with pytest.raises(ValueError, match="Không thể đọc"):
        load_file(_upload("broken.xlsx", b"invalid workbook"))


def test_rejects_legacy_excel():
    file = _upload("legacy.xls", b"unsupported workbook")
    with pytest.raises(ValueError, match="Chỉ hỗ trợ tệp JSON, CSV và XLSX"):
        load_file(file)
    with pytest.raises(ValueError, match="Chỉ hỗ trợ tệp JSON, CSV và XLSX"):
        list_sheets(file)
