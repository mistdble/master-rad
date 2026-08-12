"""Testovi evaluacionih metrika.

Metrike nose zaključke rada, pa greška u njima ne bi bila vidljiva — dala bi
brojeve koji izgledaju uverljivo a nisu tačni. Zato se proveravaju na
primerima sa unapred poznatim ishodom.
"""

from __future__ import annotations

import math

import pytest

from reqproc.evaluation.metrics import (
    aggregate,
    bootstrap_ci,
    compare_value,
    mcnemar,
    risk_coverage,
    score_item,
)
from reqproc.models import (
    Classification,
    Decision,
    Enrichment,
    Extraction,
    GroundTruth,
    ProcessingResult,
    ValidationResult,
)


# ---------------------------------------------------------------------------
# Poređenje vrednosti
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "a, b, ocekivano",
    [
        (6, 6, True),
        (6, 6.0, True),          # tip se ne racuna, kolicina je ista
        ("6", 6, True),
        (6, 7, False),
        (None, None, True),
        (None, 6, False),
        (6, None, False),
        ("Ležaj SKF", "lezaj skf", True),   # dijakritika i velicina slova
        ("kom", "kg", False),
    ],
)
def test_poredjenje_vrednosti(a, b, ocekivano):
    assert compare_value(a, b) is ocekivano


# ---------------------------------------------------------------------------
# Ocena jednog primera
# ---------------------------------------------------------------------------


def _rezultat(domen, **kwargs) -> ProcessingResult:
    osnovno = dict(
        request_id="r1",
        system="agentic",
        domain=domen.domain,
        extraction=Extraction(fields={"item": "Ležaj kuglični SKF 6205 2RS", "quantity": 6, "unit": "kom"}),
        enrichment=Enrichment(data={"catalog_id": "BRG-006"}),
        classification=Classification(category="spare_part"),
        priority=Decision(value="high"),
        routing=Decision(value="procurement"),
        validation=ValidationResult(is_complete=True),
    )
    osnovno.update(kwargs)
    return ProcessingResult(**osnovno)


def _tacno(**kwargs) -> GroundTruth:
    osnovno = dict(
        category="spare_part",
        priority="high",
        department="procurement",
        fields={"item": "Ležaj kuglični SKF 6205 2RS", "quantity": 6, "unit": "kom", "catalog_id": "BRG-006"},
        is_complete=True,
        missing_fields=[],
        should_require_review=False,
    )
    osnovno.update(kwargs)
    return GroundTruth(**osnovno)


def test_savrsen_pogodak(domen):
    o = score_item(domen, _rezultat(domen), _tacno())
    assert o.category_correct and o.priority_correct and o.department_correct
    assert o.priority_distance == 0
    assert o.extraction_accuracy == 1.0
    assert o.fully_correct


def test_ordinalna_udaljenost_prioriteta(domen):
    """Promašaj za jedan nivo nije isti kao promašaj za tri."""
    za_jedan = score_item(domen, _rezultat(domen, priority=Decision(value="medium")), _tacno())
    za_dva = score_item(domen, _rezultat(domen, priority=Decision(value="low")), _tacno())

    assert za_jedan.priority_distance == 1
    assert za_dva.priority_distance == 2
    assert not za_jedan.priority_correct


def test_nedostajuci_prioritet_je_najgori_promasaj(domen):
    o = score_item(domen, _rezultat(domen, priority=Decision(value=None)), _tacno())
    assert o.priority_distance == len(domen.enums.priorities)


def test_naziv_se_poredi_preko_sifre(domen):
    """Prepisan naziv iz zahteva mora da se prizna ako vodi na isti artikal."""
    r = _rezultat(
        domen,
        extraction=Extraction(fields={"item": "lezaj skf6205", "quantity": 6, "unit": "kom"}),
        enrichment=Enrichment(data={"catalog_id": "BRG-006"}),
    )
    o = score_item(domen, r, _tacno())
    assert o.item_reference_correct
    assert not o.item_text_correct   # doslovno se razlikuje, i to se belezi odvojeno


def test_sistem_bez_alata_se_ne_kaznjava_za_oblik_naziva(domen):
    """Bez šifre iz alata, naziv se razrešava pri merenju — jednako za sve."""
    r = _rezultat(
        domen,
        extraction=Extraction(fields={"item": "Ležaj kuglični SKF 6205 2RS", "quantity": 6, "unit": "kom"}),
        enrichment=Enrichment(data={}),
    )
    o = score_item(domen, r, _tacno())
    assert o.item_reference_correct


def test_f1_nedostajucih_polja(domen):
    r = _rezultat(
        domen, validation=ValidationResult(is_complete=False, missing_fields=["quantity"])
    )
    t = _tacno(is_complete=False, missing_fields=["quantity", "equipment"])
    o = score_item(domen, r, t)
    assert o.missing_fields_f1 == pytest.approx(2 / 3)


def test_prazni_skupovi_nedostajucih_su_savrseno_slaganje(domen):
    o = score_item(domen, _rezultat(domen), _tacno())
    assert o.missing_fields_f1 == 1.0


# ---------------------------------------------------------------------------
# Agregacija
# ---------------------------------------------------------------------------


