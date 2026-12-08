"""Render downloadable, offline HTML reports with embedded Plotly charts."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from jinja2 import Environment, FileSystemLoader, select_autoescape
from plotly.graph_objects import Figure
from plotly.io import to_html

from .brief import quality_brief, sales_brief
from .charts import chart_data, chart_template
from .sales import SalesAnalysis, SalesMapping

_ENV = Environment(
    loader=FileSystemLoader(Path(__file__).resolve().parents[1] / "templates"),
    autoescape=select_autoescape(enabled_extensions=("html", "html.j2"), default=True),
)


def generate_html_report(
    profile_before: dict[str, Any],
    profile_after: dict[str, Any],
    cleaning_log: list[dict[str, Any]],
    figures: Mapping[str, Figure],
    filename: str,
) -> str:
    """Render the standalone data quality report for a completed run."""
    return _render_report(
        "report.html.j2",
        filename,
        figures,
        before=profile_before,
        after=profile_after,
        cleaning_log=cleaning_log,
        brief=quality_brief(profile_before, profile_after),
    )


def generate_sales_html_report(
    analysis: SalesAnalysis,
    mapping: SalesMapping,
    excluded_rows: int,
    filename: str,
) -> str:
    """Render the standalone sales report for all valid rows of a completed run."""
    return _render_report(
        "sales_report.html.j2",
        filename,
        analysis.figures,
        cards=analysis.cards(),
        mapping=mapping,
        excluded_rows=excluded_rows,
        brief=sales_brief(analysis, excluded_rows),
    )


def _render_report(
    template: str,
    filename: str,
    figures: Mapping[str, Figure],
    **context: Any,
) -> str:
    charts = []
    priority = ("missing_comparison", "timeseries", "sales_timeline", "sales_groups")
    ordered = sorted(figures, key=lambda key: priority.index(key) if key in priority else len(priority))
    for index, key in enumerate(ordered):
        figure = figures[key]
        title = figure.layout.title.text
        summary = (figure.layout.meta or {}).get("summary")
        styled = Figure(figure)
        styled.update_layout(template=chart_template(), title_text=None, margin_t=28)
        chart = to_html(
            styled, full_html=False, include_plotlyjs=(index == 0),
            config={"responsive": True, "displaylogo": False, "scrollZoom": False},
        )
        values = chart_data(figure) if index < 3 else None
        table = None
        if values is not None and not values.empty:
            table = values.head(40).to_html(
                index=key == "correlation", na_rep="—", border=0, escape=True,
            )
        charts.append((title, summary, chart, table, len(values) if values is not None else 0))
    return _ENV.get_template(template).render(
        charts=charts,
        filename=filename,
        generated_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        **context,
    )
