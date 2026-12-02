"""SOPRA — orchard-pest phenology models on MeteoSwiss data (Streamlit app).

Run:  streamlit run app.py
"""

from __future__ import annotations

import io

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from sopra.core import to_tidy
from sopra_app import meteo
from sopra_app.models import discover
from sopra_app.plots import model_figure

st.set_page_config(page_title="SOPRA", page_icon=":material/emoji_nature:", layout="wide")

SWISSTOPO = "https://wmts.geo.admin.ch/1.0.0/ch.swisstopo.pixelkarte-grau/default/current/3857/{z}/{x}/{y}.jpeg"
COLOURS = {"other": "#9a9a9a", "sopra": "#257de0", "selected": "#ec4647"}
DEFAULT_STATIONS = ["CGI"]
STATUS_ICON = {"ok": "✅", "partial": "⚠️", "missing": "❌"}


# ------------------------------------------------------------------ cached data
@st.cache_data(ttl=24 * 3600, show_spinner="Loading the MeteoSwiss station list…")
def load_stations() -> pd.DataFrame:
    return meteo.stations()


@st.cache_resource
def load_models():
    return discover()


@st.cache_data(ttl=600, show_spinner=False)
def download_plan(abbr: str, year: int) -> meteo.DownloadPlan:
    return meteo.plan_download(abbr, [year])


@st.cache_data(show_spinner=False, max_entries=500)
def run_model(code: str, abbr: str, year: int, data_version: str):
    """Daily output and data quality of one model × station × season (data_version
    = path + mtime of the local data, so a new download invalidates the cache)."""
    entry = load_models()[code]
    inp, quality = meteo.to_model_input(meteo.load(abbr, year), year, entry.needed)
    daily = entry.run(inp) if len(inp) else None
    return daily, quality


def data_version(abbr: str, year: int) -> str | None:
    p = meteo.local_path(abbr, year)
    return None if p is None else f"{p}:{p.stat().st_mtime_ns}"


stations = load_stations()
models = load_models()
by_abbr = stations.set_index("abbr")
if "stations" not in st.session_state:
    st.session_state.stations = [a for a in DEFAULT_STATIONS if a in by_abbr.index]


# ------------------------------------------------------------------ map clicks (before the widgets)
def _apply_map_click() -> None:
    event = st.session_state.get("map")
    points = (event or {}).get("selection", {}).get("points", []) if event else []
    clicked = tuple(sorted(p["customdata"][0] if isinstance(p.get("customdata"), list) else p.get("customdata")
                           for p in points if p.get("customdata") is not None))
    if clicked and clicked != st.session_state.get("_last_click"):
        sel = list(st.session_state.stations)
        for a in clicked:
            if a in sel:
                sel.remove(a)
            else:
                sel.append(a)
        st.session_state.stations = sel
    st.session_state._last_click = clicked


_apply_map_click()

# ------------------------------------------------------------------ sidebar
with st.sidebar:
    st.title(":material/emoji_nature: SOPRA")
    st.caption("Pest phenology models for orchards (Agroscope), driven by MeteoSwiss hourly data.")
    year = st.selectbox("Season", list(range(meteo.current_year(), meteo.first_year() - 1, -1)),
                        help="A season is a calendar year: the models start on 1 January.")
    order = stations.sort_values(["sopra", "name"], ascending=[False, True])["abbr"].tolist()
    st.multiselect(
        "Stations", order, key="stations",
        format_func=lambda a: f"{'★ ' if by_abbr.at[a, 'sopra'] else ''}{by_abbr.at[a, 'name']} ({a})",
        help="★ = SOPRA station (data 2020–2026 shipped with the app). You can also click stations on the map.")
    chosen_models = st.multiselect("Models", list(models), default=list(models),
                                   format_func=lambda c: models[c].title)
    st.divider()
    st.caption(f"Data: [MeteoSwiss](https://opendata.meteoswiss.ch) (CC BY 4.0) · "
               f"Map: © swisstopo · {len(models)} models")

selected = st.session_state.stations

