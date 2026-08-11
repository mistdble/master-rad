"""Testovi učitavanja i validacije domenske konfiguracije.

Cilj: neispravna konfiguracija mora pasti pri učitavanju, sa porukom iz koje se
vidi šta je tačno pogrešno. Tiho prihvatanje loše konfiguracije bilo bi gore od
pada, jer bi se ispoljilo kao neobjašnjivo ponašanje sistema tokom obrade.
"""

from __future__ import annotations

import copy

import pytest
from pydantic import ValidationError

from reqproc.config import ConfigError, DomainConfig, load_domain_config


# ---------------------------------------------------------------------------
# Stvarna konfiguracija primarnog domena
# ---------------------------------------------------------------------------


def test_primarni_domen_se_ucitava(domen):
    assert domen.domain == "industrial_procurement"
    assert domen.language == "sr"
    assert len(domen.enums.categories) == 4
    assert len(domen.enums.priorities) == 4


def test_prioriteti_su_uredjeni(domen):
    """Redosled prioriteta nosi značenje težine i koristi se u ordinalnoj metrici."""
    p = domen.enums.priorities
    assert domen.priority_index(p[0]) < domen.priority_index(p[-1])
    assert domen.priority_index(p[0]) == 0


def test_obavezna_polja(domen):
    assert set(domen.required_field_names) == {"item", "quantity"}


def test_poznate_cinjenice_ukljucuju_polja_i_rezultate_alata(domen):
    cinjenice = domen.known_facts()
    assert "category" in cinjenice
    assert "quantity" in cinjenice          # iz polja
    assert "stock_below_min" in cinjenice   # iz alata


def test_svako_pravilo_koristi_samo_poznate_cinjenice(domen):
    """Ovo već proverava sam model, ali test čini nameru eksplicitnom."""
    cinjenice = domen.known_facts()
    for skup in (domen.priority_rules, domen.routing_rules):
        for pravilo in skup.rules:
            assert set(pravilo.when).issubset(cinjenice), pravilo.id


def test_svaki_ishod_pravila_je_dozvoljena_vrednost(domen):
    for pravilo in domen.priority_rules.rules:
        assert pravilo.then in domen.enums.priorities
    for pravilo in domen.routing_rules.rules:
        assert pravilo.then in domen.enums.departments


def test_sablon_akcije_postoji_za_svako_pravilo_rutiranja(domen):
    """Nedostajući šablon nije greška — koristi se 'default' — ali mora postojati 'default'."""
    assert "default" in domen.next_action_templates


# ---------------------------------------------------------------------------
# Neispravne konfiguracije
# ---------------------------------------------------------------------------


def test_minimalna_konfiguracija_je_validna(minimalna_konfiguracija):
    cfg = DomainConfig.model_validate(minimalna_konfiguracija)
    assert cfg.domain == "test_domain"


def _ocekuj_gresku(konfiguracija: dict, deo_poruke: str):
    with pytest.raises(ValidationError) as info:
        DomainConfig.model_validate(konfiguracija)
    assert deo_poruke in str(info.value)


def test_pravilo_sa_nepostojecom_vrednoscu_pada(minimalna_konfiguracija):
    k = copy.deepcopy(minimalna_konfiguracija)
    k["priority_rules"]["rules"] = [{"id": "R1", "when": {"category": "alpha"}, "then": "nepostoji"}]
    _ocekuj_gresku(k, "nije dozvoljena vrednost")


def test_pravilo_sa_nepoznatom_cinjenicom_pada(minimalna_konfiguracija):
    k = copy.deepcopy(minimalna_konfiguracija)
    k["priority_rules"]["rules"] = [{"id": "R1", "when": {"izmisljeno": 1}, "then": "high"}]
    _ocekuj_gresku(k, "nepoznatu činjenicu")


def test_pravilo_sa_nepodrzanim_operatorom_pada(minimalna_konfiguracija):
    k = copy.deepcopy(minimalna_konfiguracija)
    k["priority_rules"]["rules"] = [
        {"id": "R1", "when": {"amount": {"regex": "x"}}, "then": "high"}
    ]
    _ocekuj_gresku(k, "nepodržan operator")


def test_duplirani_id_pravila_pada(minimalna_konfiguracija):
    k = copy.deepcopy(minimalna_konfiguracija)
    k["priority_rules"]["rules"] = [
        {"id": "R1", "when": {"category": "alpha"}, "then": "high"},
        {"id": "R1", "when": {"category": "beta"}, "then": "low"},
    ]
    _ocekuj_gresku(k, "jedinstvene id")


