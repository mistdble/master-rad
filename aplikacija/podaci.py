"""Učitavanje sačuvanih rezultata eksperimenta iz `results/`.

Aplikacija ne računa nijedan rezultat eksperimenta iznova niti poziva model za
ove stranice: čita fajlove koje je proizveo izvršen eksperiment. Jedino što se
ovde računa (kapija, McNemarov test) računa se iz istih sačuvanih predviđanja,
istim funkcijama koje koristi evaluacija.
"""

from __future__ import annotations

import json
from pathlib import Path

import streamlit as st

PROJEKAT = Path(__file__).resolve().parents[1]
REZULTATI = PROJEKAT / "results"
PROLAZI = REZULTATI / "runs"

# Prolazi koji se u radu prijavljuju (vidi results/runs/README.md).
GLAVNI_PROLAZ = {
    "industrial_procurement": "20260811-193540",
    "it_support": "20260811-194430",
}
PONOVLJENI_PROLAZ = "20260811-171250"  # drugi nezavisan prolaz kroz isti test skup
JEFTINIJI_MODEL = "20260811-220316"  # gpt-5-nano umesto gpt-5-mini
ABLACIJA = {
    "agentic_no_tools": "20260811-221149-agentic_no_tools",
    "agentic_no_rules_with_facts": "20260811-222203-agentic_no_rules_with_facts",
    "agentic_no_rules": "20260811-221149-agentic_no_rules",
    "agentic_no_reference_category": "20260811-221149-agentic_no_reference_category",
}

SISTEMI = ("rule_based", "direct_llm", "agentic")


def putanja(prolaz: str) -> Path:
    return PROLAZI / prolaz


@st.cache_data(show_spinner=False)
def metrike(prolaz: str) -> dict:
    return json.loads((putanja(prolaz) / "metrics.json").read_text(encoding="utf-8"))


@st.cache_data(show_spinner=False)
def manifest(prolaz: str) -> dict:
    return json.loads((putanja(prolaz) / "manifest.json").read_text(encoding="utf-8"))


@st.cache_data(show_spinner=False)
def predvidjanja(prolaz: str) -> list[dict]:
    with (putanja(prolaz) / "predictions.jsonl").open(encoding="utf-8") as f:
        return [json.loads(red) for red in f if red.strip()]


@st.cache_data(show_spinner=False)
def json_fajl(ime: str) -> dict:
    return json.loads((REZULTATI / ime).read_text(encoding="utf-8"))


def postoji(prolaz: str) -> bool:
    return (putanja(prolaz) / "metrics.json").is_file()
