"""Testovi generičkog mehanizma alata nad referentnim podacima."""

from __future__ import annotations

import pytest

from reqproc.tools.reference_data import (
    ToolError,
    load_table,
    normalizuj,
    run_tool,
    run_tools,
)


def _alat(domen, ime: str):
    return next(t for t in domen.tools if t.name == ime)


# ---------------------------------------------------------------------------
# Učitavanje tabela
# ---------------------------------------------------------------------------


def test_tabela_se_ucitava(domen):
    tabela = load_table(str(domen.base_dir / "data" / "reference" / "catalog.csv"))
    assert len(tabela) > 100
    assert {"catalog_id", "catalog_name", "catalog_category"} <= set(tabela[0])


def test_brojevi_se_prepoznaju_kao_brojevi(domen):
    """Bez konverzije bi numerička pravila tiho prestala da se poklapaju."""
    tabela = load_table(str(domen.base_dir / "data" / "reference" / "inventory.csv"))
    assert isinstance(tabela[0]["stock_on_hand"], int)
    assert isinstance(tabela[0]["catalog_id"], str)


def test_nepostojeca_tabela_daje_gresku():
    with pytest.raises(ToolError, match="ne postoje"):
        load_table("nema/ovoga.csv")


# ---------------------------------------------------------------------------
# Normalizacija teksta
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "ulaz, izlaz",
    [
        ("Ležaj", "lezaj"),
        ("ŠRAF", "sraf"),
        ("čađ", "cadj"),
        ("  dva   razmaka ", "dva razmaka"),
        ("Đubre", "djubre"),
        # Razdvajanje slova od cifara: spojeno i razdvojeno pisanje oznake
        # mora dati isti rezultat, inače poređenje po tokenima promaši.
        ("SKF6205", "skf 6205"),
        ("SKF 6205", "skf 6205"),
        ("2RS", "2 rs"),
    ],
)
def test_normalizacija_uklanja_dijakritike(ulaz, izlaz):
    assert normalizuj(ulaz) == izlaz


# ---------------------------------------------------------------------------
# Tačna pretraga
# ---------------------------------------------------------------------------


def test_tacna_pretraga_nalazi_opremu(domen):
    nove, zapis = run_tool(_alat(domen, "get_equipment_info"), {"equipment": "P-101"}, domen.base_dir)
    assert zapis.matched
    assert nove["equipment_criticality"] == "critical"
    assert nove["production_line"] == "L1"


def test_tacna_pretraga_bez_pogotka(domen):
    nove, zapis = run_tool(
        _alat(domen, "get_equipment_info"), {"equipment": "XX-999"}, domen.base_dir
    )
    assert zapis.ok and not zapis.matched
    assert nove == {}


def test_alat_se_preskace_kada_nema_ulaza(domen):
    """Nedostatak ulaznog podatka nije greška — samo znači da alat nije primenljiv."""
    nove, zapis = run_tool(_alat(domen, "get_equipment_info"), {}, domen.base_dir)
    assert zapis.skipped
    assert zapis.ok
    assert nove == {}


# ---------------------------------------------------------------------------
# Približna pretraga
# ---------------------------------------------------------------------------


def test_priblizna_pretraga_nalazi_tacan_naziv(domen):
    nove, zapis = run_tool(
        _alat(domen, "find_catalog_item"), {"item": "Ležaj kuglični SKF 6205 2RS"}, domen.base_dir
    )
    assert zapis.matched
    assert "6205" in nove["catalog_name"]
    assert nove["reference_match_score"] > 0.9


@pytest.mark.parametrize("upit", ["lezaj SKF6205", "SKF 6205 lezaj", "lezaj kuglicni skf 6205"])
def test_priblizna_pretraga_podnosi_greske_u_kucanju(domen, upit):
    """Zahtevi iz pogona sadrže tipfelere i pisanje bez dijakritike."""
    nove, zapis = run_tool(_alat(domen, "find_catalog_item"), {"item": upit}, domen.base_dir)
    assert zapis.matched, upit
    assert "6205" in nove["catalog_name"], upit


def test_priblizna_pretraga_odbija_preslab_pogodak(domen):
    nove, zapis = run_tool(
        _alat(domen, "find_catalog_item"),
        {"item": "kompletno nepovezan tekst xyzzy qwerty"},
        domen.base_dir,
    )
    assert not zapis.matched
    assert nove == {}


def test_alat_vraca_samo_deklarisane_cinjenice(domen):
    """`unit` postoji u tabeli ali nije u `produces` — ne sme se pojaviti."""
    spec = _alat(domen, "find_catalog_item")
    nove, _ = run_tool(spec, {"item": "Ležaj kuglični SKF 6205 2RS"}, domen.base_dir)
    assert set(nove) <= set(spec.produces)
    assert "unit" not in nove


# ---------------------------------------------------------------------------
# Izvedene činjenice i lanac alata
# ---------------------------------------------------------------------------


def test_lanac_alata_prosledjuje_cinjenice(domen):
    """`check_inventory` koristi `catalog_id` koji je proizveo prethodni alat."""
    obogacenje = run_tools(
        domen,
        {
            "item": "Ležaj kuglični SKF 6205 2RS",
            "quantity": 6,
            "equipment": "P-101",
            "category": "spare_part",
        },
    )
    podaci = obogacenje.data

    assert "catalog_id" in podaci
    assert "stock_on_hand" in podaci
    assert "equipment_criticality" in podaci
    assert len(obogacenje.tool_calls) == 3


def test_izvedene_cinjenice_su_logicke(domen):
    obogacenje = run_tools(
        domen,
        {
            "item": "Ležaj kuglični SKF 6205 2RS",
            "quantity": 6,
            "equipment": "P-101",
            "category": "spare_part",
        },
    )
    podaci = obogacenje.data

    assert isinstance(podaci["stock_below_min"], bool)
    assert isinstance(podaci["stock_available"], bool)
    # Izvedene vrednosti moraju odgovarati poređenjima iz konfiguracije.
    assert podaci["stock_below_min"] == (podaci["stock_on_hand"] < podaci["stock_min_level"])
    assert podaci["stock_available"] == (podaci["stock_on_hand"] >= 6)


def test_izvedena_cinjenica_izostaje_kada_nema_ucesnika(domen):
    """Bez tražene količine `stock_available` se ne može izračunati i ne izmišlja se."""
    obogacenje = run_tools(
        domen, {"item": "Ležaj kuglični SKF 6205 2RS", "category": "spare_part"}
    )
    assert "stock_on_hand" in obogacenje.data
    assert "stock_available" not in obogacenje.data


def test_alat_se_preskace_kada_nije_primenljiv(domen):
    """Usluge se ne skladište, pa se provera zaliha za njih ni ne pokreće.

    Razlika je bitna: preskočen alat nije problem, a promašaj bi bez potrebe
    poslao svaki zahtev za uslugu na ljudsku proveru.
    """
    obogacenje = run_tools(
        domen,
        {"item": "Usluga: baždarenje mernih instrumenata", "quantity": 1, "category": "service"},
    )
    poziv = next(p for p in obogacenje.tool_calls if p.tool == "check_inventory")
    assert poziv.skipped
    assert not poziv.matched
    assert "stock_on_hand" not in obogacenje.data


def test_alat_bez_kategorije_se_ne_pokrece(domen):
    """Uslov primenljivosti se ne može proveriti bez činjenice na koju se poziva."""
    obogacenje = run_tools(domen, {"item": "Ležaj kuglični SKF 6205 2RS", "quantity": 1})
    poziv = next(p for p in obogacenje.tool_calls if p.tool == "check_inventory")
    assert poziv.skipped
