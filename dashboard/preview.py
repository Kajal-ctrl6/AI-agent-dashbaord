"""Interactive preview: the same data, layout and colours as the Power BI report, drawn with Plotly.

No Streamlit in here, so the figures can be tested on their own.
"""
from __future__ import annotations

import html

import pandas as pd
import plotly.graph_objects as go

from dashboard.measures import chart_data, evaluate, format_value
from dashboard.specification import ChartSpec, DashboardSpec, FilterSpec, MeasureSpec, SlicerSpec
from powerbi.theme_generator import mix

FONT = "Segoe UI, Inter, system-ui, sans-serif"
MAX_TABLE_ROWS = 500


def selection_filters(spec: DashboardSpec, chosen: dict[str, list]) -> list[FilterSpec]:
    """Turn slicer choices {slicer id: values} into filters."""
    out = []
    for s in spec.slicers:
        v = [str(x) for x in chosen.get(s.id, [])]
        if s.mode == "range" and len(v) == 2:
            out.append(FilterSpec(column=s.column, date_part=s.date_part, operator="between", values=v))
        elif s.mode != "range" and v:
            out.append(FilterSpec(column=s.column, date_part=s.date_part, operator="in", values=v))
    return out


def slicer_options(s: SlicerSpec, df: pd.DataFrame) -> list[str]:
    from dashboard.measures import MONTHS, slicer_values
    v = slicer_values(df[s.column], s.date_part) if s.date_part else df[s.column]
    vals = list(v.dropna().unique())
    if s.date_part == "month":
        return [m for m in MONTHS if m in vals]
    return [str(x) for x in sorted(vals, key=lambda x: (isinstance(x, str), x))]


def kpi_html(spec: DashboardSpec, names: list[str], df: pd.DataFrame, base: pd.DataFrame) -> str:
    t, compact = spec.theme, spec.layout.compact_kpis
    cells = []
    for n in names:
        m = spec.measure(n)
        value = format_value(evaluate(m, spec, df, base), m, spec.currency_symbol)
        cells.append(
            f'<div style="background:{t.card};border:1px solid {t.border};border-radius:12px;padding:{"8px 14px" if compact else "14px 18px"};min-width:0">'
            f'<div style="color:{t.muted};font-size:{12 if compact else 13}px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{html.escape(n)}</div>'
            f'<div style="color:{t.accent};font-weight:600;font-size:{20 if compact else 28}px;line-height:1.3">{html.escape(value)}</div></div>')
    return (f'<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax({120 if compact else 150}px,1fr));gap:12px;'
            f'font-family:{FONT};margin-bottom:12px">{"".join(cells)}</div>')


def title_html(spec: DashboardSpec) -> str:
    t = spec.theme
    return (f'<div style="font-family:{FONT};margin-bottom:12px"><div style="color:{t.text};font-size:26px;font-weight:600;line-height:1.25">'
            f'{html.escape(spec.title)}</div><div style="color:{t.muted};font-size:13px">{html.escape(spec.subtitle)}</div></div>')


def table_frame(ch: ChartSpec, spec: DashboardSpec, df: pd.DataFrame, base: pd.DataFrame) -> pd.DataFrame:
    """The rows of a table or matrix, formatted like the report."""
    data = chart_data(ch, spec, df, base)
    if ch.columns:
        if spec.date_column in data.columns:
            data = data.sort_values(spec.date_column, ascending=False)
        return data.head(MAX_TABLE_ROWS)
    if ch.dimension == spec.date_column and ch.dimension in data:
        data[ch.dimension] = _date_labels(data[ch.dimension], ch.date_grain)
    ms = {n: spec.measure(n) for n in ch.measures}
    for n, m in ms.items():
        data[n] = [format_value(v, m, spec.currency_symbol, short=False) for v in data[n]]
    if ch.chart_type == "matrix" and ch.series and len(data):
        out = data.pivot(index=ch.dimension, columns=ch.series, values=ch.measures)
        out.columns = [str(c[1]) if len(ch.measures) == 1 else f"{c[1]} · {c[0]}" for c in out.columns]
        return out.fillna("–").reset_index()
    return data.head(MAX_TABLE_ROWS)


