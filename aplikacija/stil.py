"""Vizuelni stil aplikacije: boje, zajednički CSS i mali HTML blokovi.

Paleta prati prezentaciju sa odbrane (tamna petrolej plava, tirkizni akcenat),
a prioriteti imaju stalne boje da se odluka vidi na prvi pogled.
"""

from __future__ import annotations

import html

import streamlit as st

TIRKIZNA = "#3FB8AF"
TEKST = "#E6EEEF"
PRIGUSENO = "#9FB4B7"
POVRSINA = "#15333A"
IVICA = "#2B4B52"

SISTEM_BOJA = {"rule_based": "#9AA9AD", "direct_llm": "#E0A04A", "agentic": "#3FB8AF"}
SISTEM_SLOVO = {"rule_based": "A", "direct_llm": "B", "agentic": "C"}

PRIORITET_BOJA = {"low": "#4CC38A", "medium": "#58A6FF", "high": "#E0A04A", "critical": "#F0616D"}

CSS = f"""
<style>
.block-container {{ padding-top: 3.2rem; max-width: 1400px; }}
h1, h2, h3 {{ letter-spacing: -0.01em; }}

.hero {{
  background: linear-gradient(135deg, #14525A 0%, #10353C 55%, #0E2429 100%);
  border: 1px solid {IVICA}; border-radius: 18px; padding: 30px 34px; margin-bottom: 1.2rem;
}}
.hero .oznaka {{ color: #8FD8D2; font-weight: 700; letter-spacing: .14em; font-size: .8rem; }}
.hero h1 {{ color: #FFFFFF; font-size: 2.3rem; font-weight: 800; margin: .3rem 0 .5rem 0; padding: 0; }}
.hero p {{ color: #C9DADC; font-size: 1.08rem; margin: 0; max-width: 60rem; }}

.kpi {{
  background: {POVRSINA}; border: 1px solid {IVICA}; border-radius: 14px; padding: 16px 20px; height: 100%;
}}
.kpi .naziv {{ color: {PRIGUSENO}; font-size: .9rem; font-weight: 600; }}
.kpi .vrednost {{ font-size: 2.3rem; font-weight: 800; line-height: 1.15; margin-top: 4px; }}
.kpi .opis {{ color: {PRIGUSENO}; font-size: .85rem; margin-top: 2px; }}

.sistem-zaglavlje {{ display: flex; align-items: center; gap: 12px; margin-bottom: 6px; }}
.slovo {{
  width: 42px; height: 42px; border-radius: 50%; display: inline-flex; align-items: center;
  justify-content: center; font-weight: 800; font-size: 1.25rem; color: #0E2429; flex: none;
}}
.sistem-zaglavlje .ime {{ font-weight: 700; font-size: 1.15rem; color: {TEKST}; }}
.sistem-zaglavlje .pod {{ color: {PRIGUSENO}; font-size: .85rem; }}

.cip {{
  display: inline-block; padding: 3px 12px; border-radius: 999px; font-weight: 700; font-size: .95rem;
  border: 1px solid transparent;
}}
.odluka {{ display: grid; grid-template-columns: auto 1fr; gap: 8px 14px; align-items: center; margin: 8px 0 12px 0; }}
.odluka .lbl {{ color: {PRIGUSENO}; font-size: .9rem; }}
.status {{ border-radius: 10px; padding: 8px 12px; font-weight: 600; margin-bottom: 10px; }}

table.poredjenje {{ width: 100%; border-collapse: collapse; font-size: .98rem; }}
table.poredjenje th {{ text-align: left; color: {PRIGUSENO}; font-weight: 600; padding: 8px 10px; border-bottom: 1px solid {IVICA}; }}
table.poredjenje td {{ padding: 9px 10px; border-bottom: 1px solid {IVICA}; }}
table.poredjenje tr.razlika td:first-child {{ color: #E0A04A; font-weight: 700; }}

div[data-testid="stTabs"] button p {{ font-size: 1.02rem; font-weight: 600; }}
</style>
"""


def primeni() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def e(t: object) -> str:
    return html.escape(str(t))


def cip(tekst: str, boja: str) -> str:
    return (
        f'<span class="cip" style="color:{boja};background:{boja}22;border-color:{boja}55">{e(tekst)}</span>'
    )


def hero(oznaka: str, naslov: str, podnaslov: str) -> None:
    st.html(f'<div class="hero"><div class="oznaka">{e(oznaka)}</div><h1>{e(naslov)}</h1><p>{e(podnaslov)}</p></div>')


def kpi(naziv: str, vrednost: str, boja: str = TEKST, opis: str = "") -> str:
    return (
        f'<div class="kpi"><div class="naziv">{e(naziv)}</div>'
        f'<div class="vrednost" style="color:{boja}">{e(vrednost)}</div>'
        f'<div class="opis">{e(opis)}</div></div>'
    )


def zaglavlje_sistema(sistem: str, ime: str, pod: str = "") -> str:
    boja = SISTEM_BOJA[sistem]
    return (
        f'<div class="sistem-zaglavlje"><span class="slovo" style="background:{boja}">{SISTEM_SLOVO[sistem]}</span>'
        f'<div><div class="ime">{e(ime)}</div><div class="pod">{e(pod)}</div></div></div>'
    )
