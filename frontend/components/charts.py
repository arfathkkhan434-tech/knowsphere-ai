"""Plotly chart helpers.

Palette: validated categorical slots (violet, orange, aqua) - see the dataviz
validator run in DEVELOPMENT_PROGRESS.md. Single-series charts use slot 1.
Every chart offers a "View data" table because two light-mode slots sit below
3:1 contrast against white. One y-axis per chart, thin marks, recessive grid.
"""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

SERIES = ["#6a4ce2", "#f47230", "#00b894"]
_FONT = dict(family="Inter, Segoe UI, system-ui, sans-serif", size=12)


def _layout(fig: go.Figure, title: str | None, height: int, legend: bool) -> go.Figure:
    fig.update_layout(
        title=dict(text=title, x=0, y=0.98, yanchor="top", yref="container", font=dict(size=14))
        if title else None,
        height=height + (24 if legend else 0),
        margin=dict(l=8, r=8, t=(40 if title else 8) + (28 if legend else 0), b=8),
        font=_FONT,
        showlegend=legend,
        legend=dict(orientation="h", yanchor="bottom", y=1.03, x=0, title=None),
        hoverlabel=dict(font_size=12),
        bargap=0.35,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
    )
    fig.update_xaxes(showgrid=False, ticks="outside", ticklen=4)
    fig.update_yaxes(gridcolor="rgba(148,163,184,0.18)", zeroline=False, rangemode="tozero")
    return fig


def _show(fig: go.Figure, df: pd.DataFrame, key: str) -> None:
    st.plotly_chart(fig, width="stretch", theme="streamlit", key=f"chart-{key}",
                    config={"displayModeBar": False})
    with st.expander("View data"):
        st.dataframe(df, hide_index=True, width="stretch")


def time_series(df: pd.DataFrame, x: str, series: dict[str, str], *, title: str | None = None,
                key: str, height: int = 280, area: bool = False) -> None:
    """Daily values as columns (max 3 series, grouped). series maps column -> display name.

    Daily counts are discrete and often sparse, so columns read more honestly than
    an interpolated line. `area` is accepted for backwards compatibility.
    """
    fig = go.Figure()
    for i, (col, name) in enumerate(list(series.items())[:3]):
        fig.add_trace(go.Bar(
            x=df[x], y=df[col], name=name,
            marker=dict(color=SERIES[i], cornerradius=4, line=dict(width=0)),
            hovertemplate="%{x|%d %b}: <b>%{y:,}</b><extra>" + name + "</extra>",
        ))
    fig.update_layout(barmode="group", bargroupgap=0.08, hovermode="x unified")
    fig.update_xaxes(tickformat="%d %b")
    _show(_layout(fig, title, height, legend=len(series) > 1), df[[x, *series.keys()]], key)


def bar(df: pd.DataFrame, label: str, value: str, *, title: str | None = None, key: str,
        height: int = 280, horizontal: bool = True, value_name: str = "Count") -> None:
    if horizontal:
        df = df.sort_values(value)
        trace = go.Bar(x=df[value], y=df[label], orientation="h", marker=dict(color=SERIES[0], cornerradius=4),
                       text=df[value], textposition="outside", cliponaxis=False,
                       hovertemplate="%{y}: <b>%{x:,}</b><extra></extra>")
    else:
        trace = go.Bar(x=df[label], y=df[value], marker=dict(color=SERIES[0], cornerradius=4),
                       hovertemplate="%{x}: <b>%{y:,}</b><extra></extra>")
    fig = _layout(go.Figure(trace), title, height, legend=False)
    if horizontal:
        fig.update_xaxes(showgrid=True, gridcolor="rgba(148,163,184,0.18)", rangemode="tozero")
        fig.update_yaxes(showgrid=False)
    _show(fig, df[[label, value]].rename(columns={value: value_name}), key)
