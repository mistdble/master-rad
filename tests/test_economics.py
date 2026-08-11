"""Testovi obračuna troška i parametara tehno-ekonomske analize.

Brojke iz ovog modula ulaze u zaključke rada o isplativosti, pa greška ovde ne
bi bila vidljiva — dala bi uverljiv a netačan rezultat.
"""

from __future__ import annotations

import pytest

from reqproc.economics import load_economics


@pytest.fixture(scope="module")
def ekonomija(putanja_projekta):
    return load_economics(putanja_projekta / "config" / "economics.yaml")


def test_cenovnik_se_ucitava_sa_izvorom_i_datumom(ekonomija):
    """Cena bez izvora i datuma nije upotrebljiva u radu."""
    for ime, cena in ekonomija.models.items():
        assert cena.source in ("official", "measured", "assumption"), ime
        assert cena.checked_on is not None, ime


def test_osnovni_obracun(ekonomija):
    cena = ekonomija.price_for("gpt-5-mini")
    assert cena is not None
    # 1M ulaznih + 1M izlaznih tokena, bez keša
    assert cena.cost(1_000_000, 1_000_000) == pytest.approx(
        cena.input_per_1m + cena.output_per_1m
    )


def test_kesirani_ulaz_je_jeftiniji(ekonomija):
    """Bez zasebnog obračuna keša trošak ispada oko dvostruko veći."""
    cena = ekonomija.price_for("gpt-5-mini")
    bez_kesa = cena.cost(1000, 200)
    sa_kesom = cena.cost(1000, 200, tokens_cached=950)
    assert sa_kesom < bez_kesa


def test_kesirano_ne_moze_premasiti_ulaz(ekonomija):
    """Neispravan podatak ne sme da proizvede negativan trošak."""
    cena = ekonomija.price_for("gpt-5-mini")
    assert cena.cost(100, 10, tokens_cached=99999) > 0


def test_model_bez_cene_daje_nulu_a_ne_pogadja(ekonomija):
    assert ekonomija.price_for("izmisljeni-model") is None
    assert ekonomija.cost_of("izmisljeni-model", 1000, 1000) == 0.0


def test_baseline_ne_kosta_nista(ekonomija):
    assert ekonomija.cost_of("rule_based", 0, 0) == 0.0


def test_parametri_analize_su_popunjeni(ekonomija):
    """Analiza mora pasti dok se ne izmere — ovde proverava da jesu."""
    assert ekonomija.tea.missing() == []
    assert ekonomija.tea.manual_processing_seconds > 0
    assert ekonomija.tea.scenarios_requests_per_month


def test_prazan_parametar_se_prijavljuje():
    from reqproc.economics import TeaParams

    prazni = TeaParams()
    assert set(prazni.missing()) == {
        "manual_processing_seconds",
        "review_seconds",
        "labour_cost_per_hour",
        "infrastructure_per_month",
    }
