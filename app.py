"""Vietnamese Streamlit interface for the local Auto Data Pipeline."""

from __future__ import annotations

import io
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from streamlit.delta_generator import DeltaGenerator

from src.brief import Brief, quality_brief, sales_brief
from src.charts import build_dashboard_figures, chart_data, chart_template
from src.cleaner import CleaningOptions, clean_dataframe, standardize_column_names
from src.loader import MAX_UPLOAD_MB, SUPPORTED_FILE_TYPES, list_sheets, load_file
from src.profiler import parse_datetime, profile_dataframe
from src.report import generate_html_report, generate_sales_html_report
from src.sales import (
    SALES_FIELDS,
    SalesAnalysis,
    SalesMapping,
    analyze_sales,
    prepare_sales_rows,
    suggest_sales_mapping,
)
from src.storage import RunMetadata, list_runs, save_clean_data

_LOG = logging.getLogger(__name__)
_SAMPLE = Path("sample_data/messy_sales.csv")
_STYLE = Path(__file__).with_name("assets") / "workspace.css"
_PAGES = {
    "data": "Dữ liệu gốc",
    "clean": "Làm sạch",
    "dashboard": "Dashboard",
    "reports": "Báo cáo & tải về",
    "history": "Lịch sử",
}
_NAV_KEY = "workspace_page"
_ANALYSIS_TEMPLATES = {"quality": "Chất lượng dữ liệu", "sales": "Bán hàng"}
_CLEAN_TOGGLES = {
    "standardize_columns": "Chuẩn hóa tên cột",
    "strip_whitespace": "Bỏ khoảng trắng thừa",
    "normalize_empty_strings": "Chuẩn hóa ký hiệu rỗng",
    "drop_duplicates": "Xóa dòng trùng",
    "drop_empty_rows_cols": "Xóa dòng và cột rỗng",
    "convert_types": "Tự động chuyển kiểu",
    "standardize_categories": "Gộp các cách viết khác nhau của cùng danh mục",
}
_LOG_COLUMNS = {
    "step": "Bước",
    "column": "Cột",
    "action": "Hành động",
    "rows_affected": "Số dòng bị tác động",
    "details": "Chi tiết",
}
_TYPE_LABELS = {
    "numeric": "Số",
    "categorical": "Danh mục",
    "datetime": "Ngày giờ",
    "text": "Văn bản",
    "boolean": "Đúng/sai",
    "id_like": "Mã định danh",
}
_STRATEGIES = {
    "none": "Giữ nguyên",
    "drop_rows": "Xóa dòng thiếu",
    "mean": "Trung bình",
    "median": "Trung vị",
    "mode": "Giá trị phổ biến nhất",
    "constant": "Giá trị cố định",
}
_OUTLIERS = {
    "none": "Giữ nguyên",
    "flag": "Đánh dấu giá trị ngoại lệ",
    "clip": "Đưa giá trị ngoại lệ về ngưỡng",
    "remove": "Xóa dòng có ngoại lệ",
}


@dataclass(frozen=True)
class _Source:
    raw: pd.DataFrame
    profile: dict
    filename: str
    size: int
    sheet: str | None
    demo: bool


def _options() -> CleaningOptions:
    previous = st.session_state.get("cleaning_options", CleaningOptions())
    with st.expander("Quy tắc làm sạch", expanded=True):
        options = CleaningOptions(
            **{
                attr: st.checkbox(label, value=getattr(previous, attr), key=f"clean_{attr}")
                for attr, label in _CLEAN_TOGGLES.items()
            },
            drop_col_missing_threshold=previous.drop_col_missing_threshold,
            missing_constants=previous.missing_constants.copy(),
        )
        if options.drop_empty_rows_cols:
            options.drop_col_missing_threshold = (
                st.slider(
                    "Ngưỡng thiếu để xóa cột (%)",
                    0,
                    100,
                    round(previous.drop_col_missing_threshold * 100),
                    key="clean_missing_threshold",
                )
                / 100
            )
        options.outlier_strategy = st.selectbox(
            "Xử lý giá trị ngoại lệ",
            list(_OUTLIERS),
            index=list(_OUTLIERS).index(previous.outlier_strategy),
            format_func=_OUTLIERS.get,
            key="clean_outlier_strategy",
            help="Ngưỡng ngoại lệ được tính bằng khoảng tứ phân vị (IQR).",
        )
    with st.expander("Cách điền dữ liệu thiếu"):
        for inferred, label in _TYPE_LABELS.items():
            allowed = list(_STRATEGIES)
            if inferred != "numeric":
                allowed = [value for value in allowed if value not in {"mean", "median"}]
            strategy = st.selectbox(
                label,
                allowed,
                index=allowed.index(previous.missing_strategy[inferred]),
                format_func=_STRATEGIES.get,
                key=f"missing_{inferred}",
            )
            options.missing_strategy[inferred] = strategy
            if strategy == "constant":
                prompt = f"Giá trị điền cho {label.lower()}"
                key = f"clean_constant_{inferred}"
                prior = previous.missing_constants.get(inferred)
                if inferred == "numeric":
                    value = st.number_input(prompt, value=float(prior or 0), key=key)
                elif inferred == "boolean":
                    value = st.selectbox(
                        prompt,
                        [True, False],
                        index=int(prior is False),
                        format_func=lambda item: "Đúng" if item else "Sai",
                        key=key,
                    )
                elif inferred == "datetime":
                    selected = st.date_input(
                        prompt,
                        value=date.fromisoformat(prior) if prior else None,
                        key=key,
                    )
                    value = selected.isoformat() if selected else None
                else:
                    value = st.text_input(prompt, value=prior or "", key=key)
                options.missing_constants[inferred] = value
    st.session_state["cleaning_options"] = options
    return options


