"""Testovi sastavljanja promptova i zaštita od tihih grešaka.

Druga polovina fajla pokriva provere uvedene pri reviziji projekta. Svaka od
njih hvata grešku koja bi inače prošla neprimećeno: sistem bi radio, a rezultat
bi bio pogrešan ili bi ceo prolaz pukao tek posle potrošenog vremena i novca.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from reqproc.config import DomainConfig
from reqproc.dataset import DatasetProfile
from reqproc.models import (
    Classification,
    Extraction,
    IssueCode,
    ProcessingResult,
    ValidationIssue,
    ValidationResult,
)
from reqproc.prompts import PromptError, render_system_prompt, wrap_request


# ---------------------------------------------------------------------------
# Promptovi
# ---------------------------------------------------------------------------


def test_uputstvo_sadrzi_domenske_podatke(domen):
    tekst, verzija = render_system_prompt(domen, "extraction")
    assert verzija == "extraction_v1"
    for kategorija in domen.enums.categories:
        assert kategorija in tekst
    for polje in domen.required_field_names:
        assert polje in tekst


def test_nadovezivanje_zadrzava_prvi_deo_doslovno(domen):
    """Uslov da poređenje sistema B i C bude validno."""
    samo_izdvajanje, _ = render_system_prompt(domen, "extraction")
    spojeno, verzija = render_system_prompt(domen, "extraction", "decision")

    assert spojeno.startswith(samo_izdvajanje)
    assert verzija == "extraction_v1+decision_v1"


def test_nepostojeci_prompt_daje_jasnu_gresku(domen):
    with pytest.raises(PromptError, match="nema definisan prompt"):
        render_system_prompt(domen, "nepostojeci")


def test_korisnicki_tekst_ide_u_obelezen_blok():
    upakovano = wrap_request("tekst zahteva")
    assert "POCETAK ZAHTEVA" in upakovano
    assert "KRAJ ZAHTEVA" in upakovano
    assert "tekst zahteva" in upakovano


def test_oba_domena_sastavljaju_uputstvo(putanja_projekta):
    """Isti šablon mora da posluži svakom domenu."""
    from reqproc.config import load_domain_config

    for ime in ("industrial_procurement", "it_support"):
        d = load_domain_config(putanja_projekta / "config" / "domains" / f"{ime}.yaml")
        tekst, _ = render_system_prompt(d, "extraction")
        assert len(tekst) > 500
        assert d.enums.categories[0] in tekst


# ---------------------------------------------------------------------------
# Zaštite uvedene pri reviziji
# ---------------------------------------------------------------------------


def test_bilo_koja_greska_salje_coveku(domen):
    """Nabrajanje pojedinačnih okidača je propustilo predugačak ulaz.

    Opšti okidač pokriva svaki nalaz težine „error", pa se takva rupa ne može
    ponoviti pri dodavanju novog koda greške.
    """
    from reqproc.confidence import compute_confidence, decide_review

    r = ProcessingResult(
        request_id="t1",
        system="agentic",
        domain=domen.domain,
        extraction=Extraction(fields={"item": "x", "quantity": 1}),
        classification=Classification(category="consumable"),
        validation=ValidationResult(
            is_complete=True,
            issues=[ValidationIssue(code=IssueCode.INPUT_TOO_LONG, severity="error", message="x")],
        ),
    )
    r.confidence = compute_confidence(domen, r)
    r.confidence.score = 0.99

    trazi, razlozi = decide_review(domen, r)
    assert trazi
    assert "validation_error" in razlozi


def test_alati_odbijaju_konfiguraciju_bez_korena(domen):
    """Tiho vraćanje na tekući direktorijum bi čitalo pogrešne tabele."""
    from reqproc.tools.reference_data import ToolError, run_tools

    bez_korena = domen.model_copy(update={"base_dir": None})
    with pytest.raises(ToolError, match="base_dir"):
        run_tools(bez_korena, {"item": "x", "category": "consumable"})


def test_nepoznata_transformacija_teksta_pada_pri_ucitavanju():
    """Inače bi puklo usred generisanja, posle potrosenog vremena i novca."""
    with pytest.raises(ValidationError, match="nepoznate transformacije"):
        DatasetProfile.model_validate(
            {
                "dataset": "x", "version": "1", "domain": "d", "size": 10,
                "dev_ratio": 0.2, "seed": 1,
                "category_distribution": {"a": 1.0},
                "length_distribution": {"short": 1.0},
                "incomplete_ratio": 0.0,
                "styles": [{"id": "s", "weight": 1.0, "instruction": "x"}],
                "noise_operations": {"nepostojeca_operacija": 0.5},
            }
        )


def test_nedostizno_pravilo_i_dalje_pada(minimalna_konfiguracija):
    """Regresiona provera: opštije pravilo ispred specifičnijeg."""
    import copy

    k = copy.deepcopy(minimalna_konfiguracija)
    k["priority_rules"]["rules"] = [
        {"id": "R1", "when": {"category": "alpha"}, "then": "low"},
        {"id": "R2", "when": {"category": "alpha", "amount": {"gte": 5}}, "then": "high"},
    ]
    with pytest.raises(ValidationError, match="nedostižno"):
        DomainConfig.model_validate(k)
