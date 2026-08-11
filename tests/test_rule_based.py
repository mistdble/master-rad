"""Testovi rule-based baseline sistema (Sistem A).

Zahtevi u ovim testovima su ručno napisani i namerno raznoliki po stilu.
Služe i kao provera da baseline nije slamnati protivnik: ako bi bio previše
slab, prednost jezičkog modela u eksperimentu bila bi veštački uvećana.
"""

from __future__ import annotations

import pytest

from reqproc.models import RequestInput
from reqproc.systems.base import RequestProcessor
from reqproc.systems.rule_based import RuleBasedProcessor


@pytest.fixture(scope="module")
def sistem(domen) -> RuleBasedProcessor:
    return RuleBasedProcessor(domen)


def _obradi(sistem, tekst: str):
    return sistem.process(RequestInput(request_id="t1", text=tekst))


def test_postuje_zajednicki_interfejs(sistem):
    assert isinstance(sistem, RequestProcessor)
    assert sistem.name == "rule_based"


def test_izlaz_je_potpun(sistem):
    r = _obradi(sistem, "Treba 5 komada filtera hidraulike 25 mikrona.")
    assert r.system == "rule_based"
    assert r.next_action
    assert 0.0 <= r.confidence.score <= 1.0
    assert r.trace.total_ms > 0


# ---------------------------------------------------------------------------
# Izdvajanje podataka
# ---------------------------------------------------------------------------


def test_nalazi_artikal_u_dugackoj_recenici(sistem):
    """Klizni prozor mora naći naziv i kada je utopljen u dužu rečenicu."""
    r = _obradi(
        sistem,
        "Potrebno je nabaviti 6 lezajeva SKF 6205 za pumpu P-101, "
        "imamo samo jedan rezervni, hitno je.",
    )
    assert "6205" in r.extraction.fields["item"]
    assert r.extraction.fields["quantity"] == 6
    assert r.extraction.fields["equipment"] == "P-101"
    assert r.classification.category == "spare_part"


def test_oznaka_opreme_ne_postaje_kolicina(sistem):
    """Broj iz oznake mašine ne sme biti pročitan kao tražena količina."""
    r = _obradi(sistem, "Za P-101 treba 3 komada simeringa 40x62x8.")
    assert r.extraction.fields["quantity"] == 3


def test_prepoznaje_jedinicu_mere(sistem):
    r = _obradi(sistem, "Naruciti 200 kg lima celicnog S235 3mm.")
    assert r.extraction.fields["quantity"] == 200
    assert r.extraction.fields["unit"] == "kg"


def test_negacija_ponistava_kljucnu_rec(sistem):
    """„nije hitno" ne sme biti pročitano kao najviša hitnost."""
    r = _obradi(sistem, "treba nam 10 pakovanja nitril rukavica vel 9, nije hitno")
    assert r.extraction.fields.get("urgency_text") != "immediate"


def test_prepoznaje_hitnost(sistem):
    r = _obradi(sistem, "Hitno nam treba 4 komada filtera vazduha.")
    assert r.extraction.fields.get("urgency_text") == "immediate"


def test_nepoznat_artikal_ostaje_neprepoznat(sistem):
    r = _obradi(sistem, "Treba nam 2 komada nekakvog cudnog zvrndalja za onu spravu.")
    assert r.extraction.fields.get("item") is None
    assert r.requires_human_review


# ---------------------------------------------------------------------------
# Odluke
# ---------------------------------------------------------------------------


def test_glasna_hitnost_ne_podize_prioritet_kad_ima_na_stanju(sistem):
    """Politika nadjačava formulaciju — isti slučaj se meri i u eksperimentu."""
    r = _obradi(sistem, "hitno!!! trebaju rukavice nitril vel 9, 5 pakovanja")
    assert r.classification.category == "consumable"
    assert r.priority.value == "low"


def test_usluga_ide_odrzavanju(sistem):
    r = _obradi(sistem, "Molim organizujte bazdarenje mernih instrumenata, 1 usluga.")
    assert r.classification.category == "service"
    assert r.routing.value == "maintenance"


def test_usluga_ne_prijavljuje_promasaj_zalihe(sistem):
    """Usluge se ne skladište; izostanak zalihe nije razlog za ljudsku proveru."""
    r = _obradi(sistem, "Molim organizujte bazdarenje mernih instrumenata, 1 usluga.")
    assert "tool_no_match" not in r.review_reasons


# ---------------------------------------------------------------------------
# Kompletnost i ljudska provera
# ---------------------------------------------------------------------------


def test_broj_iz_naziva_artikla_zavara_baseline(sistem):
    """Dokumentovana slabost: broj iz naziva se čita kao tražena količina.

    Baseline nema način da razlikuje veličinu od količine. Očekuje se da je
    upravo ovo jedna od tačaka na kojoj jezički model pokazuje prednost, pa se
    slabost beleži testom umesto da se prikrije.
    """
    r = _obradi(sistem, "Trebaju nam rukavice nitril vel 9.")
    assert r.extraction.fields.get("quantity") == 9


def test_nedostajuca_kolicina_trazi_dopunu(sistem):
    r = _obradi(sistem, "Trebaju nam zastitne naocare za pogon.")
    assert not r.validation.is_complete
    assert "quantity" in r.validation.missing_fields
    assert r.requires_human_review
    assert "missing_required_fields" in r.review_reasons
    assert r.clarification_request and "quantity" in r.clarification_request


def test_kompletan_zahtev_ne_trazi_coveka(sistem):
    r = _obradi(sistem, "Molim 8 komada filtera hidraulike 25 mikrona za CNC-302.")
    assert r.validation.is_complete
    assert not r.requires_human_review, r.review_reasons


def test_sablon_akcije_podnosi_nedostajuci_podatak(sistem):
    """Šablon sme da pomene podatak kog nema — obrada zbog toga ne sme pasti."""
    r = _obradi(sistem, "Trebaju rukavice nitril vel 9.")
    assert isinstance(r.next_action, str) and r.next_action
