"""Check the sales mappings, calculations and offline report."""

import pandas as pd
import pytest

from src.report import generate_sales_html_report
from src.sales import SalesMapping, analyze_sales, prepare_sales_rows, suggest_sales_mapping


def test_suggests_aliases_without_picking_ambiguous_dates():
    assert suggest_sales_mapping([" Ngày đơn ", "Mã đơn", "Doanh Thu", "Danh mục"]) == (
        SalesMapping(" Ngày đơn ", "Mã đơn", "Doanh Thu", "Danh mục")
    )
    assert suggest_sales_mapping(["order_date", "Order Date", "order_id"]).order_date is None


def test_aggregates_sales_line_amounts_counts_orders_and_excludes_invalid_rows():
    source = pd.DataFrame(
        {
            "when": [
                "2025-01-01",
                "2025-01-02",
                "2025-01-02",
                None,
                "2025-01-01",
                "2025-01-01",
            ],
            "order": ["001", "001", "002", "003", "-", "004"],
            "price": ["$10.00", "20", "-5", "100", "800", "invalid"],
            "dept": ["A", "A", "B", "A", "A", "B"],
        }
    )
    rows = prepare_sales_rows(source, SalesMapping("when", "order", "price", "dept"))
    assert len(rows) == 3
    assert rows["order_id"].tolist() == ["001", "001", "002"]
    result = analyze_sales(rows)
    assert (result.revenue, result.orders, result.average_order_value) == (25, 2, 12.5)
    assert list(result.figures["sales_timeline"].data[0].y) == [10, 15]
    assert list(result.figures["sales_groups"].data[0].x) == [-5, 30]

    filtered = analyze_sales(rows.loc[rows["group"] == "B"])
    assert (filtered.revenue, filtered.orders) == (-5, 1)
    empty = analyze_sales(rows.iloc[:0])
    assert (empty.orders, empty.average_order_value, empty.figures) == (0, None, {})


def test_incomplete_and_repeated_mapping():
    source = pd.DataFrame({"when": ["2025-01-01"], "order": ["001"]})
    with pytest.raises(ValueError, match="Chọn cột cho Doanh thu"):
        prepare_sales_rows(source, SalesMapping("when", "order"))
    with pytest.raises(ValueError, match="ba cột khác nhau"):
        prepare_sales_rows(source, SalesMapping("when", "order", "order"))


def test_sales_html_is_offline_and_escapes_column_names():
    frame = pd.DataFrame({"<date>": ["2025-01-01"], "order": ["001"], "price": [32]})
    mapping = SalesMapping("<date>", "order", "price")
    analysis = analyze_sales(prepare_sales_rows(frame, mapping))
    assert set(analysis.figures) == {"sales_timeline"}
    html = generate_sales_html_report(analysis, mapping, 0, "<sales>.csv")
    assert "<h1>Báo cáo bán hàng</h1>" in html
    assert "&lt;sales&gt;.csv" in html
    assert "Tóm tắt 60 giây" in html and "Toàn bộ lần chạy" in html
    assert "&lt;date&gt;" in html
    assert "Tổng doanh thu <strong>32.00</strong>" in html
    assert html.count("plotly.js v") == 1
