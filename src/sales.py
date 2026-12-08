"""Column mapping, KPIs and charts for the sales analysis template."""

from __future__ import annotations

from collections.abc import Hashable, Iterable
from dataclasses import dataclass

import pandas as pd
import plotly.graph_objects as go

from .charts import style_figure, sum_over_time_figure
from .cleaner import standardize_column_names
from .profiler import EMPTY_TOKENS, parse_datetime, parse_numeric

_ALIASES = {
    "order_date": ("order_date", "ngay_don", "ngay_dat_hang", "sale_date", "sales_date"),
    "order_id": ("order_id", "ma_don", "ma_don_hang", "order_number"),
    "revenue": ("total_amount", "doanh_thu", "revenue", "sales_amount", "thanh_tien"),
    "group": ("category", "danh_muc", "product", "san_pham"),
}
SALES_FIELDS = {
    "order_date": "Ngày đơn",
    "order_id": "Mã đơn",
    "revenue": "Doanh thu",
    "group": "Cột phân nhóm (tùy chọn)",
}


@dataclass(frozen=True)
class SalesMapping:
    """Map columns in the cleaned dataset to sales fields."""

    order_date: Hashable | None = None
    order_id: Hashable | None = None
    revenue: Hashable | None = None
    group: Hashable | None = None


@dataclass(frozen=True)
class SalesAnalysis:
    """Calculated sales metrics and charts for a slice of valid sales rows."""

    revenue: float
    orders: int
    figures: dict[str, go.Figure]

    @property
    def average_order_value(self) -> float | None:
        """Return revenue per distinct order when there are orders."""
        return self.revenue / self.orders if self.orders else None

    def cards(self) -> tuple[tuple[str, str], ...]:
        """Format metrics consistently in Streamlit and HTML."""
        average = self.average_order_value
        return (
            ("Tổng doanh thu", f"{self.revenue:,.2f}"),
            ("Số đơn hàng", f"{self.orders:,}"),
            ("Giá trị đơn trung bình", f"{average:,.2f}" if average is not None else "—"),
        )


def suggest_sales_mapping(columns: Iterable[Hashable]) -> SalesMapping:
    """Suggest known column aliases while leaving ambiguous mappings unset."""
    by_name: dict[str, list[Hashable]] = {}
    for column in columns:
        normalized = standardize_column_names([column])[0]
        by_name.setdefault(normalized, []).append(column)
    match = {}
    for field, aliases in _ALIASES.items():
        for alias in aliases:
            candidates = by_name.get(alias, [])
            if candidates:
                if len(candidates) == 1:
                    match[field] = candidates[0]
                break
    return SalesMapping(**match)


def _labels(values: pd.Series) -> pd.Series:
    labels = values.astype("string").str.strip()
    return labels.mask(labels.str.casefold().isin(EMPTY_TOKENS))


def prepare_sales_rows(frame: pd.DataFrame, mapping: SalesMapping) -> pd.DataFrame:
    """Parse mapped columns and keep rows with a date, order ID and finite amount."""
    required = ("order_date", "order_id", "revenue")
    columns = [getattr(mapping, field) for field in required]
    missing = [
        SALES_FIELDS[field]
        for field, column in zip(required, columns)
        if column is None or column not in frame.columns
    ]
    if missing:
        raise ValueError(f"Chọn cột cho {', '.join(missing)} để dùng mẫu Bán hàng.")
    if len(set(columns)) != len(columns):
        raise ValueError("Chọn ba cột khác nhau cho ngày đơn, mã đơn và doanh thu.")
    if mapping.group is not None and mapping.group not in frame.columns:
        raise ValueError("Cột phân nhóm không còn trong dữ liệu đã làm sạch.")

    rows = pd.DataFrame(
        {
            "order_date": parse_datetime(frame[mapping.order_date]),
            "order_id": _labels(frame[mapping.order_id]),
            "revenue": parse_numeric(frame[mapping.revenue]).astype(float),
        }
    )
    valid = rows.notna().all(axis=1)
    rows = rows.loc[valid]
    if mapping.group is not None:
        rows["group"] = _labels(frame.loc[valid, mapping.group]).fillna("Chưa phân loại")
    return rows


def analyze_sales(rows: pd.DataFrame) -> SalesAnalysis:
    """Sum signed line revenue, count distinct orders, and build sales charts."""
    figures = {}
    timeline = sum_over_time_figure(
        rows["order_date"], rows["revenue"], "Ngày đơn", "doanh thu"
    )
    if timeline is not None:
        figures["sales_timeline"] = timeline
    if "group" in rows and not rows.empty:
        by_group = rows.groupby("group")["revenue"].sum()
        top = by_group.nlargest(10).iloc[::-1]
        figure = go.Figure(go.Bar(
            x=top.to_numpy(), y=top.index, orientation="h",
            text=top.to_numpy(), texttemplate="%{text:,.2f}", textposition="auto",
            hovertemplate="%{y}<br>Doanh thu: %{x:,.2f}<extra></extra>",
        ))
        leader = top.index[-1]
        figures["sales_groups"] = style_figure(
            figure, "Nhóm có doanh thu cao nhất", "Doanh thu", "Nhóm",
            f"Nhóm dẫn đầu là {leader}, với doanh thu {top.iloc[-1]:,.2f} theo đơn vị của nguồn.",
        )
        figure.update_xaxes(showgrid=True, zeroline=True)
        figure.update_yaxes(showgrid=False)
    return SalesAnalysis(float(rows["revenue"].sum()), int(rows["order_id"].nunique()), figures)
