"""Create a bounded set of Plotly charts from analytical column types."""

from __future__ import annotations

from math import ceil
from typing import Any

import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio

from .profiler import parse_datetime, parse_numeric

_LIGHT_MARKS = ["#0B6970", "#2F5F8F", "#9A6700", "#8B4F45", "#60747F"]
_DARK_MARKS = ["#62C0C7", "#7FA6D6", "#D6A950", "#D09284", "#93A8B3"]
_MAX_POINTS = 20_000


def chart_template(
    appearance: str | None = "light", *, live: bool = False,
) -> go.layout.Template:
    """Return shared chart styling, optionally letting Streamlit resolve live colors."""
    dark = appearance == "dark"
    surface = "#1C1C1E" if dark else "#FFFFFF"
    text = "#F5F5F7" if dark else "#14222C"
    secondary_text = "#B5B5BA" if dark else "#52636F"
    grid = "#363638" if dark else "#DCE4E8"
    border = "#545458" if dark else "#CBD6DC"
    heatmap_colors = (
        ["#82ACD0", "#CDD8DE", "#D6A950"] if dark else ["#91B4D4", "#E4EBEE", "#E1BA73"]
    )
    axis = {
        "gridcolor": grid, "showline": False, "automargin": True,
        "tickfont": {"color": secondary_text}, "title_font": {"color": text},
        "zerolinecolor": secondary_text,
    }
    template = go.layout.Template(
        layout=go.Layout(
            paper_bgcolor=surface,
            plot_bgcolor=surface,
            font={"family": "system-ui, -apple-system, sans-serif", "size": 14, "color": text},
            title={"font": {"size": 17, "color": text}},
            colorway=_DARK_MARKS if dark else _LIGHT_MARKS,
            separators=".,",
            transition={"duration": 0},
            hoverlabel={"bgcolor": surface, "bordercolor": border, "font": {"color": text, "size": 14}},
            legend={"font": {"color": text}},
            xaxis={**axis, "showgrid": False, "zeroline": False},
            yaxis={**axis, "showgrid": True, "zeroline": False},
        ),
        data={"heatmap": [go.Heatmap(
            colorscale=list(zip((0, 0.5, 1), heatmap_colors)),
            textfont={"color": "#14222C", "size": 14},
        )]},
    )
    if live:
        # The browser can apply a new Streamlit theme without rerunning Python.
        native = pio.templates["streamlit"].layout
        template.layout.update(
            colorway=native.colorway[:len(_LIGHT_MARKS)],
            paper_bgcolor=None,
            plot_bgcolor=None,
            font_color=None,
            hoverlabel={"bgcolor": None, "bordercolor": None, "font_color": None},
            legend_font_color=None,
        )
        for axis_name in ("xaxis", "yaxis"):
            template.layout[axis_name].update(
                gridcolor=None, zerolinecolor=None, tickfont_color=None, title_font_color=None,
            )
    return template


def chart_data(figure: go.Figure) -> pd.DataFrame:
    """Return the plotted values in a form usable without pointing at the chart."""
    if not figure.data:
        return pd.DataFrame()
    trace = figure.data[0]
    if trace.type == "heatmap":
        return pd.DataFrame(trace.z, index=trace.y, columns=trace.x).round(2)
    if trace.type == "bar" and trace.orientation == "h":
        if len(figure.data) == 2:
            return pd.DataFrame({"Cột": trace.y, **{f"{item.name} (%)": item.x for item in figure.data}})
        label = figure.layout.xaxis.title.text
        return pd.DataFrame({"Nhóm hoặc danh mục": trace.y, label: trace.x})
    if trace.type in {"histogram", "box"}:
        return pd.DataFrame({figure.layout.xaxis.title.text: trace.x})
    if trace.type == "scatter" and trace.x is not None and trace.y is not None:
        x_label = figure.layout.xaxis.title.text or "Kỳ"
        value_label = figure.layout.yaxis.title.text or "Giá trị"
        x = pd.Series(trace.x)
        if pd.api.types.is_datetime64_any_dtype(x):
            x = x.dt.strftime("%d/%m/%Y")
        return pd.DataFrame({x_label: x, value_label: trace.y})
    return pd.DataFrame()


def style_figure(
    fig: go.Figure,
    title: str,
    x: str,
    y: str,
    summary: str | None = None,
) -> go.Figure:
    """Apply the common chart style used in the dashboard and offline reports."""
    return fig.update_layout(
        title_text=title,
        xaxis_title=x,
        yaxis_title=y,
        template=chart_template(),
        meta={"summary": summary} if summary else None,
        margin={"l": 28, "r": 24, "t": 58, "b": 48},
        uniformtext={"minsize": 12, "mode": "hide"},
    )


