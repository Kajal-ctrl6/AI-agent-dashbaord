"""Turn a ThemeSpec into a Power BI report theme (validated against Microsoft's theme schema)."""
from __future__ import annotations

import re

from dashboard.specification import THEMES_PALETTES, ThemeSpec

FONT = "Segoe UI"
FONT_BOLD = "Segoe UI Semibold"


def _rgb(h: str) -> tuple[int, int, int]:
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))  # type: ignore[return-value]


def mix(a: str, b: str, share_b: float) -> str:
    return "#" + "".join(f"{round(x * (1 - share_b) + y * share_b):02X}" for x, y in zip(_rgb(a), _rgb(b)))


def luminance(h: str) -> float:
    c = [v / 255 for v in _rgb(h)]
    c = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def contrast(a: str, b: str) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def custom_theme(accent: str, background: str | None = None, mode: str = "dark") -> ThemeSpec:
    """Build a readable theme around one or two chosen colours."""
    accent = accent.upper()
    if background:
        mode = "dark" if luminance(background) < 0.2 else "light"
    if mode == "dark":
        bg = background or mix(accent, "#000000", 0.95)
        base = ThemeSpec(name="Custom", mode="dark", background=bg, card=mix(bg, "#FFFFFF", 0.06), accent=accent,
                         accent2=mix(accent, "#000000", 0.25), text="#F5F7F7", muted=mix(bg, "#FFFFFF", 0.62),
                         border=mix(bg, "#FFFFFF", 0.16))
    else:
        bg = background or mix(accent, "#FFFFFF", 0.94)
        while contrast(accent, "#FFFFFF") < 3:
            accent = mix(accent, "#000000", 0.12)
        base = ThemeSpec(name="Custom", mode="light", background=bg, card="#FFFFFF", accent=accent,
                         accent2=mix(accent, "#000000", 0.2), text="#14201B", muted="#5A6762",
                         border=mix(bg, "#000000", 0.12))
    # The chosen colour first, then the checked palette without the hue closest to it.
    pool = THEMES_PALETTES["Dark Blue" if mode == "dark" else "Light Blue"]
    near = min(pool, key=lambda c: sum((x - y) ** 2 for x, y in zip(_rgb(c), _rgb(accent))))
    base.palette = [accent] + [c for c in pool if c != near][:7]
    return base


def _fill(c: str) -> dict:
    return {"solid": {"color": c}}


def theme_name(t: ThemeSpec) -> str:
    return "BIAgent" + re.sub(r"\W+", "", t.name)