# ------------------------------------------------------------------ map
def station_map() -> go.Figure:
    df = stations.copy()
    df["cat"] = "other"
    df.loc[df["sopra"], "cat"] = "sopra"
    df.loc[df["abbr"].isin(selected), "cat"] = "selected"
    fig = go.Figure()
    names = {"other": "MeteoSwiss station", "sopra": "SOPRA station", "selected": "selected"}
    for cat, size in (("other", 8), ("sopra", 11), ("selected", 14)):
        d = df[df["cat"] == cat]
        fig.add_trace(go.Scattermap(
            lat=d["lat"], lon=d["lon"], mode="markers", name=names[cat],
            marker=dict(size=size, color=COLOURS[cat]), customdata=d[["abbr"]].values,
            text=d["name"] + " (" + d["abbr"] + "), " + d["height"].fillna(0).astype(int).astype(str) + " m",
            hovertemplate="%{text}<extra></extra>"))
    fig.update_layout(
        map=dict(style="white-bg", center=dict(lat=46.82, lon=8.23), zoom=6.4,
                 layers=[dict(below="traces", sourcetype="raster", source=[SWISSTOPO],
                              sourceattribution="© swisstopo")]),
        height=420, margin=dict(l=0, r=0, t=0, b=0), clickmode="event+select",
        legend=dict(x=0.01, y=0.99, bgcolor="rgba(255,255,255,0.8)"))
    return fig


st.subheader("1 · Stations and season")
st.caption("Click a station on the map to add or remove it (or use the list in the sidebar).")
st.plotly_chart(station_map(), key="map", on_select="rerun", selection_mode="points",
 config={"scrollZoom": True, "displayModeBar": False})

if not selected:
    st.info("Select at least one station.")
    st.stop()
if not chosen_models:
    st.info("Select at least one model.")
    st.stop()

# ------------------------------------------------------------------ availability
rows, to_download = [], []
for a in selected:
    row = by_abbr.loc[a]
    status = meteo.availability(row, year)
    df = meteo.load(a, year)
    local = "—" if df is None else f"until {df.index.max():%d.%m.%Y %H:%M} UTC"
    stale = df is not None and meteo.is_stale(df, year)
    any_data = status["T_air"] != "missing"
    if any_data and (df is None or stale):
        to_download.append(a)
    if df is not None:   # judge from the data itself
        cov = meteo.coverage(df, year)
        runnable = [c for c in chosen_models if all(cov[v] >= meteo.MIN_COVERAGE for v in models[c].needed)]
    else:                # from the inventory
        runnable = [c for c in chosen_models if all(status[v] != "missing" for v in models[c].needed)]
    rows.append({"station": f"{row['name']} ({a})",
                 **{f"{v} ({p})": f"{STATUS_ICON[status[v]]} {status[v]}" for v, p in meteo.PARAMS.items()},
                 "local data": local + (" (out of date)" if stale else ""),
                 "models that can run": f"{len(runnable)}/{len(chosen_models)}"})
st.subheader(f"2 · Data availability, season {year}")
st.dataframe(pd.DataFrame(rows), hide_index=True)
st.caption("Status from the MeteoSwiss data inventory. Soil temperature is needed only by "
           + ", ".join(models[c].name for c in models if "T_soil" in models[c].needed) + ".")

if to_download:
    with st.spinner("Checking the MeteoSwiss files…"):
        plans = [download_plan(a, year) for a in to_download]
    total_mb = sum(p.total_bytes for p in plans) / 1e6
    secs = sum(p.seconds for p in plans)
    nfiles = sum(len(p.files) for p in plans)
    st.warning(
        f"**Data to download** for {', '.join(to_download)} ({year}): {nfiles} file(s), "
        f"about **{total_mb:.0f} MB**, roughly **{max(secs, 1):.0f} s** depending on your connection. "
        "Only the three model variables are kept on disk (a few hundred kB per season).")
    if st.button("⬇️ Download from MeteoSwiss", type="primary"):
        bar = st.progress(0.0, text="Starting…")
        grand = max(sum(p.total_bytes for p in plans), 1)
        offset = 0
        try:
            for p in plans:
                meteo.download(p, lambda f, msg, p=p, offset=offset:
                               bar.progress(min((offset + f * p.total_bytes) / grand, 1.0), text=msg))
                offset += p.total_bytes
        except Exception as exc:  # network errors: report and keep what was saved
            st.error(f"Download failed: {exc}")
        else:
            bar.progress(1.0, text="Done")
            st.rerun()