def _missing_chart(before: dict[str, Any], after: dict[str, Any]) -> go.Figure:
    prior = {str(row["column"]): row["missing_pct"] for row in before["columns"]}
    post = (
        {str(row["column"]): row["missing_pct"] for row in after["columns"]}
        if after["n_rows"] else {}
    )
    names = list(dict.fromkeys([*prior, *post]))
    names.sort(key=lambda name: max(prior.get(name, 0), post.get(name, 0)), reverse=True)
    names = names[:12][::-1]
    fig = go.Figure(
        [
            go.Bar(
                name="Trước",
                y=names,
                x=[prior.get(name) for name in names],
                orientation="h",
                marker={"pattern": {"shape": "/", "fillmode": "overlay", "fgopacity": 1}},
                hovertemplate="%{y}<br>Trước: %{x:.2f}%<extra></extra>",
            ),
            go.Bar(
                name="Sau",
                y=names,
                x=[post.get(name) for name in names],
                orientation="h",
                marker={"pattern": {"shape": ""}},
                hovertemplate="%{y}<br>Sau: %{x:.2f}%<extra></extra>",
            ),
        ]
    )
    title = "Tỷ lệ thiếu theo cột trước và sau làm sạch"
    if len(prior.keys() | post.keys()) > len(names):
        title += f" · {len(names)} cột ưu tiên"
    available = [(name, value) for name, value in post.items() if value is not None]
    if available:
        highest_name, highest_value = max(available, key=lambda item: item[1])
        summary = (
            f"Sau làm sạch, cột {highest_name} có tỷ lệ thiếu cao nhất: "
            f"{highest_value:.2f}%."
            if highest_value
            else (
                "Sau làm sạch, các cột được hiển thị không còn dữ liệu thiếu."
            )
        )
    else:
        summary = "Không có tỷ lệ thiếu sau làm sạch để tóm tắt."
    fig.update_layout(barmode="group")
    highest = max([0, *prior.values(), *post.values()])
    upper = max(5, ceil(highest / 5) * 5)
    fig.update_xaxes(range=[0, upper], showgrid=True)
    fig.update_yaxes(showgrid=False, type="category")
    return style_figure(fig, title, "Thiếu (%)", "", summary)


def sum_over_time_figure(
    dates: pd.Series,
    values: pd.Series,
    date_label: str,
    value_label: str,
) -> go.Figure | None:
    """Plot sums by day, week, or month according to the observed date span."""
    pairs = pd.DataFrame({"date": dates, "value": values}).dropna()
    if pairs.empty:
        return None
    span = (pairs["date"].max().date() - pairs["date"].min().date()).days
    if span <= 62:
        rule, period = "D", "ngày"
    elif span <= 400:
        rule, period = "W-MON", "tuần"
    else:
        rule, period = "MS", "tháng"
    series = pairs.set_index("date")["value"].resample(rule).sum(min_count=1)
    figure = go.Figure(
        go.Scatter(
            x=series.index,
            y=series,
            mode="lines+markers",
            line={"width": 2.5},
            marker={"size": 7, "symbol": "circle"},
            name=value_label,
            hovertemplate="%{fullData.name}: %{y:,.2f}<extra></extra>",
        )
    )
    peak_date = series.idxmax()
    summary = (
        f"Mức cao nhất vào {peak_date:%d/%m/%Y}: "
        f"{series.loc[peak_date]:,.2f} {value_label}."
    )
    figure.update_layout(hovermode="x unified", showlegend=False)
    figure.update_xaxes(hoverformat="%d/%m/%Y")
    return style_figure(
        figure,
        f"Tổng {value_label} theo {period}",
        date_label,
        value_label,
        summary,
    )


def _time_chart(
    df: pd.DataFrame,
    date_names: list[Any],
    numeric: pd.DataFrame,
) -> go.Figure | None:
    for date_name in date_names:
        dates = parse_datetime(df[date_name])
        if dates.isna().all():
            continue
        for metric in numeric:
            chart = sum_over_time_figure(dates, numeric[metric], str(date_name), str(metric))
            if chart is not None:
                return chart
    return None