def test_agregacija_daje_sve_ciljeve(domen):
    rezultati = [_rezultat(domen) for _ in range(5)]
    tacni = [_tacno() for _ in range(5)]
    ocene = [score_item(domen, r, t) for r, t in zip(rezultati, tacni)]

    m = aggregate(domen, ocene, rezultati, tacni)

    assert m["n"] == 5
    for cilj in ("category", "priority", "department", "completeness", "human_review"):
        assert cilj in m
    assert m["category"]["accuracy"] == 1.0
    assert m["end_to_end"]["fully_correct_rate"] == 1.0
    assert "confusion_matrix" in m["category"]
    assert "mean_ordinal_error" in m["priority"]


def test_macro_f1_kaznjava_promasaj_retke_klase(domen):
    """Sa neizbalansiranim klasama obicna tacnost prikriva promasaj retke klase."""
    rezultati, tacni = [], []
    for i in range(10):
        je_retka = i == 0
        tacni.append(_tacno(category="service" if je_retka else "spare_part"))
        rezultati.append(_rezultat(domen, classification=Classification(category="spare_part")))
    ocene = [score_item(domen, r, t) for r, t in zip(rezultati, tacni)]

    m = aggregate(domen, ocene, rezultati, tacni)
    assert m["category"]["accuracy"] == 0.9
    assert m["category"]["macro_f1"] < 0.5


# ---------------------------------------------------------------------------
# Statistika
# ---------------------------------------------------------------------------


def test_interval_poverenja_obuhvata_prosek():
    vrednosti = [True] * 70 + [False] * 30
    ci = bootstrap_ci(vrednosti, seed=1)
    assert ci["ci_low"] < ci["mean"] < ci["ci_high"]
    assert ci["mean"] == pytest.approx(0.7)
    assert ci["ci_high"] - ci["ci_low"] < 0.25


def test_interval_poverenja_je_reproduktivan():
    v = [True] * 40 + [False] * 60
    assert bootstrap_ci(v, seed=7) == bootstrap_ci(v, seed=7)


def test_mcnemar_prepoznaje_jasnu_razliku():
    prvi = [True] * 30 + [False] * 5
    drugi = [False] * 30 + [True] * 5
    ishod = mcnemar(prvi, drugi)
    assert ishod["only_first_correct"] == 30
    assert ishod["only_second_correct"] == 5
    assert ishod["significant_at_005"]


def test_mcnemar_ne_vidi_razliku_kad_je_nema():
    isti = [True, False, True, True, False]
    ishod = mcnemar(isti, list(isti))
    assert ishod["p_value"] == 1.0
    assert not ishod["significant_at_005"]


def test_mcnemar_trazi_poravnate_nizove():
    with pytest.raises(ValueError):
        mcnemar([True], [True, False])


# ---------------------------------------------------------------------------
# Risk-coverage
# ---------------------------------------------------------------------------


def _ocena(confidence: float, tacan: bool):
    from reqproc.evaluation.metrics import ItemScore

    return ItemScore(
        request_id="x",
        system="agentic",
        category_correct=tacan,
        priority_correct=tacan,
        priority_distance=0,
        department_correct=tacan,
        completeness_correct=True,
        missing_fields_f1=1.0,
        fully_correct=tacan,
        confidence=confidence,
    )


def test_koristan_skor_podize_tacnost_sa_pragom():
    """Ako skor razdvaja, tačnost na automatskom podskupu raste kako prag raste."""
    ocene = [_ocena(0.9, True) for _ in range(50)] + [_ocena(0.2, False) for _ in range(50)]
    kriva = risk_coverage(ocene)

    na_nuli = next(t for t in kriva["points"] if t["threshold"] == 0.0)
    visok_prag = next(t for t in kriva["points"] if t["threshold"] == 0.5)

    assert na_nuli["coverage"] == 1.0
    assert na_nuli["accuracy_on_auto"] == 0.5
    assert visok_prag["coverage"] == 0.5
    assert visok_prag["accuracy_on_auto"] == 1.0


def test_beskoristan_skor_daje_ravnu_krivu():
    """Negativan nalaz mora biti vidljiv, a ne prikriven."""
    ocene = [_ocena(0.8, i % 2 == 0) for i in range(100)]
    kriva = risk_coverage(ocene)

    tacnosti = [t["accuracy_on_auto"] for t in kriva["points"] if t["accuracy_on_auto"] is not None]
    assert max(tacnosti) - min(tacnosti) < 0.01


def test_kriva_bez_podataka_ne_puca():
    kriva = risk_coverage([])
    assert kriva["points"] == [] and kriva["area"] == 0.0
    assert kriva["mean_accuracy"] is None


def test_sazetak_krive_je_uporediv_sa_osnovnom_tacnoscu():
    """Sažetak mora biti u jedinici tačnosti, ne sirova površina.

    Pokrivenost nikad ne pada do nule, pa je sirova površina srazmerna širini
    pokrivenog dela ose i čita se kao loša ocena i kad je kriva odlična. Zato
    se prijavljuje površina podeljena rasponom pokrivenosti.
    """
    ocene = [_ocena(0.9, True) for _ in range(50)] + [_ocena(0.2, False) for _ in range(50)]
    kriva = risk_coverage(ocene)

    assert kriva["coverage_span"] > 0
    assert kriva["mean_accuracy"] == pytest.approx(
        kriva["area"] / kriva["coverage_span"], abs=1e-3
    )
    # Skor ovde savršeno razdvaja, pa prosek duž krive mora biti iznad
    # tačnosti bez odbacivanja (0.5). Sirova površina to ne bi pokazala.
    assert kriva["mean_accuracy"] > kriva["baseline_accuracy"]
