"""Verify charts, reports, persistent history and the Streamlit workflow."""

import io
import re
import tomllib
from datetime import date
from pathlib import Path

import duckdb
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from src.charts import build_dashboard_figures, chart_template
from src.loader import load_file
from src.profiler import profile_dataframe
from src.report import generate_html_report
from src.storage import RunMetadata, list_runs, save_clean_data


def test_empty_and_constant_charts():
    empty = pd.DataFrame()
    assert build_dashboard_figures(empty, profile_dataframe(empty)) == {}
    df = pd.DataFrame({"amount": [5], "city": ["Hà Nội"]})
    chart_names = build_dashboard_figures(df, profile_dataframe(df), profile_dataframe(df))
    assert set(chart_names) == {"histogram_0", "box_0", "category_0", "missing_comparison"}


def test_charts_and_offline_report_escape_input():
    df = pd.DataFrame(
        {
            "amount": [10, 20, 30, 40],
            "quantity": [1, 2, 3, 4],
            "discount": [0.1, 0.1, 0.2, 0.2],
            "date": pd.date_range("2025-01-01", periods=4),
            "city": ['</script><script>alert("x")</script>', "HCM", "HCM", "HN"],
        }
    )
    profile = profile_dataframe(df)
    figures = build_dashboard_figures(df, profile, profile)
    assert {"timeseries", "correlation", "category_0", "missing_comparison"} <= figures.keys()
    html = generate_html_report(profile, profile, [], figures, "<test>.csv")
    assert "&lt;test&gt;.csv" in html
    assert html.count("plotly.js v") == 1
    assert not re.search(r"<script[^>]+src=", html, re.I)
    assert '<script>alert("x")</script>' not in html
    assert "Nhật ký làm sạch" in html
    assert "Tóm tắt 60 giây" in html and "Điểm chất lượng không đổi" in html
    assert "Xem dữ liệu biểu đồ" in html and "Trước (%)" in html


def test_charts_include_non_color_cues_summaries_and_dark_template():
    frame = pd.DataFrame(
        {
            "a": [1, 2, 3, 4],
            "b": [4, 3, 2, 1],
            "c": [1, 1, 2, 2],
        }
    )
    profile = profile_dataframe(frame)
    figures = build_dashboard_figures(frame, profile, profile)

    comparison = figures["missing_comparison"]
    assert comparison.data[0].marker.pattern.shape == "/"
    assert comparison.data[1].marker.pattern.shape == ""
    assert comparison.layout.meta["summary"]

    heatmap = figures["correlation"]
    assert heatmap.data[0].texttemplate == "%{text:.2f}"
    assert heatmap.layout.meta["summary"]
    for appearance in ("light", "dark"):
        template = chart_template(appearance)
        surface = template.layout.paper_bgcolor
        assert surface == ("#1C1C1E" if appearance == "dark" else "#FFFFFF")
        assert all(_contrast(color, surface) >= 4.5 for color in template.layout.colorway)
        assert _contrast(template.layout.font.color, surface) >= 7
        heatmap = template.data.heatmap[0]
        assert all(_contrast(heatmap.textfont.color, stop) >= 4.5 for _, stop in heatmap.colorscale)


def test_dark_theme_black_canvas_and_chart_surface():
    config_path = Path(__file__).resolve().parents[1] / ".streamlit" / "config.toml"
    with config_path.open("rb") as config:
        theme = tomllib.load(config)["theme"]["dark"]

    canvas = theme["backgroundColor"]
    assert canvas == "#000000"
    assert theme["secondaryBackgroundColor"] == chart_template("dark").layout.paper_bgcolor
    assert _contrast(theme["primaryColor"], canvas) >= 4.5
    for surface in (theme["secondaryBackgroundColor"], theme["sidebar"]["secondaryBackgroundColor"]):
        assert _contrast(theme["textColor"], surface) >= 7
        assert _contrast(theme["linkColor"], surface) >= 4.5


def _contrast(first, second):
    def luminance(color):
        channels = [int(color[index:index + 2], 16) / 255 for index in (1, 3, 5)]
        linear = [c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in channels]
        return sum(value * weight for value, weight in zip(linear, (.2126, .7152, .0722)))

    dark, light = sorted(map(luminance, (first, second)))
    return (light + .05) / (dark + .05)