def build_dashboard_figures(
    df: pd.DataFrame,
    profile_after: dict[str, Any],
    profile_before: dict[str, Any] | None = None,
) -> dict[str, go.Figure]:
    """Build charts using the supplied profile and the current slice of data."""
    figures: dict[str, go.Figure] = {}
    if profile_before is not None and (profile_before["columns"] or profile_after["columns"]):
        figures["missing_comparison"] = _missing_chart(profile_before, profile_after)
    if df.empty:
        return figures

    fields = profile_after["columns"]
    numeric = pd.DataFrame(
        {
            row["column"]: parse_numeric(df[row["column"]])
            for row in fields
            if row["inferred_type"] == "numeric" and row["column"] in df
        },
        index=df.index,
    )
    numeric = numeric.dropna(axis=1, how="all")
    variances = numeric.var().sort_values(ascending=False, kind="stable")
    for index, name in enumerate(variances.index[:6]):
        values = numeric[name].dropna()
        count = len(values)
        median = values.median()
        if count > _MAX_POINTS:
            values = values.sample(n=_MAX_POINTS, random_state=42)
        summary = f"{count:,} giá trị hợp lệ, trung vị {median:,.2f}."
        if count > len(values):
            summary += f" Biểu đồ dùng mẫu {len(values):,} giá trị."
        figures[f"histogram_{index}"] = style_figure(
            go.Figure(go.Histogram(x=values, hovertemplate="Khoảng: %{x}<br>Số dòng: %{y:,}<extra></extra>")),
            f"Phân phối · {name}",
            str(name),
            "Số dòng",
            summary,
        )
        figures[f"box_{index}"] = style_figure(
            go.Figure(go.Box(x=values)),
            f"Khoảng phân bố · {name}",
            str(name),
            "",
            summary,
        )

    counts_by_category = []
    for row in fields:
        name = row["column"]
        if row["inferred_type"] == "categorical" and name in df:
            counts = df[name].astype("string").value_counts()
            if 0 < len(counts) < 50:
                counts_by_category.append((name, counts))
    counts_by_category.sort(key=lambda item: -len(item[1]))
    for index, (name, counts) in enumerate(counts_by_category[:4]):
        values = counts.head(10).iloc[::-1]
        fig = go.Figure(
            go.Bar(
                x=values.to_numpy(),
                y=values.index,
                orientation="h",
                text=values.to_numpy(),
                texttemplate="%{text:,}",
                textposition="auto",
                hovertemplate="%{y}<br>Số dòng: %{x:,}<extra></extra>",
            )
        )
        top_name, top_count = counts.index[0], counts.iloc[0]
        figures[f"category_{index}"] = style_figure(
            fig,
            f"Danh mục phổ biến · {name}",
            "Số dòng",
            "",
            f"Danh mục phổ biến nhất là {top_name}, với {top_count:,} dòng.",
        )
        figures[f"category_{index}"].update_xaxes(rangemode="tozero", showgrid=True)
        figures[f"category_{index}"].update_yaxes(showgrid=False)

    dates = [
        row["column"]
        for row in fields
        if row["inferred_type"] == "datetime" and row["column"] in df
    ]
    time_chart = _time_chart(df, dates, numeric.loc[:, variances.index])
    if time_chart is not None:
        figures["timeseries"] = time_chart

    # Bound the quadratic calculation for unusually wide files.
    variable = variances[variances.gt(0)].index[:30]
    if len(numeric.columns) >= 3:
        correlated = list(variable) or list(numeric.columns[:3])
        if len(correlated) < 3:
            correlated.extend(name for name in numeric if name not in correlated)
            correlated = correlated[:3]
        correlation = numeric.loc[:, correlated].astype(float).corr(min_periods=2)
        fig = go.Figure(
            go.Heatmap(
                z=correlation.to_numpy(),
                x=correlation.columns,
                y=correlation.index,
                zmin=-1,
                zmax=1,
                text=correlation.round(2).to_numpy(),
                texttemplate="%{text:.2f}",
                colorbar={"title": "Hệ số", "tickvals": [-1, 0, 1]},
                hovertemplate=(
                    "%{y} và %{x}<br>Hệ số tương quan: %{z:.2f}<extra></extra>"
                ),
            )
        )
        pairs = correlation.where(
            pd.DataFrame(
                [
                    [column > row for column in range(len(correlation))]
                    for row in range(len(correlation))
                ],
                index=correlation.index,
                columns=correlation.columns,
            )
        ).stack()
        summary = None
        if not pairs.empty:
            first, second = pairs.abs().idxmax()
            summary = (
                f"Tương quan tuyệt đối mạnh nhất là giữa {first} và {second}: "
                f"{correlation.loc[first, second]:.2f}."
            )
        figures["correlation"] = style_figure(
            fig, "Tương quan Pearson", "", "", summary or "Chưa có cặp cột đủ dữ liệu để tính hệ số."
        )
        fig.update_yaxes(showgrid=False)
    return figures