def _metric_cards(cards: list[tuple[str, str, str | None]]) -> None:
    with st.container(key="workspace_metrics"):
        for index, (column, (label, value, detail)) in enumerate(zip(st.columns(len(cards)), cards)):
            with column.container(border=True, key=f"workspace_kpi_{index}"):
                st.metric(label, value)
                if detail:
                    st.caption(detail)


def _metrics(after: dict, before: dict | None = None) -> None:
    cards = []
    for key, label, fmt, suffix, delta_unit in (
        ("data_quality_score", "Điểm chất lượng", ".2f", " / 100", "điểm"),
        ("n_rows", "Số dòng", ",d", "", "dòng"),
        ("total_missing_pct", "Tỷ lệ ô thiếu", ".2f", "%", "điểm %"),
        ("duplicate_rows", "Dòng trùng", ",d", "", "dòng"),
    ):
        value = after[key]
        detail = None
        if before is not None:
            change = value - before[key]
            if round(change, 2):
                direction = "Tăng" if change > 0 else "Giảm"
                detail = f"{direction} {abs(change):{fmt}} {delta_unit} so với trước"
            else:
                detail = "Không đổi so với trước"
        display = f"{value:{fmt}}{suffix}"
        if key == "data_quality_score" and (not after["n_rows"] or not after["n_cols"]):
            display, detail = "—", "Không còn dữ liệu dạng bảng"
        cards.append((label, display, detail))
    _metric_cards(cards)


def _show_brief(brief: Brief, scope: str) -> None:
    headline, details = brief
    with st.container(border=True, key="workspace_brief"):
        st.subheader("Tóm tắt 60 giây", anchor=False)
        st.caption(scope)
        with st.container(key="workspace_brief_headline"):
            st.text(headline)
        for detail in details:
            st.text(detail)


def _reset_filters(result: dict, template: str) -> None:
    if template == "sales":
        keys = ("sales_filters",)
    else:
        keys = ("selected_filters", "filter_values", "filter_signature", "filtered_profile", "filtered_figures")
    for key in keys:
        result.pop(key, None)
    revision = f"{template}_filter_revision"
    result[revision] = result.get(revision, 0) + 1


def _source_page(source: _Source) -> None:
    profile = source.profile
    _metrics(profile)
    preview = source.raw.head(100).copy()
    for name, series in preview.items():
        if pd.api.types.is_object_dtype(series) and pd.api.types.infer_dtype(
            series,
            skipna=True,
        ).startswith("mixed"):
            preview[name] = series.astype("string")
    with st.container(key="workspace_preview"):
        st.subheader("Xem trước dữ liệu")
        st.caption(f"Hiển thị {len(preview):,} dòng đầu")
        st.dataframe(preview, hide_index=True, width="stretch")
    fields = pd.DataFrame(profile["columns"])
    fields["inferred_type"] = fields["inferred_type"].map(_TYPE_LABELS)
    fields["sample_values"] = fields["sample_values"].map(lambda values: " · ".join(values))
    with st.container(key="workspace_profile"):
        st.subheader("Hồ sơ từng cột")
        st.dataframe(
            fields.rename(
                columns={
                    "column": "Cột",
                    "dtype": "Kiểu gốc",
                    "inferred_type": "Kiểu suy luận",
                    "missing_count": "Số ô thiếu",
                    "missing_pct": "Thiếu (%)",
                    "n_unique": "Giá trị phân biệt",
                    "sample_values": "Giá trị mẫu",
                }
            ),
            hide_index=True,
            width="stretch",
            column_config={"Thiếu (%)": st.column_config.NumberColumn(format="%.2f")},
        )
    if profile["numeric_stats"]:
        with st.expander("Thống kê cột số"):
            stats = pd.DataFrame.from_dict(profile["numeric_stats"], orient="index")
            stats["Số ngoại lệ"] = pd.Series(profile["outlier_counts"])
            st.dataframe(
                stats.rename(
                    columns={
                        "mean": "Trung bình",
                        "median": "Trung vị",
                        "std": "Độ lệch chuẩn",
                        "min": "Nhỏ nhất",
                        "max": "Lớn nhất",
                        "skew": "Độ lệch phân phối",
                    }
                ),
                width="stretch",
            )