def test_storage_keeps_runs_and_handles_mixed_columns(tmp_path):
    db = tmp_path / "nested" / "pipeline.db"
    assert list_runs(db_path=db).empty
    metadata = RunMetadata("bán hàng.csv", 3, 95.2)
    frame = pd.DataFrame({"City": ["HCM", "HN"], "city": [1, "mixed"]})
    first = save_clean_data(frame, 'bán hàng";', metadata, db_path=db)
    second = save_clean_data(frame, 'bán hàng";', metadata, db_path=db)
    runs = list_runs(db_path=db)
    assert set(runs["run_id"]) == {first, second}
    assert runs["rows_before"].tolist() == [3, 3]
    assert runs["rows_after"].tolist() == [2, 2]
    assert runs["quality_score"].tolist() == [95.2, 95.2]
    name = runs.iloc[0]["table_name"]
    with duckdb.connect(str(db), read_only=True) as connection:
        assert connection.table(name).fetchall() == [("HCM", "1"), ("HN", "mixed")]
    assert list(frame.columns) == ["City", "city"]


def test_saves_frame_when_all_columns_were_removed(tmp_path):
    db = tmp_path / "pipeline.db"
    save_clean_data(pd.DataFrame(), "empty", RunMetadata("empty.csv", 4, 100), db_path=db)
    row = list_runs(db_path=db).iloc[0]
    assert (row["rows_before"], row["rows_after"], row["columns_after"]) == (4, 0, 0)


def test_streamlit_sample_to_downloads_and_filtered_dashboard(tmp_path, monkeypatch):
    db = tmp_path / "pipeline.db"
    monkeypatch.setattr("src.storage.DB_PATH", db)
    app = AppTest.from_file(Path("app.py").resolve(), default_timeout=30).run()
    assert not app.exception and "Chưa có dữ liệu" in app.markdown[0].value
    app.radio[0].set_value("history").run()
    assert app.info[0].value == "Chưa có lần làm sạch nào được lưu."
    app.radio[0].set_value("data").run()
    _click(app, "Nạp dữ liệu mẫu")
    assert not app.exception and not app.error
    assert len(app.session_state["raw"]) == 5000
    _click(app, "Thiết lập làm sạch")
    assert app.radio[0].value == "clean"
    app.slider[0].set_value(85).run()
    app.radio[0].set_value("data").run()
    _click(app, "Thiết lập làm sạch")
    assert app.slider[0].value == 85
    _click(app, "Chạy làm sạch")
    assert not app.exception and not app.error
    result = app.session_state["result"]
    assert result["profile"]["n_rows"] == 4950
    assert "timeseries" in result["figures"]
    assert "Ho Chi Minh" in result["cleaned"]["city"].unique()
    assert "HCM" not in result["cleaned"]["city"].unique()
    assert result["exports"] == {}
    assert not app.get("download_button")

    _click(app, "Xem Dashboard")
    assert app.radio[0].value == "dashboard"
    assert any(item.value == "Tóm tắt 60 giây" for item in app.subheader)
    assert len(app.get("plotly_chart")) <= 4
    app.multiselect[0].set_value(["city"]).run()
    next(widget for widget in app.multiselect if widget.label == "city").set_value(
        ["Ho Chi Minh"]
    ).run()
    assert not app.exception and not app.error
    assert 0 < app.session_state["result"]["filtered_profile"]["n_rows"] < 4950
    assert app.session_state["result"]["exports"] == {}

    app.radio[0].set_value("reports").run()
    assert not app.exception and not app.error
    result = app.session_state["result"]
    exports = result["exports"]
    assert set(exports) == {"csv", "xlsx", "log", "html"}
    assert len(app.get("download_button")) == 4
    assert len(pd.read_excel(io.BytesIO(exports["xlsx"]))) == 4950
    assert len(pd.read_csv(io.BytesIO(exports["csv"]))) == 4950
    assert "Chi tiết" in pd.read_csv(io.BytesIO(exports["log"]))
    assert "Báo cáo chất lượng dữ liệu" in exports["html"]
    assert len(list_runs(db_path=db)) == 1

    app.radio[0].set_value("dashboard").run()
    assert app.multiselect[0].value == ["city"]
    assert next(widget for widget in app.multiselect if widget.label == "city").value == [
        "Ho Chi Minh"
    ]
    _click(app, "Xóa bộ lọc")
    assert app.multiselect[0].value == []
    app.radio[0].set_value("history").run()
    assert len(app.dataframe[0].value) == 1
    assert len(list_runs(db_path=db)) == 1
    app.radio[0].set_value("data").run()
    _click(app, "Bỏ dữ liệu mẫu")
    assert "result" in app.session_state
    _click(app, "Giữ dữ liệu đang mở")
    assert app.session_state["result"]["id"] == result["id"]
    _click(app, "Xem lại thay đổi nguồn")
    _click(app, "Bỏ nguồn đang mở")
    assert "result" not in app.session_state
    assert "raw" not in app.session_state


def _click(app, label):
    next(button for button in app.button if button.label == label).click().run()