def test_tezine_koje_ne_daju_jedan_padaju(minimalna_konfiguracija):
    k = copy.deepcopy(minimalna_konfiguracija)
    k["confidence_weights"] = {"required_fields_present": 0.4, "reference_match": 0.4}
    _ocekuj_gresku(k, "zbirno dati 1.0")


def test_nepoznata_komponenta_confidence_skora_pada(minimalna_konfiguracija):
    k = copy.deepcopy(minimalna_konfiguracija)
    k["confidence_weights"] = {"osecaj": 1.0}
    _ocekuj_gresku(k, "nepoznate komponente")


def test_nepoznat_okidac_ljudske_provere_pada(minimalna_konfiguracija):
    k = copy.deepcopy(minimalna_konfiguracija)
    k["review_policy"]["always_review_when"] = ["kad_se_meni_prohte"]
    _ocekuj_gresku(k, "nepoznati okidači")


def test_uslovna_obaveznost_sa_nepostojecom_kategorijom_pada(minimalna_konfiguracija):
    k = copy.deepcopy(minimalna_konfiguracija)
    k["fields"].append(
        {"name": "extra", "type": "string", "required_when": {"category": ["gamma"]}}
    )
    _ocekuj_gresku(k, "nepostojeće kategorije")


def test_alat_koji_se_poziva_na_nepoznato_polje_pada(minimalna_konfiguracija):
    k = copy.deepcopy(minimalna_konfiguracija)
    k["tools"] = [
        {
            "name": "t",
            "source": "x.csv",
            "match": "fuzzy",
            "query_field": "nepostoji",
            "match_column": "c",
            "produces": ["a"],
        }
    ]
    _ocekuj_gresku(k, "nepoznato polje")


def test_nepotpuna_specifikacija_alata_pada(minimalna_konfiguracija):
    """Približna pretraga bez kolone za poređenje nema smisla."""
    k = copy.deepcopy(minimalna_konfiguracija)
    k["tools"] = [
        {"name": "t", "source": "x.csv", "match": "fuzzy", "query_field": "subject", "produces": ["a"]}
    ]
    _ocekuj_gresku(k, "zahteva 'query_field' i 'match_column'")


def test_izvedena_cinjenica_van_produces_pada(minimalna_konfiguracija):
    k = copy.deepcopy(minimalna_konfiguracija)
    k["tools"] = [
        {
            "name": "t",
            "source": "x.csv",
            "key": "subject",
            "key_column": "c",
            "produces": ["a"],
            "derived": [{"name": "b", "left": "a", "op": "lt", "value": 5}],
        }
    ]
    _ocekuj_gresku(k, "nije u 'produces'")


def test_enum_polje_bez_vrednosti_pada(minimalna_konfiguracija):
    k = copy.deepcopy(minimalna_konfiguracija)
    k["fields"].append({"name": "status", "type": "enum"})
    _ocekuj_gresku(k, "zahteva listu 'values'")


def test_nepoznat_kljuc_u_konfiguraciji_pada(minimalna_konfiguracija):
    """Zaštita od tihe greške u kucanju imena podešavanja."""
    k = copy.deepcopy(minimalna_konfiguracija)
    k["confidance_weights"] = {}
    _ocekuj_gresku(k, "confidance_weights")


def test_nedostajuci_default_sablon_pada(minimalna_konfiguracija):
    k = copy.deepcopy(minimalna_konfiguracija)
    k["next_action_templates"] = {"RT-01": "nesto"}
    _ocekuj_gresku(k, "next_action_templates mora sadržati")


# ---------------------------------------------------------------------------
# Učitavanje iz fajla
# ---------------------------------------------------------------------------


def test_nepostojeci_fajl_daje_config_error(tmp_path):
    with pytest.raises(ConfigError, match="ne postoji"):
        load_domain_config(tmp_path / "nema.yaml")


def test_neispravan_yaml_daje_config_error(tmp_path):
    f = tmp_path / "los.yaml"
    f.write_text("domain: [ nezatvorena lista", encoding="utf-8")
    with pytest.raises(ConfigError, match="Neispravan YAML"):
        load_domain_config(f)


def test_yaml_koji_nije_recnik_daje_config_error(tmp_path):
    f = tmp_path / "lista.yaml"
    f.write_text("- a\n- b\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="rečnik"):
        load_domain_config(f)
