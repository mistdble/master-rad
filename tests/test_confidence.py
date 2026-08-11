"""Testovi kompozitnog skora pouzdanosti i odluke o ljudskoj proveri."""

from __future__ import annotations

from reqproc.confidence import compute_confidence, decide_review
from reqproc.models import (
    Classification,
    Decision,
    Extraction,
    IssueCode,
    ProcessingResult,
    ToolCallRecord,
    ValidationIssue,
    ValidationResult,
)


def _rezultat(domen, **kwargs) -> ProcessingResult:
    osnovno = dict(
        request_id="t1",
        system="rule_based",
        domain=domen.domain,
        extraction=Extraction(fields={"item": "nesto", "quantity": 2}),
        classification=Classification(category="consumable"),
        validation=ValidationResult(is_complete=True),
    )
    osnovno.update(kwargs)
    return ProcessingResult(**osnovno)


# ---------------------------------------------------------------------------
# Skor
# ---------------------------------------------------------------------------


def test_skor_je_u_granicama_i_razlozen(domen):
    r = _rezultat(domen)
    skor = compute_confidence(domen, r)
    assert 0.0 <= skor.score <= 1.0
    assert set(skor.components) == set(domen.confidence_weights)
    assert skor.weights == domen.confidence_weights


def test_nedostajuce_obavezno_polje_snizava_skor(domen):
    potpun = compute_confidence(domen, _rezultat(domen)).score
    nepotpun = compute_confidence(
        domen,
        _rezultat(
            domen,
            extraction=Extraction(fields={"item": "nesto"}),
            validation=ValidationResult(is_complete=False, missing_fields=["quantity"]),
        ),
    ).score
    assert nepotpun < potpun


def test_neuspela_shema_snizava_komponentu(domen):
    iz_prvog = compute_confidence(domen, _rezultat(domen), schema_first_try=True)
    posle_ponavljanja = compute_confidence(domen, _rezultat(domen), schema_first_try=False)
    neuspelo = compute_confidence(domen, _rezultat(domen), schema_failed=True)

    assert iz_prvog.components["schema_valid_first_try"] == 1.0
    assert posle_ponavljanja.components["schema_valid_first_try"] == 0.5
    assert neuspelo.components["schema_valid_first_try"] == 0.0
    assert neuspelo.score < posle_ponavljanja.score < iz_prvog.score


def test_konflikt_pravila_nulira_svoju_komponentu(domen):
    r = _rezultat(domen, priority=Decision(value="high", conflicting_rules=["PR-99"]))
    skor = compute_confidence(domen, r)
    assert skor.components["no_rule_conflict"] == 0.0


def test_bez_samoprocene_modela_uzima_se_neutralna_vrednost(domen):
    """Odsustvo podatka ne sme se tumačiti kao sigurnost."""
    skor = compute_confidence(domen, _rezultat(domen))
    assert skor.components["llm_self_report"] == 0.5


def test_samoprocena_modela_se_uprosecava(domen):
    r = _rezultat(
        domen,
        extraction=Extraction(
            fields={"item": "nesto", "quantity": 2},
            self_confidence={"item": 0.9, "quantity": 0.7},
        ),
    )
    assert compute_confidence(domen, r).components["llm_self_report"] == 0.8


# ---------------------------------------------------------------------------
# Odluka o ljudskoj proveri
# ---------------------------------------------------------------------------


def test_visok_skor_bez_okidaca_ne_trazi_coveka(domen):
    r = _rezultat(domen)
    r.confidence = compute_confidence(domen, r)
    r.confidence.score = 0.95
    trazi, razlozi = decide_review(domen, r)
    assert not trazi and razlozi == []


def test_nizak_skor_trazi_coveka(domen):
    r = _rezultat(domen)
    r.confidence = compute_confidence(domen, r)
    r.confidence.score = 0.10
    trazi, razlozi = decide_review(domen, r)
    assert trazi
    assert any("confidence_below_threshold" in x for x in razlozi)


def test_bezuslovni_okidac_nadjacava_visok_skor(domen):
    """Nedostajući podatak ne postaje prihvatljiv zato što je skor visok."""
    r = _rezultat(
        domen, validation=ValidationResult(is_complete=False, missing_fields=["quantity"])
    )
    r.confidence = compute_confidence(domen, r)
    r.confidence.score = 0.99
    trazi, razlozi = decide_review(domen, r)
    assert trazi
    assert "missing_required_fields" in razlozi


def test_sumnja_na_injekciju_trazi_coveka(domen):
    r = _rezultat(
        domen,
        validation=ValidationResult(
            issues=[ValidationIssue(code=IssueCode.INJECTION_SUSPECTED, message="x")]
        ),
    )
    r.confidence = compute_confidence(domen, r)
    r.confidence.score = 0.99
    trazi, razlozi = decide_review(domen, r)
    assert trazi and "injection_suspected" in razlozi


def test_preskocen_alat_nije_razlog_za_proveru(domen):
    """Alat koji nije primenljiv se preskače i to nije problem."""
    from reqproc.models import Enrichment

    r = _rezultat(
        domen,
        enrichment=Enrichment(tool_calls=[ToolCallRecord(tool="t", ok=True, skipped=True)]),
    )
    r.confidence = compute_confidence(domen, r)
    r.confidence.score = 0.99
    trazi, razlozi = decide_review(domen, r)
    assert not trazi, razlozi
