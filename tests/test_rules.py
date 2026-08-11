"""Testovi mehanizma pravila.

Pored osnovnog ponašanja, testira se i ono što je lako previdеti:
strogo poređenje logičkih vrednosti, nepoznata činjenica, i detekcija konflikta.
"""

from __future__ import annotations

import pytest

from reqproc.config import Rule, RuleSet
from reqproc.rules import evaluate, pravilo_se_poklapa, uslov_je_ispunjen


# ---------------------------------------------------------------------------
# Pojedinačni uslovi
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "ocekivano, stvarna, rezultat",
    [
        ("a", "a", True),
        ("a", "b", False),
        (5, 5, True),
        (["a", "b"], "b", True),
        (["a", "b"], "c", False),
        ({"gte": 5}, 5, True),
        ({"gte": 5}, 4, False),
        ({"lte": 5}, 5, True),
        ({"gt": 5}, 5, False),
        ({"lt": 5}, 4, True),
        ({"ne": "a"}, "b", True),
        ({"ne": "a"}, "a", False),
        (True, True, True),
        (False, False, True),
        (True, False, False),
    ],
)
def test_osnovni_uslovi(ocekivano, stvarna, rezultat):
    assert uslov_je_ispunjen(ocekivano, stvarna) is rezultat


def test_logicka_vrednost_se_ne_poklapa_sa_brojem():
    """U Pythonu je True == 1. Ovde to namerno NIJE poklapanje.

    Bez ove strogosti bi se broj 1 iz tabele referentnih podataka slučajno
    poklopio sa uslovom `true` i tiho promenio ishod pravila.
    """
    assert uslov_je_ispunjen(True, 1) is False
    assert uslov_je_ispunjen(1, True) is False


def test_nedostajuca_vrednost_ne_poklapa_se():
    assert uslov_je_ispunjen("a", None) is False
    assert uslov_je_ispunjen({"gte": 1}, None) is False


def test_operator_nad_tekstom_ne_puca():
    """Numerički operator nad tekstom ne sme podići izuzetak usred obrade."""
    assert uslov_je_ispunjen({"gte": 5}, "pet") is False


# ---------------------------------------------------------------------------
# Poklapanje celog pravila
# ---------------------------------------------------------------------------


def test_svi_uslovi_moraju_biti_ispunjeni():
    when = {"category": "alpha", "amount": {"gte": 10}}
    assert pravilo_se_poklapa(when, {"category": "alpha", "amount": 12}) is True
    assert pravilo_se_poklapa(when, {"category": "alpha", "amount": 3}) is False
    assert pravilo_se_poklapa(when, {"category": "beta", "amount": 12}) is False


def test_nepoznata_cinjenica_znaci_nepoklapanje():
    assert pravilo_se_poklapa({"nepoznato": 1}, {"category": "alpha"}) is False


# ---------------------------------------------------------------------------
# Evaluacija skupa pravila
# ---------------------------------------------------------------------------


def _skup() -> RuleSet:
    return RuleSet(
        default="low",
        rules=[
            Rule(id="R1", when={"category": "alpha"}, then="high"),
            Rule(id="R2", when={"amount": {"gte": 100}}, then="critical"),
            Rule(id="R3", when={"category": "beta"}, then="high"),
        ],
    )


def test_bez_poklapanja_vraca_podrazumevanu_vrednost():
    odluka = evaluate(_skup(), {"category": "gamma", "amount": 1})
    assert odluka.value == "low"
    assert odluka.source == "default"
    assert odluka.matched_rule_id is None


def test_prvo_poklapanje_pobedjuje():
    odluka = evaluate(_skup(), {"category": "alpha", "amount": 500})
    assert odluka.value == "high"
    assert odluka.matched_rule_id == "R1"
    assert odluka.source == "rule"


def test_ukrsteni_uslovi_su_konflikt():
    """R1 traži kategoriju, R2 iznos — nijedan nije specifičniji, presuđuje redosled."""
    odluka = evaluate(_skup(), {"category": "alpha", "amount": 500})
    assert odluka.conflicting_rules == ["R2"]
    assert "R2" in odluka.rationale


def test_isti_ishod_nije_konflikt():
    """Dva pravila koja se poklapaju ali daju istu vrednost nisu dvosmislenost."""
    skup = RuleSet(
        default="low",
        rules=[
            Rule(id="R1", when={"category": "alpha"}, then="high"),
            Rule(id="R2", when={"amount": {"gte": 1}}, then="high"),
        ],
    )
    odluka = evaluate(skup, {"category": "alpha", "amount": 5})
    assert odluka.conflicting_rules == []


