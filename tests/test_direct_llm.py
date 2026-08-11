"""Testovi Sistema B, sa lažnim provajderom umesto pravog modela.

Ceo tok se proverava deterministički i bez troška. Pravi pozivi modela su
odvojeni markerom `live` i ne pokreću se u redovnom prolazu.
"""

from __future__ import annotations

import pytest

from reqproc.llm.mock_provider import MockProvider
from reqproc.llm.schema import build_decision_model
from reqproc.models import IssueCode, RequestInput
from reqproc.systems.base import RequestProcessor
from reqproc.systems.direct_llm import DirectLLMProcessor


@pytest.fixture
def sema(domen):
    return build_decision_model(domen)


def _odgovor(sema, **kwargs):
    """Popunjava šemu podrazumevanim vrednostima, sa izmenama iz kwargs."""
    osnovno = {
        "item": "Ležaj kuglični SKF 6205 2RS",
        "quantity": 6.0,
        "unit": "kom",
        "equipment": "P-101",
        "needed_by": None,
        "urgency_text": "immediate",
        "cost_center": None,
        "category": "spare_part",
        "evidence": [{"field": "item", "quote": "SKF 6205", "confidence": 0.9}],
        "priority": "high",
        "department": "procurement",
        "next_action": "Pokrenuti nabavku.",
    }
    osnovno.update(kwargs)
    return sema(**osnovno)


def _sistem(domen, provajder) -> DirectLLMProcessor:
    return DirectLLMProcessor(domen, provajder)


def test_postuje_zajednicki_interfejs(domen, sema):
    sistem = _sistem(domen, MockProvider([_odgovor(sema)]))
    assert isinstance(sistem, RequestProcessor)
    assert sistem.name == "direct_llm"


def test_odluke_dolaze_od_modela(domen, sema):
    sistem = _sistem(domen, MockProvider([_odgovor(sema)]))
    r = sistem.process(RequestInput(request_id="t1", text="Treba 6 lezajeva."))

    assert r.classification.category == "spare_part"
    assert r.priority.value == "high"
    assert r.priority.source == "llm"
    assert r.routing.value == "procurement"
    assert r.routing.source == "llm"
    assert r.next_action == "Pokrenuti nabavku."


def test_ne_koristi_alate(domen, sema):
    """Sistem B nema pristup referentnim podacima — to je deo njegove definicije."""
    sistem = _sistem(domen, MockProvider([_odgovor(sema)]))
    r = sistem.process(RequestInput(request_id="t1", text="Treba 6 lezajeva."))
    assert r.enrichment.tool_calls == []
    assert r.enrichment.data == {}


def test_izlaz_modela_se_ipak_validira(domen, sema):
    """Strukturirani izlaz se nikada ne prihvata bez provere prema konfiguraciji."""
    sistem = _sistem(domen, MockProvider([_odgovor(sema, quantity=None)]))
    r = sistem.process(RequestInput(request_id="t1", text="Treba lezajeva."))

    assert not r.validation.is_complete
    assert "quantity" in r.validation.missing_fields
    assert r.requires_human_review


def test_jedan_poziv_modela(domen, sema):
    provajder = MockProvider([_odgovor(sema)])
    _sistem(domen, provajder).process(RequestInput(request_id="t1", text="x"))
    assert len(provajder.calls) == 1


def test_zahtev_se_salje_u_obelezenom_bloku(domen, sema):
    """Korisnički tekst ne sme biti stopljen sa uputstvom."""
    provajder = MockProvider([_odgovor(sema)])
    _sistem(domen, provajder).process(RequestInput(request_id="t1", text="tekst zahteva"))

    poslato = provajder.calls[0]["user"]
    assert "POCETAK ZAHTEVA" in poslato and "KRAJ ZAHTEVA" in poslato
    assert "tekst zahteva" in poslato


def test_uputstvo_sadrzi_isti_deo_o_izdvajanju_kao_agentski(domen, sema):
    """B i C moraju deliti tekst o izdvajanju, inače razlika nije pripisiva sloju."""
    from reqproc.prompts import render_system_prompt

    samo_izdvajanje, _ = render_system_prompt(domen, "extraction")
    sistem = _sistem(domen, MockProvider([_odgovor(sema)]))
    assert sistem.instructions.startswith(samo_izdvajanje)


def test_otkaz_modela_ne_obara_obradu(domen, sema):
    """Neuspeo zahtev mora da se pretvori u ljudsku proveru, a ne u izuzetak."""
    provajder = MockProvider([RuntimeError("API nedostupan")])
    r = _sistem(domen, provajder).process(RequestInput(request_id="t1", text="x"))

    assert r.requires_human_review
    assert IssueCode.SCHEMA_INVALID in r.validation.codes()
    assert r.trace.errors
    assert r.confidence.score < 0.5


def test_tezine_se_preraspodeljuju_bez_alata(domen, sema):
    """Komponenta koju sistem ne može da izračuna se izostavlja, ne nulira."""
    sistem = _sistem(domen, MockProvider([_odgovor(sema)]))
    r = sistem.process(RequestInput(request_id="t1", text="x"))

    assert "reference_match" not in r.confidence.components
    assert abs(sum(r.confidence.weights.values()) - 1.0) < 1e-6


def test_trag_belezi_tokene_i_model(domen, sema):
    sistem = _sistem(domen, MockProvider([_odgovor(sema)]))
    r = sistem.process(RequestInput(request_id="t1", text="x"))

    assert r.trace.llm_calls == 1
    assert r.trace.tokens_in > 0
    assert r.trace.model == "mock-1"
    assert r.trace.prompt_versions["decision"] == "extraction_v1+decision_v1"
    assert r.trace.total_ms > 0
