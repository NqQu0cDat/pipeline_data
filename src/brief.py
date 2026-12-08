"""Build short, deterministic summaries for the workspace and HTML reports."""

from .sales import SalesAnalysis

Brief = tuple[str, list[str]]


def quality_brief(before: dict, after: dict) -> Brief:
    """Describe the full run's quality change and the remaining missing values."""
    rows = before["n_rows"], after["n_rows"]
    details = [f"Số dòng trước và sau làm sạch: {rows[0]:,} → {rows[1]:,}."]
    if not after["n_rows"] or not after["n_cols"]:
        return "Không còn dữ liệu dạng bảng sau làm sạch.", details
    delta = round(after["data_quality_score"] - before["data_quality_score"], 2)
    change = f"{'tăng' if delta > 0 else 'giảm'} {abs(delta):.2f} điểm" if delta else "không đổi"
    highest = max(after["columns"], key=lambda column: column["missing_pct"], default=None)
    if highest and highest["missing_pct"] > 0:
        details.append(f"Cột {highest['column']} còn thiếu nhiều nhất: {highest['missing_pct']:.2f}%.")
    else:
        details.append("Dữ liệu sau làm sạch không còn ô thiếu.")
    return f"Điểm chất lượng {change} so với dữ liệu gốc.", details


def sales_brief(analysis: SalesAnalysis, excluded: int) -> Brief:
    """Describe sales totals, highlights and any full-run data exclusions."""
    details = []
    for key in ("sales_timeline", "sales_groups"):
        figure = analysis.figures.get(key)
        if figure is not None and figure.layout.meta.get("summary"):
            details.append(figure.layout.meta["summary"])
    if excluded:
        details.append(f"{excluded:,} dòng bị loại trong toàn bộ lần chạy vì thiếu ngày, mã đơn hoặc doanh thu hợp lệ.")
    headline = f"{analysis.orders:,} đơn hàng, doanh thu {analysis.revenue:,.2f} theo đơn vị tiền của nguồn."
    return headline, details
