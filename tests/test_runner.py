"""Testovi pokretača eksperimenta.

Ne proverava se samo da li se skripta izvrši, nego i da li ostavlja sve što je
potrebno da se rezultat kasnije objasni. Eksperiment bez manifesta nije
reproduktivan i za rad je bezvredan.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from reqproc.economics import load_economics
from reqproc.evaluation.runner import efficiency_stats, process_all, run_experiment
from reqproc.llm.mock_provider import MockProvider
from reqproc.llm.schema import build_extraction_model
from reqproc.models import DatasetExample, GenerationMeta, GroundTruth
from reqproc.systems.agentic import AgenticProcessor
from reqproc.systems.rule_based import RuleBasedProcessor


@pytest.fixture(scope="module")
def ekonomija(putanja_projekta):
    return load_economics(putanja_projekta / "config" / "economics.yaml")


def _primer(i: int, tekst: str, **gt) -> DatasetExample:
    osnovno = dict(
        category="consumable",
        priority="low",
        department="warehouse",
        fields={"item": "Zaštitna oprema Ansell rukavice nitril vel. 9", "quantity": 5, "unit": "pak"},
        is_complete=True,
        missing_fields=[],
        should_require_review=False,
    )
    osnovno.update(gt)
    return DatasetExample(
        request_id=f"req_{i:03d}",
        text=tekst,
        domain="industrial_procurement",
        ground_truth=GroundTruth(**osnovno),
        generation=GenerationMeta(spec_id=f"S{i:03d}", seed=42),
        split="dev",
    )


@pytest.fixture
def primeri() -> list[DatasetExample]:
    return [
        _primer(1, "Treba nam 5 pakovanja nitril rukavica vel 9."),
        _primer(2, "Molim 8 komada filtera hidraulike 25 mikrona za CNC-302."),
        _primer(3, "Naruciti 200 kg lima celicnog S235 3mm."),
    ]


# ---------------------------------------------------------------------------
# Obrada skupa
# ---------------------------------------------------------------------------


def test_redosled_rezultata_prati_ulaz(domen, primeri):
    """Uparivanje sa tačnim odgovorima zavisi od redosleda — mora biti očuvan."""
    sistem = RuleBasedProcessor(domen)
    rezultati = process_all(sistem, primeri)
    assert [r.request_id for r in rezultati] == [p.request_id for p in primeri]


def test_paralelno_daje_isto_kao_sekvencijalno(domen, primeri):
    sistem = RuleBasedProcessor(domen)
    sekvencijalno = process_all(sistem, primeri, concurrency=1)
    paralelno = process_all(sistem, primeri, concurrency=3)

    assert [r.request_id for r in sekvencijalno] == [r.request_id for r in paralelno]
    for a, b in zip(sekvencijalno, paralelno):
        assert a.classification == b.classification
        assert a.priority.value == b.priority.value


# ---------------------------------------------------------------------------
# Efikasnost
# ---------------------------------------------------------------------------


def test_mere_efikasnosti_prijavljuju_i_repove(domen, primeri, ekonomija):
    rezultati = process_all(RuleBasedProcessor(domen), primeri)
    mere = efficiency_stats(rezultati, ekonomija)

    assert {"mean", "median", "p95", "max"} <= set(mere["duration_ms"])
    assert mere["human_review_rate"] >= 0.0
    assert mere["cost_usd_total"] == 0.0     # baseline ne koristi model


def test_trosak_se_racuna_iz_cenovnika(domen, primeri, ekonomija):
    sema = build_extraction_model(domen)
    odgovor = sema(
        item="Zaštitna oprema Ansell rukavice nitril vel. 9",
        quantity=5.0, unit="pak", equipment=None, needed_by=None,
        urgency_text="none", cost_center=None, category="consumable",
        evidence=[{"field": "item", "quote": "rukavica", "confidence": 0.9}],
    )
    provajder = MockProvider([odgovor] * len(primeri), model="gpt-5-mini")
    rezultati = process_all(AgenticProcessor(domen, provajder), primeri)

    mere = efficiency_stats(rezultati, ekonomija)
    assert mere["cost_usd_total"] > 0
    assert mere["price_source"] == "official"
    assert mere["tokens_in"] > 0


def test_nepoznat_model_daje_nula_ali_se_vidi(domen, primeri, ekonomija):
    """Trošak za nepoznat model ne sme tiho da se pretvori u tačan broj."""
    assert ekonomija.cost_of("nepostojeci-model", 1000, 1000) == 0.0
    assert ekonomija.price_for("nepostojeci-model") is None


# ---------------------------------------------------------------------------
# Zapis pokretanja
# ---------------------------------------------------------------------------


def test_pokretanje_ostavlja_potpun_zapis(domen, primeri, ekonomija, tmp_path):
    sazetak = run_experiment(
        RuleBasedProcessor(domen),
        primeri,
        domen,
        ekonomija,
        out_root=tmp_path,
        run_id="test-run",
        dataset_name="probni",
        dataset_version="0.0.1",
    )

    izlaz = Path(sazetak.out_dir)
    for ime in ("manifest.json", "metrics.json", "predictions.jsonl"):
        assert (izlaz / ime).is_file(), ime

    redovi = (izlaz / "predictions.jsonl").read_text(encoding="utf-8").strip().split("\n")
    assert len(redovi) == len(primeri)
    prvi = json.loads(redovi[0])
    assert {"request_id", "text", "ground_truth", "prediction", "score"} <= set(prvi)


def test_manifest_sadrzi_sve_za_reproduktivnost(domen, primeri, ekonomija, tmp_path):
    """Zahtev §19: bez ovih podataka rezultat se kasnije ne moze objasniti."""
    sazetak = run_experiment(
        RuleBasedProcessor(domen), primeri, domen, ekonomija,
        out_root=tmp_path, run_id="test-run", dataset_name="probni", dataset_version="0.0.1",
    )
    manifest = json.loads((Path(sazetak.out_dir) / "manifest.json").read_text(encoding="utf-8"))

    for kljuc in ("run_id", "system", "created_at", "git_commit", "dataset", "domain",
                  "model", "seed", "python", "determinism_note"):
        assert kljuc in manifest, kljuc

    assert manifest["domain"]["version"] == domen.version
    assert manifest["dataset"]["n"] == len(primeri)
    assert manifest["git_commit"] != ""


def test_metrike_sadrze_intervale_i_krivu(domen, primeri, ekonomija, tmp_path):
    sazetak = run_experiment(
        RuleBasedProcessor(domen), primeri, domen, ekonomija,
        out_root=tmp_path, run_id="test-run",
    )
    mere = sazetak.metrics

    assert "confidence_intervals" in mere
    assert "fully_correct_rate" in mere["confidence_intervals"]

    # Kriva se računa za svaku meru ukupne tačnosti posebno: skor pouzdanosti
    # ne mora jednako dobro da predviđa ispravnost odluke i ispravnost svakog
    # pomoćnog polja, pa se tvrdnja o njegovoj korisnosti vezuje za cilj.
    krive = mere["risk_coverage"]
    assert {"decision_correct", "required_fields_correct", "fully_correct"} <= set(krive)
    for cilj, kriva in krive.items():
        assert kriva["target"] == cilj
        assert kriva["points"]


def test_svako_pokretanje_ima_svoj_direktorijum(domen, primeri, ekonomija, tmp_path):
    prvo = run_experiment(RuleBasedProcessor(domen), primeri, domen, ekonomija,
                          out_root=tmp_path, run_id="a")
    drugo = run_experiment(RuleBasedProcessor(domen), primeri, domen, ekonomija,
                           out_root=tmp_path, run_id="b")
    assert prvo.out_dir != drugo.out_dir