def _run_pipeline(
    raw: pd.DataFrame,
    before: dict,
    options: CleaningOptions,
    filename: str,
) -> dict:
    with st.status("Đang áp dụng quy tắc làm sạch…", expanded=True) as status:
        progress = st.progress(0, text="0/4 bước hoàn tất")
        cleaned, log = clean_dataframe(raw, options)
        progress.progress(25, text="1/4 · Đã áp dụng quy tắc")
        status.update(label="Đang kiểm tra chất lượng dữ liệu…")
        after = profile_dataframe(cleaned)
        progress.progress(50, text="2/4 · Đã tính chỉ số chất lượng")
        comparison_before = before
        if options.standardize_columns:
            comparison_before = {
                "columns": [
                    {**record, "column": name}
                    for record, name in zip(
                        before["columns"], standardize_column_names(raw.columns)
                    )
                ]
            }
        status.update(label="Đang tạo biểu đồ…")
        figures = build_dashboard_figures(cleaned, after, comparison_before)
        progress.progress(75, text="3/4 · Đã tạo biểu đồ")
        status.update(label="Đang lưu lần chạy vào lịch sử…")
        run_id = save_clean_data(
            cleaned,
            Path(filename).stem,
            RunMetadata(filename, len(raw), after["data_quality_score"]),
        )
        progress.progress(100, text="4/4 · Đã lưu lần chạy")
        status.update(label="Đã làm sạch và lưu vào lịch sử.", state="complete", expanded=False)
    return {
        "cleaned": cleaned,
        "profile": after,
        "log": log,
        "figures": figures,
        "id": run_id,
        "exports": {},
    }


def _select_analysis_template(result: dict, control: DeltaGenerator) -> str:
    choices = list(_ANALYSIS_TEMPLATES)
    template = control.selectbox(
        "Loại báo cáo",
        choices,
        index=choices.index(result.get("analysis_template", "quality")),
        format_func=_ANALYSIS_TEMPLATES.get,
        key=f"analysis_template_{result['id']}",
    )
    result["analysis_template"] = template
    if template != "sales":
        return template

    columns = list(result["cleaned"].columns)
    previous = result.get("sales_mapping")
    suggested = previous if previous is not None else suggest_sales_mapping(columns)
    selected = {}
    missing_mapping = any(getattr(suggested, field) is None for field in ("order_date", "order_id", "revenue"))
    with st.expander("Chọn cột cho báo cáo bán hàng", expanded=missing_mapping):
        st.caption("Chọn cột trong dữ liệu đã làm sạch để tính các chỉ số bán hàng.")
        for start in range(0, len(SALES_FIELDS), 2):
            for panel, field in zip(st.columns(2), list(SALES_FIELDS)[start : start + 2]):
                options = [None, *columns]
                selected[field] = panel.selectbox(
                    SALES_FIELDS[field],
                    options,
                    index=options.index(getattr(suggested, field)),
                    format_func=lambda value: "Chưa chọn" if value is None else str(value),
                    key=f"sales_mapping_{result['id']}_{field}",
                )
    mapping = SalesMapping(**selected)
    if mapping != previous:
        result["sales_mapping"] = mapping
        result["sales_revision"] = result.get("sales_revision", 0) + 1
        for key in ("sales_rows", "sales_analysis", "sales_filters"):
            result.pop(key, None)
    return template


def _sales_rows(result: dict) -> pd.DataFrame | None:
    if "sales_rows" not in result:
        try:
            result["sales_rows"] = prepare_sales_rows(
                result["cleaned"], result["sales_mapping"]
            )
        except ValueError as exc:
            st.warning(str(exc))
            return None
    rows = result["sales_rows"]
    if rows.empty:
        st.warning(
            f"Không có dòng bán hàng hợp lệ trong {len(result['cleaned']):,} dòng đã làm sạch. "
            "Kiểm tra cột ngày, mã đơn và doanh thu."
        )
        return None
    return rows


def _full_sales_analysis(result: dict, rows: pd.DataFrame) -> SalesAnalysis:
    if "sales_analysis" not in result:
        result["sales_analysis"] = analyze_sales(rows)
    return result["sales_analysis"]