def _date_labels(s: pd.Series, grain: str | None) -> list[str]:
    if grain == "year":
        return [str(int(v)) for v in s]
    if grain == "month_name":
        return [str(v) for v in s]
    if grain == "quarter":
        return [f"Q{(v.month - 1) // 3 + 1} {v.year}" for v in s]
    return [f"{v:%b %Y}" if grain == "month" else f"{v:%d %b %Y}" for v in s]


def _axis(m: MeasureSpec, symbol: str) -> dict:
    if m.format == "percent":
        return {"tickformat": ".0%"}
    return {"tickformat": "~s", "tickprefix": symbol if m.format == "currency" else ""}


def figure(ch: ChartSpec, spec: DashboardSpec, df: pd.DataFrame, base: pd.DataFrame, height: int = 300) -> go.Figure | None:
    """A Plotly figure, or None when the current filters leave no rows."""
    t, sym = spec.theme, spec.currency_symbol
    data = chart_data(ch, spec, df, base)
    ms = [m for m in (spec.measure(n) for n in ch.measures) if m]
    fig = go.Figure()
    grid = mix(t.card, t.text, 0.12)
    fig.update_layout(
        height=height, margin=dict(l=12, r=16, t=48, b=10), paper_bgcolor=t.card, plot_bgcolor=t.card, colorway=t.palette,
        font=dict(family=FONT, color=t.muted, size=12), barcornerradius=4, bargap=0.28,
        title=dict(text=html.escape(ch.title), font=dict(color=t.text, size=15), x=0.02, y=0.97, yanchor="top"),
        hoverlabel=dict(bgcolor=mix(t.card, t.text, 0.1), font=dict(color=t.text), bordercolor=t.border),
        legend=dict(orientation="h", y=1.0, yanchor="bottom", x=0, font=dict(color=t.muted)))
    fig.update_xaxes(showgrid=False, zeroline=False, linecolor=grid, automargin=True)
    fig.update_yaxes(gridcolor=grid, zeroline=False, automargin=True)
    if not ms or data.empty:
        return None

    def shown(m: MeasureSpec, s: pd.Series, short: bool = True) -> list[str]:
        return [format_value(v, m, sym, short) for v in s]

    kind, dim, m = ch.chart_type, ch.dimension, ms[0]
    if kind == "gauge":
        v = float(data[m.name].iloc[0])
        goal = float(data[ms[1].name].iloc[0]) if len(ms) > 1 else None
        top = 1 if m.format == "percent" and v <= 1 else max(v, goal or 0) * 2 or 1
        fig.add_trace(go.Indicator(mode="gauge", value=v, gauge=dict(axis=dict(range=[min(0, v), top], tickcolor=t.muted, **_axis(m, sym)),
                                   bar=dict(color=t.accent, thickness=1), bgcolor=grid, borderwidth=0,
                                   **({"threshold": dict(line=dict(color=t.text, width=2), value=goal, thickness=0.9)} if goal else {}))))
        fig.add_annotation(text=format_value(v, m, sym), x=0.5, y=0.12, showarrow=False, font=dict(size=28, color=t.text))
        return fig

    is_time = dim == spec.date_column
    x = _date_labels(data[dim], ch.date_grain) if is_time and ch.date_grain in ("year", "month_name", "quarter") else data[dim]
    x = pd.Series(x, index=data.index)
    if not is_time:
        x = x.astype(str)
    tip = "%{customdata}"

    if kind in ("pie", "donut"):
        if (data[m.name].fillna(0) < 0).any():
            fig.add_annotation(text="Some groups are negative, so shares<br>cannot be shown. Use a bar chart.", showarrow=False, font=dict(color=t.text, size=13))
            fig.update_xaxes(visible=False)
            fig.update_yaxes(visible=False)
            return fig
        fig.add_trace(go.Pie(labels=x, values=data[m.name], hole=0.62 if kind == "donut" else 0, sort=False, direction="clockwise",
                             marker=dict(colors=[t.palette[i % len(t.palette)] for i in range(len(x))], line=dict(color=t.card, width=2)),
                             customdata=shown(m, data[m.name]), hovertemplate="%{label}<br>" + tip + " (%{percent})<extra></extra>",
                             texttemplate="%{percent:.1%}", textposition="outside", automargin=True, textfont=dict(color=t.text)))
        fig.update_layout(legend=dict(orientation="v", x=1.02, y=0.5, yanchor="middle"))
        return fig
    if kind == "scatter":
        b = ms[1]
        size = None
        if len(ms) > 2:
            v = data[ms[2].name].clip(lower=0).fillna(0).astype(float)
            size = 9 + 26 * (v / (v.max() or 1)) ** 0.5
        groups = data.groupby(ch.series, sort=False) if ch.series else [(None, data)]
        for name, part in groups:
            fig.add_trace(go.Scatter(x=part[m.name], y=part[b.name], mode="markers", name=str(name) if name is not None else "", text=x.loc[part.index],
                                     showlegend=name is not None, marker=dict(size=10 if size is None else size.loc[part.index], line=dict(color=t.card, width=2)),
                                     customdata=list(zip(shown(m, part[m.name]), shown(b, part[b.name]))),
                                     hovertemplate=f"<b>%{{text}}</b><br>{m.name}: %{{customdata[0]}}<br>{b.name}: %{{customdata[1]}}<extra></extra>"))
        fig.update_xaxes(title=m.name, showgrid=True, gridcolor=grid, **_axis(m, sym))
        fig.update_yaxes(title=b.name, **_axis(b, sym))
        return fig

    # Cartesian charts: one trace per series value or per measure.
    if ch.series:
        traces = [(str(k), m, part) for k, part in data.groupby(ch.series, sort=True)]
        traces.sort(key=lambda tr: tr[0] == "(Blank)")
        if len(traces) > len(t.palette):
            traces = traces[:len(t.palette)]
    else:
        traces = [(x_.name, x_, data) for x_ in ms]
    horizontal = kind in ("bar", "stacked_bar")
    for i, (name, meas, part) in enumerate(traces):
        cat, val, lab = x.loc[part.index], part[meas.name], shown(meas, part[meas.name])
        common = dict(name=name, customdata=lab, showlegend=len(traces) > 1,
                      hovertemplate=("%{y}" if horizontal else "%{x}") + f"<br>{html.escape(name)}: {tip}<extra></extra>")
        as_line = kind in ("line", "area") or kind == "combo" and i > 0
        if as_line:
            fig.add_trace(go.Scatter(x=cat, y=val, mode="lines" if len(cat) > 2 else "lines+markers", line=dict(width=2.5, color=t.palette[i % 8]),
                                     fill="tozeroy" if kind == "area" and not ch.series else "tonexty" if kind == "area" else None,
                                     stackgroup="one" if kind == "area" and ch.series else None, yaxis="y2" if kind == "combo" else "y", **common))
        else:
            label = lab if kind in ("bar", "column") and len(traces) == 1 and len(cat) <= 20 else None
            fig.add_trace(go.Bar(x=val if horizontal else cat, y=cat if horizontal else val, orientation="h" if horizontal else "v",
                                 marker=dict(color=t.palette[i % 8], line=dict(color=t.card, width=1 if ch.series else 0)), text=label, textposition="outside",
                                 textfont=dict(color=t.text), cliponaxis=False, **common))
    if horizontal:
        fig.update_xaxes(showgrid=True, gridcolor=grid, **_axis(m, sym))
        fig.update_yaxes(showgrid=False, type="category", autorange="reversed")
        if len(traces) == 1:
            fig.update_layout(margin=dict(r=56))
    else:
        fig.update_yaxes(**_axis(m, sym))
        if not is_time or ch.date_grain in ("year", "month_name", "quarter"):
            fig.update_xaxes(type="category")
        if kind in ("line", "area"):
            fig.update_layout(hovermode="x unified")
    if kind == "combo":
        fig.update_layout(yaxis2=dict(overlaying="y", side="right", showgrid=False, zeroline=False, **_axis(ms[1], sym)))
    fig.update_layout(barmode="stack" if kind.startswith("stacked") or ch.series else "group")
    return fig