def build_theme(t: ThemeSpec) -> dict:
    grid = mix(t.card, t.text, 0.12)
    axis = [{"labelColor": _fill(t.muted), "fontFamily": FONT, "fontSize": 9, "showAxisTitle": False,
             "gridlineColor": _fill(grid)}]
    value_axis = [{**axis[0], "gridlineShow": True}]
    legend = [{"show": True, "position": "Top", "labelColor": _fill(t.muted), "fontSize": 9, "showTitle": False}]
    cartesian = {"categoryAxis": [{**axis[0], "gridlineShow": False}], "valueAxis": value_axis, "legend": legend}
    table_common = {
        "grid": [{"gridHorizontal": True, "gridHorizontalColor": _fill(grid), "gridVertical": False,
                  "outlineColor": _fill(grid), "rowPadding": 4, "textSize": 9}],
        "columnHeaders": [{"fontColor": _fill(t.accent), "backColor": _fill(mix(t.card, t.text, 0.05)),
                           "fontFamily": FONT_BOLD, "fontSize": 9}],
        "values": [{"fontColorPrimary": _fill(t.text), "backColorPrimary": _fill(t.card),
                    "fontColorSecondary": _fill(t.text), "backColorSecondary": _fill(mix(t.card, t.text, 0.03)),
                    "fontSize": 9}],
    }
    total = [{"fontColor": _fill(t.text), "backColor": _fill(mix(t.card, t.text, 0.05))}]
    return {
        "name": theme_name(t),
        "dataColors": t.palette,
        "background": t.card,
        "foreground": t.text,
        "tableAccent": t.accent,
        "foregroundNeutralSecondary": t.muted,
        "backgroundLight": mix(t.card, t.text, 0.06),
        "backgroundNeutral": t.border,
        "good": t.accent, "neutral": "#E0A93B", "bad": "#E0584C",
        "maximum": t.accent, "center": "#E0A93B", "minimum": mix(t.card, t.accent, 0.25),
        "hyperlink": t.accent,
        "textClasses": {
            "title": {"color": t.text, "fontFace": FONT_BOLD, "fontSize": 11},
            "label": {"color": t.muted, "fontFace": FONT, "fontSize": 9},
            "callout": {"color": t.text, "fontFace": FONT_BOLD, "fontSize": 24},
            "header": {"color": t.text, "fontFace": FONT_BOLD, "fontSize": 11},
        },
        "visualStyles": {
            "*": {"*": {
                "background": [{"show": True, "color": _fill(t.card), "transparency": 0}],
                "border": [{"show": True, "color": _fill(t.border), "radius": 12}],
                "title": [{"show": True, "fontColor": _fill(t.text), "fontFamily": FONT_BOLD, "fontSize": 11,
                           "alignment": "left", "titleWrap": True}],
                "visualHeader": [{"show": True, "background": _fill(t.card), "foreground": _fill(t.muted),
                                  "border": _fill(t.border), "transparency": 0}],
                "visualTooltip": [{"background": _fill(mix(t.card, t.text, 0.08)), "titleFontColor": _fill(t.muted),
                                   "valueFontColor": _fill(t.text)}],
                "padding": [{"top": 8, "bottom": 8, "left": 10, "right": 10}],
            }},
            "page": {"*": {
                "background": [{"color": _fill(t.background), "transparency": 0}],
                "outspace": [{"color": _fill(t.background), "transparency": 0}],
                "outspacePane": [{"backgroundColor": _fill(t.card), "foregroundColor": _fill(t.text),
                                  "borderColor": _fill(t.border), "inputBoxColor": _fill(mix(t.card, t.text, 0.08))}],
                "filterCard": [{"$id": i, "backgroundColor": _fill(mix(t.card, t.text, 0.04)),
                                "foregroundColor": _fill(t.text), "borderColor": _fill(t.border),
                                "inputBoxColor": _fill(mix(t.card, t.text, 0.08))} for i in ("Applied", "Available")],
            }},
            "textbox": {"*": {"background": [{"show": False}], "border": [{"show": False}], "title": [{"show": False}],
                              "padding": [{"top": 0, "bottom": 0, "left": 4, "right": 0}]}},
            "slicer": {"*": {
                "title": [{"show": False}],
                "header": [{"show": True, "fontColor": _fill(t.muted), "textSize": 9, "fontFamily": FONT}],
                "items": [{"fontColor": _fill(t.text), "background": _fill(mix(t.card, t.text, 0.05)),
                           "textSize": 10, "fontFamily": FONT}],
                "date": [{"fontColor": _fill(t.text), "background": _fill(mix(t.card, t.text, 0.05)), "textSize": 9}],
                "numericInputStyle": [{"fontColor": _fill(t.text), "background": _fill(mix(t.card, t.text, 0.05))}],
                "slider": [{"show": True, "color": _fill(t.accent)}],
            }},
            "lineChart": {"*": {**cartesian, "lineStyles": [{"strokeWidth": 3, "showMarker": False}]}},
            "areaChart": {"*": {**cartesian, "lineStyles": [{"strokeWidth": 3}]}},
            **{v: {"*": cartesian} for v in ("clusteredBarChart", "barChart", "clusteredColumnChart", "columnChart",
                                            "lineClusteredColumnComboChart", "scatterChart")},
            **{v: {"*": {"legend": [{**legend[0], "position": "RightCenter"}],
                         "labels": [{"show": True, "color": _fill(t.text), "fontSize": 9}]}}
               for v in ("donutChart", "pieChart")},
            "gauge": {"*": {"calloutValue": [{"show": True, "color": _fill(t.text)}],
                            "labels": [{"show": True, "color": _fill(t.muted)}]}},
            "tableEx": {"*": {**table_common, "total": total}},
            "pivotTable": {"*": {**table_common, "rowHeaders": [{"fontColor": _fill(t.text), "backColor": _fill(t.card), "fontSize": 9}],
                                 "rowTotal": total, "columnTotal": total}},
        },
    }