def test_specijalizacija_nije_konflikt():
    """Specifičnije pravilo koje gubi od opštijeg nije dvosmislenost.

    Kod uređene liste je normalno da se posle pobednika poklope i druga
    pravila. Ako pobednik sadrži sve uslove kasnijeg pravila i još neki,
    reč je o namernoj hijerarhiji, ne o sukobu.
    """
    skup = RuleSet(
        default="low",
        rules=[
            Rule(id="R1", when={"category": "alpha", "amount": {"gte": 100}}, then="critical"),
            Rule(id="R2", when={"category": "alpha"}, then="high"),
        ],
    )
    odluka = evaluate(skup, {"category": "alpha", "amount": 500})
    assert odluka.value == "critical"
    assert odluka.also_matched == ["R2"]
    assert odluka.conflicting_rules == []


def test_nedostizno_pravilo_pada_pri_ucitavanju(minimalna_konfiguracija):
    """Opštije pravilo ispred specifičnijeg čini ovo drugo nedostižnim.

    To je tiha greška — sistem radi, samo jedno pravilo nikad ne dođe na red —
    pa se hvata pri učitavanju konfiguracije.
    """
    import copy

    import pytest as _pytest
    from pydantic import ValidationError

    from reqproc.config import DomainConfig

    k = copy.deepcopy(minimalna_konfiguracija)
    k["priority_rules"]["rules"] = [
        {"id": "R1", "when": {"category": "alpha"}, "then": "low"},
        {"id": "R2", "when": {"category": "alpha", "amount": {"gte": 5}}, "then": "high"},
    ]
    with _pytest.raises(ValidationError, match="nedostižno"):
        DomainConfig.model_validate(k)


# ---------------------------------------------------------------------------
# Pravila stvarnog domena
# ---------------------------------------------------------------------------


def test_glasna_hitnost_ne_nadjacava_stanje_na_zalihama(domen):
    """Ključni slučaj iz eksperimenta.

    Tekst zahteva vrišti hitnost, ali artikal postoji na stanju i po poslovnoj
    politici prioritet je nizak. Upravo na ovakvim primerima se očekuje razlika
    između direktnog LLM pristupa i agentskog workflow-a.
    """
    cinjenice = {
        "category": "consumable",
        "urgency_text": "immediate",
        "stock_available": True,
        "stock_below_min": False,
    }
    odluka = evaluate(domen.priority_rules, cinjenice)
    assert odluka.value == "low"
    assert odluka.matched_rule_id == "PR-12"
    assert odluka.conflicting_rules == []


def test_deo_za_kriticnu_opremu_bez_zalihe_je_najvisi_prioritet(domen):
    cinjenice = {
        "category": "spare_part",
        "equipment_criticality": "critical",
        "stock_below_min": True,
        "stock_available": False,
        "urgency_text": "soon",
    }
    odluka = evaluate(domen.priority_rules, cinjenice)
    assert odluka.value == "critical"
    assert odluka.matched_rule_id == "PR-20"


def test_pravila_stvarnog_domena_se_ne_ukrstaju(domen):
    """Politika mora biti hijerarhijska, a ne razrešena pukim redosledom.

    Ako se dva pravila ukrštaju, ishod zavisi od toga koje je gore u fajlu, što
    je teško objasniti i lako slučajno promeniti. Ovaj test to sprečava.

    Parovi koji se međusobno isključuju se ne broje — oni se nikada ne mogu
    poklopiti istovremeno, pa redosled među njima ništa ne odlučuje.
    """
    from reqproc.rules import iskljucuju_se, se_ukrstaju

    problemi = []
    for ime, skup in (("priority_rules", domen.priority_rules), ("routing_rules", domen.routing_rules)):
        for i, a in enumerate(skup.rules):
            for b in skup.rules[i + 1:]:
                if a.then != b.then and not iskljucuju_se(a, b) and se_ukrstaju(a, b):
                    problemi.append(f"{ime}: {a.id} i {b.id}")

    assert not problemi, "Ukrštena pravila (ishod zavisi samo od redosleda):\n  " + "\n  ".join(problemi)


def test_rutiranje_zavisi_od_raspolozivosti(domen):
    na_stanju = {"category": "spare_part", "stock_available": True}
    nema_na_stanju = {"category": "spare_part", "stock_available": False}

    assert evaluate(domen.routing_rules, na_stanju).value == "warehouse"
    odluka = evaluate(domen.routing_rules, nema_na_stanju)
    assert odluka.value == "procurement"
    assert odluka.source == "default"


def test_usluga_ide_odrzavanju(domen):
    odluka = evaluate(domen.routing_rules, {"category": "service"})
    assert odluka.value == "maintenance"
    assert odluka.matched_rule_id == "RT-01"