def test_streamlit_switches_sheets_and_recovers_from_invalid_upload(tmp_path, monkeypatch):
    db = tmp_path / "pipeline.db"
    monkeypatch.setattr("src.storage.DB_PATH", db)
    app = AppTest.from_file(Path("app.py").resolve(), default_timeout=30).run()
    if not hasattr(app, "file_uploader"):
        pytest.skip("This Streamlit AppTest version cannot simulate uploads.")
    workbook = io.BytesIO()
    with pd.ExcelWriter(workbook, engine="openpyxl") as writer:
        pd.DataFrame({"city": ["HCM", "HN"]}).to_excel(writer, sheet_name="Một", index=False)
        pd.DataFrame({"amount": [7]}).to_excel(writer, sheet_name="Hai", index=False)
    app.file_uploader[0].upload("input.xlsx", workbook.getvalue()).run()
    assert app.session_state["raw"]["city"].tolist() == ["HCM", "HN"]
    _click(app, "Thiết lập làm sạch")
    _click(app, "Chạy làm sạch")
    assert "result" in app.session_state
    next(box for box in app.selectbox if box.label == "Trang tính Excel").set_value("Hai").run()
    assert "result" in app.session_state
    assert app.session_state["raw"]["city"].tolist() == ["HCM", "HN"]
    _click(app, "Thay dữ liệu hiện tại")
    assert "result" not in app.session_state
    assert app.session_state["raw"]["amount"].tolist() == [7]
    app.file_uploader[0].set_value(
        ("broken.xlsx", b"invalid", "application/octet-stream")
    ).run()
    assert not app.exception and "Không thể đọc danh sách" in app.error[0].value
    assert "result" not in app.session_state
    assert app.session_state["raw"]["amount"].tolist() == [7]
    assert len(list_runs(db_path=db)) == 1


def test_streamlit_loads_json_once_and_exports_cleaned_data(tmp_path, monkeypatch):
    db = tmp_path / "pipeline.db"
    monkeypatch.setattr("src.storage.DB_PATH", db)
    loaded = []

    def track_load(source, **kwargs):
        loaded.append(source.name)
        return load_file(source, **kwargs)

    monkeypatch.setattr("src.loader.load_file", track_load)
    app = AppTest.from_file(Path("app.py").resolve(), default_timeout=30).run()
    if not hasattr(app, "file_uploader"):
        pytest.skip("This Streamlit AppTest version cannot simulate uploads.")
    contents = b'[{"id":"001","qty":2},{"id":"001","qty":2},{"id":"002","qty":null}]'
    app.file_uploader[0].upload("orders.json", contents, "application/json").run()
    assert not app.exception and not app.error
    assert app.session_state["raw"]["id"].tolist() == ["001", "001", "002"]
    assert pd.isna(app.session_state["raw"].loc[2, "qty"])
    _click(app, "Thiết lập làm sạch")
    _click(app, "Chạy làm sạch")
    app.radio[0].set_value("reports").run()
    assert not app.exception and not app.error
    assert loaded == ["orders.json"]
    assert len(app.get("download_button")) == 4
    exported = pd.read_csv(io.BytesIO(app.session_state["result"]["exports"]["csv"]), dtype=str)
    assert exported["id"].tolist() == ["001", "002"]
    assert exported["qty"].astype(float).tolist() == [2.0, 2.0]
    assert len(list_runs(db_path=db)) == 1

    app.file_uploader[0].set_value(
        ("orders.json", b'[{"id":"003","qty":7}]', "application/json")
    ).run()
    assert loaded == ["orders.json"]
    _click(app, "Thay dữ liệu hiện tại")
    assert not app.exception and not app.error
    assert loaded == ["orders.json", "orders.json"]
    assert app.session_state["raw"]["id"].tolist() == ["003"]
    assert "result" not in app.session_state
    assert not app.get("download_button")


def test_invalid_replacement_keeps_latest_result_and_downloads(tmp_path, monkeypatch):
    db = tmp_path / "pipeline.db"
    monkeypatch.setattr("src.storage.DB_PATH", db)
    app = AppTest.from_file(Path("app.py").resolve(), default_timeout=30).run()
    if not hasattr(app, "file_uploader"):
        pytest.skip("This Streamlit AppTest version cannot simulate uploads.")
    _click(app, "Nạp dữ liệu mẫu")
    _click(app, "Thiết lập làm sạch")
    _click(app, "Chạy làm sạch")
    app.radio[0].set_value("reports").run()
    result = app.session_state["result"]
    app.file_uploader[0].upload("broken.json", b"{", "application/json").run()
    assert not app.error
    _click(app, "Thay dữ liệu hiện tại")
    assert "JSON sai cú pháp" in app.error[0].value
    assert app.session_state["result"]["id"] == result["id"]
    assert len(app.get("download_button")) == 4
    assert len(list_runs(db_path=db)) == 1


