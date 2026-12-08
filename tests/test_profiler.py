"""Tests for inference and profile metrics."""

import pandas as pd
import pytest

from src.profiler import (
    infer_column_type,
    parse_datetime,
    parse_numeric,
    profile_dataframe,
)


@pytest.mark.parametrize(
    ("values", "kind"),
    [
        (["$99", "1,234.50", "€10"], "numeric"),
        (["12%", "0%", "40.5%"], "numeric"),
        (["2025-01-30", "01/02/2025", "15-Mar-2025"], "datetime"),
        (["TRUE", "false", "Yes"], "boolean"),
        (["007", "012", "040"], "id_like"),
        (["HCM", "Hà Nội", "HCM"], "categorical"),
        (["Câu mô tả số " + str(number) for number in range(200)], "text"),
        ([None, None], "text"),
    ],
)
def test_inference(values, kind):
    assert infer_column_type(pd.Series(values)) == kind


def test_parsers_are_deterministic():
    numeric = parse_numeric(pd.Series(["$1,234.50", "12%", "($3.50)", "2,34", "-"]))
    assert numeric.iloc[:3].tolist() == [1234.5, 0.12, -3.5]
    assert numeric.iloc[3:].isna().all()
    dates = parse_datetime(pd.Series(["04/05/2025", "2025-02-03", "bad"]))
    assert dates.iloc[:2].dt.strftime("%Y-%m-%d").tolist() == ["2025-05-04", "2025-02-03"]
    assert pd.isna(dates.iloc[2])


def test_profile_mixed_types_and_outlier():
    df = pd.DataFrame(
        {
            "amount": ["1", "1", "2", "3", "4", "500", "broken", None],
            "label": ["a", "a", "b", "c", "d", "e", "f", "g"],
        }
    )
    profile = profile_dataframe(df)
    assert profile["duplicate_rows"] == 1
    assert profile["total_missing_pct"] == 6.25
    assert profile["outlier_counts"] == {"amount": 1}
    assert profile["data_quality_score"] == round(
        100 * (1 - (0.4 / 16 + 0.25 / 8 + 0.2 / 6 + 0.15 / 7)),
        2,
    )


def test_empty_profile():
    assert profile_dataframe(pd.DataFrame())["data_quality_score"] == 100
