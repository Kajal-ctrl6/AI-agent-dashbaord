"""Black and emerald look, on top of the colours in .streamlit/config.toml."""
from __future__ import annotations

import html

import streamlit as st

_CSS = """
<style>
.stApp {background: radial-gradient(900px 420px at 78% -8%, rgba(0,217,149,.10), transparent 65%), #050807;}
[data-testid="stHeader"] {background: transparent;}
.block-container {padding-top: 2.4rem; padding-bottom: 4rem; max-width: 1380px;}
[data-testid="stSidebar"] {border-right: 1px solid #1E3329;}
h1,h2,h3 {letter-spacing: -.01em;}
[data-testid="stVerticalBlockBorderWrapper"], [data-testid="stExpander"] details, [class*="st-key-card-"] {
  background: linear-gradient(160deg, rgba(22,40,32,.78), rgba(16,28,23,.62)); backdrop-filter: blur(10px);
  border: 1px solid #1E3329 !important; border-radius: 16px !important;}
[class*="st-key-card-"] {padding: 1.1rem 1.25rem;}
[class*="st-key-card-"]:hover {border-color: rgba(0,217,149,.45) !important; box-shadow: 0 0 26px rgba(0,217,149,.08);}
.stButton button[kind="primary"], .stDownloadButton button[kind="primary"] {background: linear-gradient(135deg,#00D995,#00A86B); color:#04110C;
  border: 0; font-weight: 600; box-shadow: 0 4px 22px rgba(0,217,149,.22);}
.stButton button[kind="primary"]:hover, .stDownloadButton button[kind="primary"]:hover {filter: brightness(1.08); color:#04110C;}
.stButton button[kind="primary"]:disabled {filter: grayscale(.7) brightness(.6);}
[data-testid="stMetric"] {background:#101C17; border:1px solid #1E3329; border-radius:14px; padding:.8rem 1rem;}
[data-testid="stMetricLabel"] {color:#9AA9A1;}
.stTabs [data-baseweb="tab-list"] {gap: 6px;}
.bi-hero {padding: 2.2rem 2.2rem; border-radius: 22px; border:1px solid #1E3329; margin-bottom: 1.2rem;
  background: radial-gradient(520px 260px at 92% 10%, rgba(0,217,149,.22), transparent 70%), linear-gradient(150deg,#13241C,#0A120E);}
.bi-hero h1 {font-size: 2.35rem; line-height:1.15; margin:0 0 .6rem; padding:0; color:#F4F7F5;}
.bi-hero p {color:#9AA9A1; font-size:1.05rem; max-width: 640px; margin:0;}
.bi-tag {display:inline-block; font-size:.78rem; color:#00D995; border:1px solid rgba(0,217,149,.35); background:rgba(0,217,149,.08);
  border-radius:99px; padding:.18rem .7rem; margin-bottom:.8rem;}
.bi-steps {display:flex; gap:8px; margin:.2rem 0 1.4rem; flex-wrap:wrap;}
.bi-step {flex:1 1 130px; border-top:3px solid #1E3329; padding:.5rem .2rem 0; color:#9AA9A1; font-size:.86rem;}
.bi-step b {display:block; font-size:.74rem; font-weight:500;}
.bi-step.on {border-color:#00D995; color:#F4F7F5;} .bi-step.done {border-color:#00A86B;}
.bi-muted {color:#9AA9A1; font-size:.92rem;}
.bi-brand {font-weight:600; font-size:1.12rem; color:#F4F7F5;} .bi-brand span {color:#00D995;}
.bi-swatch {display:inline-block; width:22px; height:22px; border-radius:6px; margin-right:5px; border:1px solid rgba(255,255,255,.15);}
</style>
"""


def inject() -> None:
    st.html(_CSS)


def hero(tag: str, title: str, text: str) -> None:
    st.html(f'<div class="bi-hero"><span class="bi-tag">{html.escape(tag)}</span><h1>{html.escape(title)}</h1><p>{html.escape(text)}</p></div>')


def steps(names: list[str], current: int) -> None:
    cells = "".join(f'<div class="bi-step {"on" if i == current else "done" if i < current else ""}"><b>Step {i + 1}</b>{html.escape(n)}</div>'
                    for i, n in enumerate(names))
    st.html(f'<div class="bi-steps">{cells}</div>')


def muted(text: str) -> None:
    st.html(f'<div class="bi-muted">{html.escape(text)}</div>')


def swatches(colours: list[str]) -> None:
    st.html("".join(f'<span class="bi-swatch" style="background:{c}"></span>' for c in colours))
