"""Interactive charts: one figure per model, one row per station (stacked vertically).

Encoding (the same in every model, so curves are read the same way everywhere):
  colour = life stage (pupae, adults, eggs, larvae, diapause / cumulative counts)
  dash   = generation: overwintering = solid, gen. 1 = dash, gen. 2 = dot;
           males (…_m) = dash-dot
"""

from __future__ import annotations

import re

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from .models import ModelEntry

# categorical palette, fixed order (validated default palette, light mode)
STAGE_COLOURS = {
    "pupae": "#257de0",     # blue
    "adults": "#f47230",    # orange
    "eggs": "#00b894",      # aqua
    "larvae": "#6a4ce2",    # violet
    "diapause": "#ec4647",  # red
    "other": "#f2a600",     # yellow
}
STAGE_ORDER = list(STAGE_COLOURS)


def stage_of(output: str) -> str:
    o = output.lower()
    if o.startswith("diap"):
        return "diapause"
    if o.startswith("pup"):
        return "pupae"
    if o.startswith(("adu", "egglay")):
        return "adults" if o.startswith("adu") else "eggs"
    if o.startswith("egg"):
        return "eggs"
    if o.startswith(("lar", "juv")):
        return "larvae"
    return "other"


def dash_of(output: str) -> str:
    if re.search(r"_m(_|$)", output):
        return "dashdot"
    m = re.search(r"(\d)(cum)?$", output.split("_")[0])
    gen = m.group(1) if m else "0"
    return {"1": "dash", "2": "dot"}.get(gen, "solid")


def season_dates(daily: pd.DataFrame, year: int) -> pd.DatetimeIndex:
    return pd.Timestamp(year, 1, 1) + pd.to_timedelta(daily["day"].astype(int) - 1, unit="D")


def model_figure(entry: ModelEntry, runs: list[tuple[str, int, pd.DataFrame]]) -> go.Figure:
    """runs: (station label, year, daily output) — one subplot row per run."""
    n = len(runs)
    fig = make_subplots(rows=n, cols=1, shared_xaxes=False, vertical_spacing=min(0.08, 0.3 / max(n, 1)),
                        subplot_titles=[f"{label} — {year}" for label, year, _ in runs])
    outputs = [c for c in runs[0][2].columns if c != "day"] if runs else []
    gen_order = {"solid": 0, "dashdot": 1, "dash": 2, "dot": 3}
    outputs.sort(key=lambda o: (STAGE_ORDER.index(stage_of(o)), gen_order[dash_of(o)], o))
    for i, (_, year, daily) in enumerate(runs, start=1):
        x = season_dates(daily, year)
        for o in outputs:
            if o not in daily:
                continue
            cum = o in entry.cumulative
            fig.add_trace(go.Scatter(
                x=x, y=daily[o], mode="lines", name=entry.label(o), legendgroup=o, showlegend=(i == 1),
                line=dict(color=STAGE_COLOURS[stage_of(o)], width=2, dash=dash_of(o)),
                opacity=0.75 if cum else 1.0,
                hovertemplate="%{y:.3f}",
            ), row=i, col=1)
        fig.update_yaxes(title_text="relative abundance", rangemode="tozero", row=i, col=1)
        fig.update_xaxes(tickformat="%d %b", dtick="M1", row=i, col=1,
                         range=[pd.Timestamp(year, 1, 1), pd.Timestamp(year, 12, 31)])
    fig.update_layout(
        height=120 + 320 * n, hovermode="x unified", margin=dict(l=10, r=10, t=50, b=10),
        legend=dict(yanchor="top", y=1.0, groupclick="togglegroup", title_text="click to show / hide"),
        xaxis_hoverformat="%d %b",
    )
    for i in range(1, n + 1):
        fig.update_xaxes(hoverformat="%d %b %Y", row=i, col=1)
    return fig