def _sales_dashboard(result: dict) -> None:
    rows = _sales_rows(result)
    if rows is None:
        return
    days = rows["order_date"].dt.date
    bounds = (days.min(), days.max())
    summary = st.container()
    key = f"{result['id']}_{result['sales_revision']}_{result.get('sales_filter_revision', 0)}"
    prior_dates, prior_groups = result.get("sales_filters", (bounds, []))
    with st.expander("Bộ lọc bán hàng"):
        date_range = st.date_input(
            "Khoảng ngày đơn",
            prior_dates,
            min_value=bounds[0],
            max_value=bounds[1],
            key=f"sales_date_{key}",
        )
        groups = []
        if "group" in rows:
            counts = rows["group"].value_counts()
            if len(counts) > 100:
                st.caption("Bộ lọc hiển thị 100 nhóm có nhiều dòng nhất.")
            groups = st.multiselect(
                "Nhóm bán hàng",
                list(counts.head(100).index),
                default=prior_groups,
                placeholder="Chọn nhóm",
                key=f"sales_group_{key}",
            )
    result["sales_filters"] = (date_range, groups)
    has_dates = isinstance(date_range, tuple) and len(date_range) == 2 and date_range != bounds
    is_filtered = bool(has_dates or groups)
    scope = "Theo bộ lọc hiện tại" if is_filtered else "Toàn bộ lần chạy"
    st.caption(f"Phạm vi biểu đồ và chỉ số · {scope}")
    if is_filtered:
        st.button("Xóa bộ lọc", on_click=_reset_filters, args=(result, "sales"))
    if is_filtered:
        mask = days.between(*date_range) if has_dates else pd.Series(True, index=rows.index)
        if groups:
            mask &= rows["group"].isin(groups)
        if not mask.any():
            st.info(
                "Không có dòng bán hàng phù hợp với bộ lọc hiện tại. "
                "Hãy mở rộng khoảng ngày hoặc bỏ bớt nhóm đã chọn."
            )
            return
        analysis = analyze_sales(rows.loc[mask])
    else:
        analysis = _full_sales_analysis(result, rows)

    excluded = len(result["cleaned"]) - len(rows)
    with summary:
        _show_brief(sales_brief(analysis, excluded), scope)
        _metric_cards([(label, value, None) for label, value in analysis.cards()])
    _chart_grid(list(analysis.figures.items()), primary=True)


def _quality_dashboard(result: dict, before: dict) -> None:
    df, profile = result["cleaned"], result["profile"]
    summary = st.container()
    run_id = f"{result['id']}_{result.get('quality_filter_revision', 0)}"
    prior_values = result.get("filter_values", {})
    filter_values = {}
    with st.expander("Bộ lọc dữ liệu"):
        fields = [
            row
            for row in profile["columns"]
            if (row["inferred_type"] == "datetime" and row["n_unique"])
            or (row["inferred_type"] == "categorical" and 0 < row["n_unique"] < 50)
        ]
        columns = {row["column"]: row["inferred_type"] for row in fields}
        selected = st.multiselect(
            "Chọn cột để lọc",
            list(columns),
            default=result.get("selected_filters", []),
            placeholder="Chọn một hoặc nhiều cột",
            key=f"fields_{run_id}",
        )
        mask = pd.Series(True, index=df.index)
        filters = []
        for name in selected:
            key = f"filter_{run_id}_{list(columns).index(name)}"
            if columns[name] == "datetime":
                dates = parse_datetime(df[name]).dropna().dt.date
                if dates.empty:
                    continue
                bounds = (dates.min(), dates.max())
                selection = st.date_input(
                    str(name),
                    prior_values.get(name, bounds),
                    min_value=bounds[0],
                    max_value=bounds[1],
                    key=key,
                )
                filter_values[name] = selection
                if (
                    isinstance(selection, (list, tuple))
                    and len(selection) == 2
                    and tuple(selection) != bounds
                ):
                    mask &= dates.between(*selection).reindex(df.index, fill_value=False)
                    filters.append((name, tuple(selection)))
            else:
                values = df[name].astype("string")
                categories = st.multiselect(
                    str(name),
                    sorted(values.dropna().unique()),
                    default=prior_values.get(name, []),
                    placeholder="Chọn giá trị",
                    key=key,
                )
                filter_values[name] = categories
                if categories:
                    mask &= values.isin(categories)
                    filters.append((name, tuple(categories)))
    result["selected_filters"] = selected
    result["filter_values"] = filter_values
    if not filters:
        current_profile = profile
        figures = result["figures"]
    else:
        signature = tuple(filters)
        if result.get("filter_signature") != signature:
            filtered = df.loc[mask]
            filtered_profile = profile_dataframe(filtered)
            figures = build_dashboard_figures(filtered, filtered_profile)
            if "missing_comparison" in result["figures"]:
                figures["missing_comparison"] = result["figures"]["missing_comparison"]
            result.update(
                filter_signature=signature,
                filtered_profile=filtered_profile,
                filtered_figures=figures,
            )
        current_profile, figures = result["filtered_profile"], result["filtered_figures"]
    scope = f"Đang áp dụng {len(filters)} bộ lọc" if filters else "Toàn bộ lần chạy"
    st.caption(f"Phạm vi chỉ số · {scope}")
    if selected:
        st.button("Xóa bộ lọc", on_click=_reset_filters, args=(result, "quality"))
    if not current_profile["n_rows"]:
        if filters:
            st.info("Không có dòng phù hợp. Hãy điều chỉnh bộ lọc hoặc chọn Xóa bộ lọc.")
            return
        st.info("Không còn dòng sau làm sạch. Mở Làm sạch để điều chỉnh quy tắc và chạy lại.")
    with summary:
        _show_brief(quality_brief(before, profile), "Toàn bộ lần chạy")
        if filters:
            st.caption(f"Chỉ số bên dưới áp dụng cho {current_profile['n_rows']:,} dòng đã lọc.")
        _metrics(current_profile)
    overview_keys = ("missing_comparison", "timeseries")
    overview = [(key, figures[key]) for key in overview_keys if key in figures]
    plots = [(key, fig) for key, fig in figures.items() if key not in overview_keys]
    limit = 3 - len(overview)
    overview.extend(plots[:limit])
    plots = plots[limit:]
    if overview:
        if filters and "missing_comparison" in figures:
            st.caption("So sánh trước và sau sử dụng toàn bộ lần chạy.")
        _chart_grid(overview, primary=True)
    if plots:
        with st.expander("Phân tích thêm theo cột"):
            by_key = dict(plots)
            key = st.selectbox(
                "Biểu đồ chi tiết", list(by_key),
                format_func=lambda key: by_key[key].layout.title.text,
                key=f"chart_detail_{run_id}",
            )
            _chart_grid([(key, by_key[key])])
    if not (overview or plots) and current_profile["n_rows"]:
        st.info("Dữ liệu hiện tại không có cột phù hợp để vẽ thêm biểu đồ.")


