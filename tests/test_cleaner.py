"""Tests for each independent cleaning behavior and the audit log."""

import pandas as pd
import pytest

from src.cleaner import CleaningOptions, clean_dataframe, standardize_column_names


def _options(**overrides):
    options = {
        "drop_empty_rows_cols": False,
        "drop_duplicates": False,
        "missing_strategy": {},
        "outlier_strategy": "none",
    }
    return CleaningOptions(**(options | overrides))


def test_standardize_vietnamese_and_duplicate_labels():
    assert standardize_column_names([" Địa Chỉ ", "Dia Chi", "Số Đơn", " ", "orderID"]) == [
        "dia_chi",
        "dia_chi_2",
        "so_don",
        "cot",
        "order_id",
    ]


def test_cleaning_logs_and_does_not_mutate_input():
    df = pd.DataFrame({" Thành phố ": [" HCM ", "Hcm", "Ho Chi Minh", "-", None]})
    original = df.copy(deep=True)
    result, log = clean_dataframe(df, _options(drop_duplicates=True))
    assert result["thanh_pho"].dropna().tolist() == ["Ho Chi Minh"]
    assert len(result) == 2
    assert {entry["step"] for entry in log} >= {
        "Tên cột",
        "Khoảng trắng",
        "Giá trị rỗng",
        "Danh mục",
        "Dòng trùng",
    }
    assert all(
        set(entry) == {"step", "column", "action", "rows_affected", "details"} for entry in log
    )
    pd.testing.assert_frame_equal(df, original)


def test_case_variants_use_most_frequent_spelling():
    df = pd.DataFrame({"country": ["VN", "vn", "vn", " Pháp "]})
    result, _ = clean_dataframe(df, _options())
    assert result["country"].tolist() == ["vn", "vn", "vn", "Pháp"]


def test_normalizes_categorical_dtype():
    df = pd.DataFrame({"district": pd.Categorical(["  Tây Hồ ", "Tây Hồ", None])})
    result, _ = clean_dataframe(df, _options())
    assert result["district"].dropna().tolist() == ["Tây Hồ", "Tây Hồ"]


@pytest.mark.parametrize(
    ("strategy", "expected"),
    [
        ("mean", 5.0),
        ("median", 3),
        ("mode", 1),
        ("constant", 20),
        ("none", None),
    ],
)
def test_missing_value_fill(strategy, expected):
    df = pd.DataFrame({"amount": [1, 1, 5, 13, None]})
    result, _ = clean_dataframe(
        df,
        _options(
            missing_strategy={"numeric": strategy},
            missing_constants={"numeric": 20},
        ),
    )
    last = result.loc[4, "amount"]
    assert pd.isna(last) if expected is None else last == expected


def test_missing_drop_rows():
    df = pd.DataFrame({"amount": [1, None, 2], "label": ["a", "b", "c"]})
    result, log = clean_dataframe(df, _options(missing_strategy={"numeric": "drop_rows"}))
    assert result["label"].tolist() == ["a", "c"]
    assert any(
        entry["step"] == "Dữ liệu thiếu" and entry["rows_affected"] == 1 for entry in log
    )


def test_drop_empty_records_and_columns():
    df = pd.DataFrame({"label": ["a", None, "b"], "empty": [None] * 3})
    result, _ = clean_dataframe(df, _options(drop_empty_rows_cols=True))
    assert result.to_dict("list") == {"label": ["a", "b"]}


@pytest.mark.parametrize("strategy", ["flag", "clip", "remove"])
def test_outlier_strategies(strategy):
    df = pd.DataFrame({"amount": [1, 2, 3, 4, 5, 1000]})
    result, log = clean_dataframe(df, _options(outlier_strategy=strategy))
    if strategy == "flag":
        assert result["amount_is_outlier"].tolist() == [False] * 5 + [True]
    elif strategy == "clip":
        assert result["amount"].iloc[-1] == 8.5
    else:
        assert len(result) == 5
    assert any(entry["step"] == "Ngoại lệ" and entry["rows_affected"] == 1 for entry in log)


def test_converts_values_and_preserves_id_format():
    df = pd.DataFrame(
        {
            "order_id": ["001", "002"],
            "discount": ["12%", "20%"],
            "date": ["2025-02-03", "01/03/2025"],
            "paid": ["yes", "false"],
        }
    )
    result, _ = clean_dataframe(df, _options())
    assert result["order_id"].tolist() == ["001", "002"]
    assert result["discount"].tolist() == [0.12, 0.20]
    assert result["date"].dt.month.tolist() == [2, 3]
    assert result["paid"].tolist() == [True, False]
