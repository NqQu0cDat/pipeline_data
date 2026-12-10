# Repository Guidelines

## Project Structure

- `app.py` owns the Vietnamese Streamlit interface, navigation, and session state. The theme lives in `.streamlit/config.toml` and scoped styles in `assets/workspace.css`.
- `src/` contains loading, profiling, cleaning, sales analytics, charting, reporting, and DuckDB storage. The offline HTML reports share a base in `templates/`.
- `tests/` contains pytest tests and Streamlit workflow checks. `scripts/generate_sample_data.py` generates the synthetic demo dataset in `sample_data/`.

## Local Development

Run these commands from the project root with Python 3.11 or newer.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Open `http://127.0.0.1:8501`. Restart Streamlit after changing the theme config. Run `python scripts/generate_sample_data.py` to regenerate the demo CSV.

## Coding Style

Use four-space indentation, PEP 8 conventions, and `snake_case` for Python modules, functions, and variables. Add type hints and docstrings to public functions. Keep data transformations in `src/` and UI orchestration in `app.py`. Preserve Vietnamese labels and actionable error messages. No formatter or linter is configured in this checkout.

## Streamlit UI and Charts

- Use native Streamlit widgets, `.streamlit/config.toml` for light and dark palettes, and `assets/workspace.css` for scoped overrides. Load only the local stylesheet through `st.markdown` with `unsafe_allow_html=True`. Keep uploaded content out of that HTML path.
- Use theme colors for custom surfaces and text, relative units for UI text, and visible keyboard focus. Aim for at least 4.5:1 contrast for normal text in both appearances. Preserve narrow-layout stacking and the browser's reduced-motion and increased-contrast preferences.
- Keep shared Plotly styling in `src/charts.py`. Use `chart_template()` with the active Streamlit appearance for dashboard rendering and its light default for standalone HTML reports. Add readable axis labels and units where applicable, describe key findings in text, and use patterns or values to distinguish data without depending on color or hover.
- Write concise Vietnamese labels that describe the action. For empty states and errors, explain what happened and give the next step when one is available.

## Testing

Run `python -m pytest -q` for the full suite, `python -m pytest -q tests/test_cleaner.py` for cleaning changes, or `python -m pytest -q tests/test_outputs.py` for chart, report, and Streamlit workflow checks. Name files `test_*.py` and functions `test_*`. Add regression coverage for behavior changes. Use temporary DuckDB paths in tests. For visual changes, check the affected screens in a browser at desktop and narrow widths in both light and dark modes. Streamlit AppTest checks workflow behavior, while browser checks cover layout, contrast, and keyboard focus.

## Keep the README Current

- Before finishing any project change, compare the change with the root `README.md`. Update the affected sections in the same change whenever setup, dependencies, commands, UI navigation, supported inputs and outputs, processing defaults, report behavior, storage, limits, or the documented project structure change.
- Keep the README in Vietnamese and useful to a first-time repository visitor. Verify claims against the implementation and tests, keep the demo steps reproducible with synthetic data, and check edited commands and relative links.
- Documentation updates are part of the change. Internal refactors that leave the README accurate need no rewrite.

## Commits and Pull Requests

Use short, imperative commit subjects such as `Preserve dashboard filters during navigation`. In pull requests, summarize the behavior change, list the checks run, link any relevant issue, and attach screenshots for visual changes.

## Local Data

Use synthetic data in examples, tests, and screenshots. Keep uploaded files, exported results, `data/pipeline.db`, and virtual environments out of version control. The app and generated HTML reports should work without external services.