def _chart_grid(plots: list[tuple[str, go.Figure]], *, primary: bool = False) -> None:
    theme_context = getattr(st.context, "theme", None)
    appearance = getattr(theme_context, "type", None) or "light"
    rows = [plots[:1]] if primary and plots else []
    rest = plots[1:] if primary else plots
    rows.extend(rest[start : start + 2] for start in range(0, len(rest), 2))
    for pair in rows:
        columns = st.columns(2) if len(pair) == 2 else [st.container()]
        for column, (key, figure) in zip(columns, pair):
            styled = go.Figure(figure)
            title = styled.layout.title.text
            metadata = styled.layout.meta
            summary = metadata.get("summary") if isinstance(metadata, dict) else None
            styled.update_layout(
                template=chart_template(appearance, live=True),
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
                height=380 if primary and key == plots[0][0] else 320,
                title_text=None,
                legend={"orientation": "h", "y": 1.02, "yanchor": "bottom"},
                margin={"l": 18, "r": 18, "t": 34, "b": 30},
            )
            styled.update_xaxes(automargin=True)
            styled.update_yaxes(automargin=True)
            with column.container(border=True, key=f"workspace_card_chart_{key}"):
                if title:
                    st.subheader(title, anchor=False)
                if summary:
                    st.text(summary)
                st.plotly_chart(
                    styled,
                    key=f"chart_{key}",
                    width="stretch",
                    theme="streamlit",
                    config={"displaylogo": False, "scrollZoom": False},
                )
                with st.expander("Xem dữ liệu biểu đồ"):
                    values = chart_data(figure)
                    if len(values) > 20:
                        st.caption(f"20 dòng đầu trong {len(values):,} dòng dùng để vẽ.")
                    st.table(values.head(20) if key == "correlation" else values.head(20).reset_index(drop=True))
                    if len(values) > 20:
                        st.dataframe(values, hide_index=key != "correlation", width="stretch")


def _xlsx_bytes(df: pd.DataFrame) -> bytes:
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df.to_excel(writer, sheet_name="Dữ liệu sạch", index=False)
        for row in writer.sheets["Dữ liệu sạch"].iter_rows():
            for cell in row:
                if cell.data_type == "f":
                    cell.data_type = "s"
    return output.getvalue()


