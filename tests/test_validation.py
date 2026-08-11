"""Testovi determinističke provere izdvojenih podataka."""

from __future__ import annotations

from reqproc.models import IssueCode
from reqproc.validation import validate


def test_kompletan_zahtev_prolazi(domen):
    rezultat = validate(
        domen,
        category="consumable",
        fields={"item": "zaštitne rukavice", "quantity": 10, "unit": "pak"},
    )
    assert rezultat.is_complete
    assert rezultat.missing_fields == []
    assert not rezultat.has_errors


def test_nedostajuca_kolicina_se_prijavljuje(domen):
    rezultat = validate(domen, category="consumable", fields={"item": "rukavice"})
    assert not rezultat.is_complete
    assert rezultat.missing_fields == ["quantity"]
    assert IssueCode.MISSING_FIELD in rezultat.codes()


def test_prazan_tekst_se_racuna_kao_nedostajuci(domen):
    rezultat = validate(domen, category="consumable", fields={"item": "   ", "quantity": 5})
    assert "item" in rezultat.missing_fields


def test_uslovno_obavezno_polje(domen):
    """`equipment` je obavezno samo za rezervne delove."""
    bez_opreme = {"item": "ležaj", "quantity": 2}

    kao_deo = validate(domen, category="spare_part", fields=bez_opreme)
    assert "equipment" in kao_deo.missing_fields

    kao_potrosni = validate(domen, category="consumable", fields=bez_opreme)
    assert "equipment" not in kao_potrosni.missing_fields
    assert kao_potrosni.is_complete


def test_nepoznata_kategorija(domen):
    rezultat = validate(domen, category="izmisljena", fields={"item": "x", "quantity": 1})
    assert IssueCode.UNKNOWN_CATEGORY in rezultat.codes()


def test_kategorija_none(domen):
    rezultat = validate(domen, category=None, fields={"item": "x", "quantity": 1})
    assert IssueCode.UNKNOWN_CATEGORY in rezultat.codes()


def test_nedozvoljena_vrednost_enum_polja(domen):
    rezultat = validate(
        domen,
        category="consumable",
        fields={"item": "x", "quantity": 1, "urgency_text": "veoma_hitno"},
    )
    assert IssueCode.INVALID_ENUM_VALUE in rezultat.codes()


def test_kolicina_kao_tekst_se_prihvata(domen):
    """Model ume da vrati broj kao tekst; blaga konverzija je opravdana."""
    rezultat = validate(domen, category="consumable", fields={"item": "x", "quantity": "6"})
    assert rezultat.is_complete
    assert not rezultat.has_errors


def test_kolicina_sa_zarezom_se_prihvata(domen):
    rezultat = validate(domen, category="raw_material", fields={"item": "x", "quantity": "2,5"})
    assert not rezultat.has_errors


def test_kolicina_koja_nije_broj(domen):
    rezultat = validate(
        domen, category="consumable", fields={"item": "x", "quantity": "nekoliko"}
    )
    assert IssueCode.WRONG_TYPE in rezultat.codes()


def test_kolicina_ispod_minimuma(domen):
    rezultat = validate(domen, category="consumable", fields={"item": "x", "quantity": 0})
    assert IssueCode.OUT_OF_RANGE in rezultat.codes()


def test_logicka_vrednost_nije_broj(domen):
    """True ne sme proći kao količina samo zato što je u Pythonu jednako 1."""
    rezultat = validate(domen, category="consumable", fields={"item": "x", "quantity": True})
    assert IssueCode.WRONG_TYPE in rezultat.codes()


def test_nalazi_nose_ime_polja(domen):
    rezultat = validate(domen, category="consumable", fields={"item": "x"})
    nalaz = next(i for i in rezultat.issues if i.code == IssueCode.MISSING_FIELD)
    assert nalaz.field == "quantity"
    assert nalaz.severity == "error"