def test_sales_template_on_sample_switches_html_and_preserves_mapping(tmp_path, monkeypatch):
    db_path = tmp_path / "pipeline.db"
    monkeypatch.setattr("src.storage.DB_PATH", db_path)
    app = AppTest.from_file(Path("app.py").resolve(), default_timeout=30).run()
    _click(app, "Nạp dữ liệu mẫu")
    _click(app, "Thiết lập làm sạch")
    _click(app, "Chạy làm sạch")
    app.radio[0].set_value("reports").run()
    assert _selectbox(app, "Loại báo cáo").value == "quality"
    assert "Báo cáo chất lượng dữ liệu" in app.session_state["result"]["exports"]["html"]

    _selectbox(app, "Loại báo cáo").set_value("sales").run()
    assert not app.exception and not app.error
    result = app.session_state["result"]
    assert result["sales_mapping"].revenue == "total_amount"
    assert result["sales_mapping"].group == "category"
    assert "Báo cáo bán hàng" in result["exports"]["html"]
    full_revenue, full_value = result["sales_analysis"].cards()[0]
    assert full_revenue == "Tổng doanh thu"
    assert f"<strong>{full_value}</strong>" in result["exports"]["html"]

    app.radio[0].set_value("dashboard").run()
    assert _selectbox(app, "Loại báo cáo").value == "sales"
    app.multiselect[0].set_value(["Nội thất"]).run()
    assert app.metric[0].value != full_value
    assert not app.exception and not app.error
    app.radio[0].set_value("reports").run()
    assert f"<strong>{full_value}</strong>" in app.session_state["result"]["exports"]["html"]
    _selectbox(app, "Doanh thu").set_value("unit_price").run()
    updated = app.session_state["result"]
    assert "<td>unit_price</td>" in updated["exports"]["html"]
    assert f"<strong>{full_value}</strong>" not in updated["exports"]["html"]
    app.radio[0].set_value("dashboard").run()
    assert _selectbox(app, "Doanh thu").value == "unit_price"
    assert len(list_runs(db_path=db_path)) == 1

    app.radio[0].set_value("clean").run()
    _click(app, "Chạy làm sạch")
    _click(app, "Xem Dashboard")
    assert _selectbox(app, "Loại báo cáo").value == "quality"


def _selectbox(app, label):
    return next(widget for widget in app.selectbox if widget.label == label)


def test_manual_sales_mapping_empty_filter_and_disabled_report(tmp_path, monkeypatch):
    monkeypatch.setattr("src.storage.DB_PATH", tmp_path / "pipeline.db")
    app = AppTest.from_file(Path("app.py").resolve(), default_timeout=30).run()
    if not hasattr(app, "file_uploader"):
        pytest.skip("This Streamlit AppTest version cannot simulate uploads.")
    app.file_uploader[0].upload(
        "custom.csv",
        b"d,k,r,g,invalid\n2025-01-01,A,10,Red,bad\n2025-01-02,B,20,Blue,bad\n",
        "text/csv",
    ).run()
    _click(app, "Thiết lập làm sạch")
    _click(app, "Chạy làm sạch")
    app.radio[0].set_value("reports").run()
    _selectbox(app, "Loại báo cáo").set_value("sales").run()
    assert app.warning and "Chọn cột" in app.warning[0].value
    assert app.get("download_button")[0].proto.disabled
    assert all(not button.proto.disabled for button in app.get("download_button")[1:])
    assert "html" not in app.session_state["result"]["exports"]
    _selectbox(app, "Ngày đơn").set_value("d").run()
    _selectbox(app, "Mã đơn").set_value("k").run()
    _selectbox(app, "Doanh thu").set_value("invalid").run()
    assert "Không có dòng bán hàng hợp lệ" in app.warning[0].value
    assert app.get("download_button")[0].proto.disabled
    _selectbox(app, "Doanh thu").set_value("r").run()
    _selectbox(app, "Cột phân nhóm (tùy chọn)").set_value("g").run()
    assert not app.get("download_button")[0].proto.disabled
    assert (
        "Tổng doanh thu <strong>30.00</strong>"
        in (app.session_state["result"]["exports"]["html"])
    )
    app.radio[0].set_value("dashboard").run()
    app.date_input[0].set_value((date(2025, 1, 1), date(2025, 1, 1))).run()
    app.multiselect[0].set_value(["Blue"]).run()
    assert "Không có dòng bán hàng phù hợp" in app.info[0].value
    assert not app.exception and not app.error
    _click(app, "Xóa bộ lọc")
    assert app.multiselect[0].value == []
    assert app.date_input[0].value == (date(2025, 1, 1), date(2025, 1, 2))