def _downloads(
    result: dict, before: dict, filename: str, template: str, html_control: DeltaGenerator,
) -> None:
    cleaned, after = result["cleaned"], result["profile"]
    stem = Path(filename).stem or "du_lieu"
    log = pd.DataFrame(result["log"], columns=list(_LOG_COLUMNS))
    st.caption("Tệp tải về dùng toàn bộ lần chạy, kể cả khi Dashboard đang lọc.")
    exports = result["exports"]
    if template == "sales":
        html_title = "Báo cáo bán hàng · HTML"
        html_description = "Mở ngoại tuyến để xem chỉ số và biểu đồ bán hàng."
        html_filename = f"{stem}_sales_report.html"
        mapping = result["sales_mapping"]
        sales_rows = _sales_rows(result)
        if sales_rows is not None:
            _show_brief(
                sales_brief(_full_sales_analysis(result, sales_rows), len(cleaned) - len(sales_rows)),
                "Toàn bộ lần chạy",
            )
        html_key = (template, mapping)
        build_html = (
            None
            if sales_rows is None
            else lambda: generate_sales_html_report(
                _full_sales_analysis(result, sales_rows),
                mapping,
                len(cleaned) - len(sales_rows),
                filename,
            )
        )
    else:
        _show_brief(quality_brief(before, after), "Toàn bộ lần chạy")
        html_title = "Báo cáo chất lượng · HTML"
        html_description = "Chỉ số, nhật ký và biểu đồ tương tác có thể mở khi ngoại tuyến."
        html_filename = f"{stem}_report.html"
        html_key = (template,)

        def build_html() -> str:
            return generate_html_report(
                before, after, result["log"], result["figures"], filename
            )

    if result.get("html_export_key") != html_key:
        exports.pop("html", None)
        result["html_export_key"] = html_key

    def render_download(
        title: str, label: str, key: str, name: str, mime: str,
        build: Callable[[], str | bytes] | None,
    ) -> None:
        try:
            if build is not None and key not in exports:
                with st.spinner(f"Đang chuẩn bị {title.lower()}…"):
                    exports[key] = build()
            st.download_button(
                label,
                exports.get(key, ""),
                file_name=name,
                mime=mime,
                key=f"export_{key}",
                on_click="ignore",
                disabled=build is None,
                type="primary" if key == "html" else "secondary",
                width="stretch",
            )
        except Exception:
            _LOG.exception("Không thể tạo tệp %s", key)
            st.error(f"Không thể tạo {title.lower()}. Kiểm tra dữ liệu rồi thử lại.")
            st.button("Thử tạo lại", key=f"retry_{key}")

    with html_control:
        render_download(
            html_title, "Tải báo cáo HTML", "html", html_filename, "text/html", build_html,
        )
    if build_html is None:
        st.caption("Báo cáo HTML sẽ sẵn sàng khi đã chọn được cột bán hàng hợp lệ.")
    else:
        st.caption(html_description)

    outputs = [
        (
            "Dữ liệu sạch · CSV",
            "UTF-8, phù hợp để nhập vào công cụ phân tích.",
            "Tải CSV sạch",
            "csv",
            f"{stem}_clean.csv",
            "text/csv",
            lambda: cleaned.to_csv(index=False).encode("utf-8-sig"),
        ),
        (
            "Dữ liệu sạch · Excel",
            "Bảng tính XLSX dùng cho Excel và các ứng dụng bảng tính.",
            "Tải Excel sạch",
            "xlsx",
            f"{stem}_clean.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            lambda: _xlsx_bytes(cleaned),
        ),
        (
            "Nhật ký làm sạch · CSV",
            "Các quy tắc đã áp dụng và số dòng chịu tác động.",
            "Tải nhật ký CSV",
            "log",
            f"{stem}_log.csv",
            "text/csv",
            lambda: log.rename(columns=_LOG_COLUMNS).to_csv(index=False).encode("utf-8-sig"),
        ),
    ]
    for column, output in zip(st.columns(3), outputs):
        title, description, label, key, name, mime, build = output
        with column.container(border=True, key=f"workspace_card_export_{key}"):
            st.subheader(title)
            st.write(description)
            render_download(title, label, key, name, mime, build)


def _history() -> None:
    try:
        runs = list_runs()
        if runs.empty:
            st.info("Chưa có lần làm sạch nào được lưu.")
            st.button("Mở Dữ liệu gốc", type="primary", on_click=_navigate, args=("data",))
            return
        visible = runs.drop(columns=["run_id", "table_name"])
        visible["upload_time"] = visible["upload_time"].dt.tz_convert("Asia/Ho_Chi_Minh")
        latest = visible.iloc[0]
        _metric_cards([
            ("Số lần chạy", f"{len(visible):,}", None),
            ("Lần gần nhất", latest["upload_time"].strftime("%d/%m/%Y"),
             latest["upload_time"].strftime("%H:%M · UTC+7")),
            ("Điểm chất lượng gần nhất", f"{latest['quality_score']:.2f} / 100", None),
        ])
        with st.container(key="workspace_history"):
            st.subheader("Các lần chạy gần đây")
            st.caption(f"{len(visible):,} lần làm sạch đã lưu trên máy này")
            st.dataframe(
                visible.rename(
                    columns={
                        "upload_time": "Thời gian (UTC+7)",
                        "original_filename": "Tệp gốc",
                        "rows_before": "Dòng trước",
                        "rows_after": "Dòng sau",
                        "quality_score": "Điểm chất lượng",
                        "columns_after": "Cột sau",
                    }
                ),
                hide_index=True,
                width="stretch",
                column_config={
                    "Điểm chất lượng": st.column_config.NumberColumn(format="%.2f"),
                },
            )
    except Exception:
        _LOG.exception("Không thể đọc DuckDB")
        st.error("Không đọc được lịch sử. Hãy kiểm tra quyền truy cập thư mục data.")


