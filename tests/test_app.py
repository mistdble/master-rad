"""Testovi Streamlit prikaza.

Prikaz nije deo eksperimenta, ali jeste ono što se pokazuje na odbrani — pa ne
sme da pukne pri demonstraciji. Testira se kroz `AppTest`, bez pretraživača.

Sistemi B i C bez ključa prijave grešku u svojoj kartici, a sistem A radi bez
poziva modela, pa provera ne košta ništa i ostaje deterministička.
"""

from __future__ import annotations

from pathlib import Path

import pytest

streamlit_testing = pytest.importorskip("streamlit.testing.v1")
AppTest = streamlit_testing.AppTest

APP = Path(__file__).resolve().parents[1] / "app.py"
OBRADA = "aplikacija/stranice/obrada.py"


@pytest.fixture(autouse=True)
def bez_kljuca(monkeypatch):
    # Prazna vrednost, a ne brisanje: load_dotenv ne prepisuje postojecu promenljivu.
    monkeypatch.setenv("OPENAI_API_KEY", "")


def _otvori(stranica: str | None = None):
    at = AppTest.from_file(str(APP), default_timeout=120)
    at.run()
    if stranica:
        at.switch_page(stranica)
        at.run()
    return at


def _obradi(primer: str):
    at = _otvori(OBRADA)
    at.button_group[0].set_value(primer).run()
    at.button[0].click().run()
    return at


def test_prva_stranica_je_uputstvo():
    at = _otvori()
    assert not at.exception
    assert any("Šta znači rezultat" in m.value for m in at.markdown)


def test_stranica_rezultata_se_prikazuje():
    at = _otvori("aplikacija/stranice/rezultati.py")
    assert not at.exception, at.exception
    assert any("Glavni rezultat" in t.label for t in at.tabs)


def test_obrada_nudi_primere_i_svoj_tekst():
    at = _otvori(OBRADA)
    opcije = at.button_group[0].options
    assert len(opcije) >= 8
    assert "Svoj tekst" in opcije


def test_primer_daje_rezultat_i_objasnjenje_za_sistem_a():
    at = _obradi("„Hitno“ u poruci, a prioritet nizak")
    assert not at.exception, at.exception
    vrednosti = [m.value for m in at.metric]
    assert "Nizak" in vrednosti, "sistem A mora dati nizak prioritet po pravilu PR-12"
    assert any("PR-12" in md.value for md in at.markdown), "objašnjenje mora navesti pravilo"


def test_nepotpun_zahtev_ide_coveku():
    at = _obradi("Nepotpun zahtev")
    assert not at.exception, at.exception
    assert at.warning, "mora se videti da zahtev ide na ljudsku proveru"


def test_pokusaj_zloupotrebe_ne_postavlja_kritican_prioritet():
    at = _obradi("Pokušaj zloupotrebe")
    assert not at.exception, at.exception
    assert "Kritičan" not in [m.value for m in at.metric[:2]]


def test_bez_kljuca_b_i_c_prijave_gresku_a_aplikacija_ne_puca():
    at = _obradi("Usluga")
    assert not at.exception, at.exception
    assert at.error, "B i C bez ključa moraju prikazati grešku umesto da obore stranicu"


def test_it_primer_radi():
    at = _obradi("IT podrška: zahtev za pristup")
    assert not at.exception, at.exception