ready = [a for a in selected if meteo.local_path(a, year) is not None]
if not ready:
    st.info("No local data yet for the selected stations and season.")
    st.stop()

# ------------------------------------------------------------------ run
st.subheader("3 · Models")
config = (year, tuple(ready), tuple(chosen_models))
if st.button("▶️ Run models", type="primary"):
    st.session_state.run_config = config
if st.session_state.get("run_config") != config:
    st.caption(f"{len(chosen_models)} model(s) × {len(ready)} station(s) — press **Run models**.")
    st.stop()

results: dict[str, list] = {c: [] for c in chosen_models}
notes: dict[str, list[str]] = {c: [] for c in chosen_models}
bar = st.progress(0.0, text="Running…")
n = len(chosen_models) * len(ready)
for i, (a, c) in enumerate((a, c) for a in ready for c in chosen_models):
    bar.progress(i / n, text=f"{models[c].name} — {by_abbr.at[a, 'name']}")
    daily, q = run_model(c, a, year, data_version(a, year))
    label = f"{by_abbr.at[a, 'name']} ({a})"
    if daily is not None and q.expected and 1 - q.dropped_share < meteo.MIN_COVERAGE:
        notes[c].append(f"❌ {label}: not run — {', '.join(sorted(models[c].needed))} available for only "
                        f"{1 - q.dropped_share:.0%} of the season ({q.dropped} h missing).")
        continue
    if daily is None or daily.empty:
        notes[c].append(f"❌ {label}: no usable data for this model "
                        f"(needs {', '.join(sorted(models[c].needed))}).")
        continue
    results[c].append((label, year, daily))
    icon = "⚠️" if q.dropped_share > 0.01 else "✔️"
    notes[c].append(f"{icon} {label}: {q.summary()}.")
bar.empty()

tabs = st.tabs([models[c].name for c in chosen_models])
for tab, c in zip(tabs, chosen_models):
    with tab:
        e = models[c]
        st.markdown(f"**{e.title}** — {' '.join(e.spec.model.description.split()) if e.spec.model.description else ''}")
        for note in notes[c]:
            st.caption(note)
        if results[c]:
            st.plotly_chart(model_figure(e, results[c]), key=f"fig_{c}")
st.caption("Values are relative to the overwintering population (initial cohort ≈ 1). Colour = life stage; "
           "line style = generation (solid: overwintering, dashed: 1st, dotted: 2nd) or males (dash-dot).")

tidy = pd.concat([to_tidy(daily, c, label, yr) for c in chosen_models for label, yr, daily in results[c]],
                 ignore_index=True) if any(results.values()) else pd.DataFrame()
if not tidy.empty:
    buf = io.StringIO()
    tidy.to_csv(buf, index=False)
    st.download_button("Download results (CSV)", buf.getvalue(), file_name=f"sopra_{year}.csv", mime="text/csv")

with st.expander("Variables used (MeteoSwiss → model input)"):
    try:
        st.dataframe(meteo.parameter_descriptions(), hide_index=True)
    except Exception:
        st.write(meteo.PARAMS)
    st.markdown("Hour *h* of day *d* in the models ends at *h*:00 UTC+1 (as in the original SOPRA input files), "
                f"i.e. the MeteoSwiss value stamped (*h*−1):00 UTC. Gaps up to {meteo.MAX_GAP_HOURS} h are "
                "interpolated linearly; longer gaps are skipped by the models.")

vendored = (meteo.APP_DIR / "sopra" / "VENDORED.md")
if vendored.exists():
    commit = next((l.split("`")[1] for l in vendored.read_text().splitlines() if l.startswith("- commit")), "?")
    st.caption(f"SOPRA model core: commit {commit[:10]}")