def _navigate(page: str) -> None:
    st.session_state[_NAV_KEY] = page


def _sample(enabled: bool) -> None:
    st.session_state["source_choice"] = "demo" if enabled else "none"
    st.session_state.pop("declined_source", None)


def _upload_changed() -> None:
    st.session_state["source_choice"] = "upload"
    st.session_state.pop("declined_source", None)


def _clear_source() -> None:
    for key in ("source_id", "active_source", "raw", "before", "result"):
        st.session_state.pop(key, None)


def _pick_source() -> _Source | None:
    """Stage source changes and commit only after a successful read and profile."""
    state = st.session_state
    active = state.get("active_source")
    uploaded = st.file_uploader(
        "Chọn tệp dữ liệu", type=list(SUPPORTED_FILE_TYPES), key="source_upload",
        on_change=_upload_changed,
    )
    st.caption(f"CSV, XLSX hoặc JSON · Tối đa {MAX_UPLOAD_MB} MB mỗi tệp")
    choice = state.get("source_choice", "upload")
    demo = choice == "demo"
    source = _SAMPLE if demo else uploaded if choice == "upload" else None
    sheet = None
    try:
        identity = None
        if source is not None:
            if demo:
                info = _SAMPLE.stat()
                filename, file_id, size = _SAMPLE.name, info.st_mtime_ns, info.st_size
            else:
                filename, file_id, size = uploaded.name, uploaded.file_id, uploaded.size
            if Path(filename).suffix.lower() == ".xlsx":
                workbook = state.get("workbook_sheets")
                if workbook is None or workbook[0] != file_id:
                    with st.spinner("Đang đọc danh sách trang tính…"):
                        workbook = (file_id, list_sheets(source))
                    state["workbook_sheets"] = workbook
                sheet = st.selectbox("Trang tính Excel", workbook[1], key=f"sheet_{file_id}")
            identity = (filename, file_id, sheet)
        if identity == state.get("source_id"):
            state.pop("declined_source", None)
            return active
        if state.get("result") is not None:
            if "declined_source" in state and state["declined_source"] == identity:
                st.caption("Đang giữ dữ liệu và kết quả hiện tại.")
                st.button("Xem lại thay đổi nguồn", on_click=state.pop, args=("declined_source", None))
                return active
            st.warning(
                "Thao tác này sẽ đóng Dashboard và kết quả đang mở. "
                "Các lần chạy đã lưu vẫn có trong Lịch sử."
            )
            confirm = "Thay dữ liệu hiện tại" if source is not None else "Bỏ nguồn đang mở"
            if st.button("Giữ dữ liệu đang mở"):
                state["declined_source"] = identity
                st.rerun()
            if not st.button(confirm, type="primary"):
                return active
        if source is None:
            _clear_source()
            return None
        with st.status("Đang đọc tệp dữ liệu…") as status:
            raw = load_file(source, sheet_name=sheet)
            status.update(label="Đang kiểm tra dữ liệu gốc…")
            before = profile_dataframe(raw)
            status.update(label="Đã kiểm tra dữ liệu gốc.", state="complete")
    except Exception as exc:
        _LOG.exception("Không thể nạp dữ liệu")
        detail = str(exc) if isinstance(exc, ValueError) else "Không thể nạp dữ liệu."
        st.error(f"{detail} Kiểm tra tệp hoặc chọn tệp khác.")
        if active is not None:
            st.caption("Dữ liệu đang mở vẫn được giữ.")
        return active

    active = _Source(raw, before, filename, size, sheet, demo)
    state.pop("result", None)
    state.pop("declined_source", None)
    state.update(source_id=identity, active_source=active, raw=raw, before=before)
    return active


def _source_metadata(source: _Source | None) -> None:
    if source is None:
        st.badge("Chưa có dữ liệu", color="gray")
        return
    complete = st.session_state.get("result") is not None
    st.badge("Đã làm sạch" if complete else "Đã nạp", color="green" if complete else "blue")
    sheet = f" · Trang tính: {source.sheet}" if source.sheet else ""
    st.text(
        f"{source.filename}{sheet} · {source.profile['n_rows']:,} dòng × "
        f"{source.profile['n_cols']:,} cột · {source.size / 1024**2:.2f} MB"
    )


def _clean_page(source: _Source, *, run_requested: bool) -> None:
    st.subheader("Thiết lập lần chạy")
    rules, run = st.columns([3, 2], gap="medium")
    with rules:
        options = _options()
    with run.container(key="workspace_run"):
        st.subheader("Chạy và lưu kết quả", anchor=False)
        st.write("Quy tắc áp dụng lên bản sao. Tệp gốc được giữ nguyên.")
        st.caption(f"{source.profile['n_rows']:,} dòng đầu vào · Kết quả được lưu vào Lịch sử")
        if run_requested:
            try:
                st.session_state["result"] = _run_pipeline(
                    source.raw,
                    source.profile,
                    options,
                    source.filename,
                )
            except Exception as exc:
                _LOG.exception("Lần làm sạch thất bại")
                st.error(
                    str(exc)
                    if isinstance(exc, ValueError)
                    else (
                        "Không thể làm sạch dữ liệu. Hãy kiểm tra tệp, quy tắc làm sạch "
                        "và quyền ghi dữ liệu rồi thử lại."
                    )
                )
    if result := st.session_state.get("result"):
        st.subheader("Kết quả làm sạch")
        st.caption("Đã lưu lần chạy vào Lịch sử. Các mức thay đổi so với dữ liệu gốc.")
        _metrics(result["profile"], source.profile)
        st.button("Xem Dashboard", on_click=_navigate, args=("dashboard",))
        with st.container(key="workspace_log"):
            st.subheader("Nhật ký làm sạch")
            log = pd.DataFrame(result["log"], columns=list(_LOG_COLUMNS))
            st.dataframe(log.rename(columns=_LOG_COLUMNS), hide_index=True, width="stretch")


def _empty_page(page: str, source: _Source | None) -> None:
    with st.container(key="workspace_empty"):
        if page == "data":
            with st.container(key="workspace_intro"):
                st.subheader("Bắt đầu với một bộ dữ liệu")
                st.write(
                    "Mở **Nguồn dữ liệu** trong thanh bên và chọn tệp để "
                    "xem trước dữ liệu và kiểm tra chất lượng từng cột."
                )
                st.button("Nạp dữ liệu mẫu", type="primary", on_click=_sample, args=(True,))
                st.caption(f"Hỗ trợ JSON, CSV và XLSX tối đa {MAX_UPLOAD_MB} MB mỗi tệp.")
        elif source is None:
            st.info("Nạp một bộ dữ liệu để tiếp tục.")
            st.button("Mở Dữ liệu gốc", type="primary", on_click=_navigate, args=("data",))
        else:
            st.info("Chạy làm sạch để tạo kết quả cho màn hình này.")
            st.button("Mở Làm sạch", type="primary", on_click=_navigate, args=("clean",))


def main() -> None:
    """Render the active screen and run cleaning only on an explicit button click."""
    st.set_page_config(page_title="Auto Data Pipeline", layout="wide")
    source = None
    with st.sidebar:
        with st.container(key="workspace_brand"):
            st.subheader("Auto Data Pipeline", anchor=False)
        with st.container(key="workspace_nav"):
            page = st.radio(
                "Điều hướng",
                list(_PAGES),
                format_func=_PAGES.get,
                key=_NAV_KEY,
                label_visibility="collapsed",
                width="stretch",
            )
        with st.container(key="workspace_source"):
            with st.expander("Nguồn dữ liệu", expanded=True):
                source = _pick_source()
                if source is not None and source.demo:
                    st.button("Bỏ dữ liệu mẫu", on_click=_sample, args=(False,))

    with st.container(key="workspace"):
        result = st.session_state.get("result")
        show_controls = source is not None and (
            page in {"data", "clean"} or (page in {"dashboard", "reports"} and result is not None)
        )
        with st.container(key="workspace_header"):
            if show_controls:
                widths = [2, 1, 1] if page == "reports" else [3, 2]
                title, control, *extra = st.columns(widths, vertical_alignment="center")
            else:
                title = st.container()
            with title.container(key="workspace_identity"):
                st.title(_PAGES[page], anchor=False)
                if page != "history":
                    metadata = st.container(key="workspace_metadata")
        if page == "history":
            _history()
        elif page == "data" and source is not None:
            control.button("Thiết lập làm sạch", type="primary", on_click=_navigate, args=("clean",))
            _source_page(source)
        elif page == "clean" and source is not None:
            clicked = control.button("Chạy làm sạch", type="primary")
            _clean_page(source, run_requested=clicked)
        elif page in {"dashboard", "reports"} and result is not None and source is not None:
            template = _select_analysis_template(result, control)
            if page == "reports":
                _downloads(result, source.profile, source.filename, template, extra[0])
            elif template == "sales":
                _sales_dashboard(result)
            else:
                _quality_dashboard(result, source.profile)
        else:
            _empty_page(page, source)
        if page != "history":
            with metadata:
                _source_metadata(source)
    st.markdown(
        f"<style>{_STYLE.read_text(encoding='utf-8')}</style>",
        unsafe_allow_html=True,
    )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
