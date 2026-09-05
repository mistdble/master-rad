"""Pokretanje eksperimenta nad skupom zahteva.

Jedan pokretač obrađuje sva tri sistema, jer svi poštuju isti interfejs. Time
je zagarantovano da su mereni pod istim uslovima — da svaki ima svoj pokretač,
razlike u rezultatu ne bi bile pripisive samim sistemima.

Svako pokretanje ostavlja zaseban direktorijum sa manifestom, predviđanjima i
metrikama. Manifest sadrži sve što je potrebno da se rezultat kasnije objasni:
verziju skupa, konfiguracije i promptova, model i njegove parametre, seed,
datum i git commit (zahtev §19). Bez toga se za tabelu u radu ne bi moglo reći
kojim je kodom dobijena.
"""

from __future__ import annotations

import json
import platform
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Iterable

import numpy as np
from pydantic import BaseModel, Field

from ..config import DomainConfig
from ..economics import Economics
from ..models import DatasetExample, ProcessingResult
from ..systems.base import RequestProcessor
from .metrics import ItemScore, aggregate, bootstrap_ci, risk_coverage_all, score_item


class RunSummary(BaseModel):
    """Sažetak jednog pokretanja: gde je zapisano i šta je izmereno."""

    run_id: str
    system: str
    out_dir: str
    n: int
    metrics: dict = Field(default_factory=dict)
    efficiency: dict = Field(default_factory=dict)


def git_commit(base_dir: Path) -> str:
    """Trenutni commit, ili oznaka da radno stablo nije čisto.

    Rezultat dobijen nad izmenjenim a nekomitovanim kodom nije reproduktivan i
    to mora biti vidljivo u manifestu, a ne prećutano.
    """
    try:
        commit = subprocess.run(
            ["git", "-C", str(base_dir), "rev-parse", "HEAD"],
            capture_output=True, text=True, timeout=10,
        ).stdout.strip()
        prljavo = subprocess.run(
            ["git", "-C", str(base_dir), "status", "--porcelain"],
            capture_output=True, text=True, timeout=10,
        ).stdout.strip()
    except Exception:  # noqa: BLE001 - odsustvo gita ne sme da obori eksperiment
        return "nepoznato"

    return f"{commit}-izmenjeno" if prljavo else commit


def process_all(
    processor: RequestProcessor,
    primeri: Iterable[DatasetExample],
    *,
    concurrency: int = 1,
) -> list[ProcessingResult]:
    """Obrađuje sve zahteve i vraća rezultate **u istom redosledu** kao ulaz.

    Paralelizacija postoji jer je čekanje na model ubedljivo najsporiji deo;
    redosled se čuva da bi uparivanje sa tačnim odgovorima ostalo trivijalno.
    """
    primeri = list(primeri)
    if concurrency <= 1:
        return [processor.process(p.to_request()) for p in primeri]

    with ThreadPoolExecutor(max_workers=concurrency) as izvrsilac:
        return list(izvrsilac.map(lambda p: processor.process(p.to_request()), primeri))


def efficiency_stats(rezultati: list[ProcessingResult], ekonomija: Economics) -> dict:
    """Praktične performanse: vreme, tokeni, trošak, udeo za ljudsku proveru.

    Prijavljuje se i medijana i 95. percentil, ne samo prosek — repovi su ono
    što se u radu oseti kao „ponekad dugo traje".
    """
    if not rezultati:
        return {}

    trajanja = np.array([r.trace.total_ms for r in rezultati])
    ulazni = sum(r.trace.tokens_in for r in rezultati)
    izlazni = sum(r.trace.tokens_out for r in rezultati)
    kesirani = sum(r.trace.tokens_cached for r in rezultati)
    model = rezultati[0].trace.model

    trosak = sum(
        ekonomija.cost_of(
            r.trace.model, r.trace.tokens_in, r.trace.tokens_out, r.trace.tokens_cached
        )
        for r in rezultati
    )
    # Trošak bez keširanja — pokazuje koliko keširanje zaista donosi i služi
    # kao konzervativna gornja granica u tehno-ekonomskoj analizi.
    trosak_bez_kesa = sum(
        ekonomija.cost_of(r.trace.model, r.trace.tokens_in, r.trace.tokens_out)
        for r in rezultati
    )

    return {
        "model": model,
        "provider": rezultati[0].trace.provider,
        "duration_ms": {
            "mean": float(trajanja.mean()),
            "median": float(np.median(trajanja)),
            "p95": float(np.percentile(trajanja, 95)),
            "max": float(trajanja.max()),
        },
        "llm_calls_total": sum(r.trace.llm_calls for r in rezultati),
        "llm_calls_per_request": float(np.mean([r.trace.llm_calls for r in rezultati])),
        "tokens_in": ulazni,
        "tokens_out": izlazni,
        "tokens_cached": kesirani,
        "cache_hit_rate": round(kesirani / ulazni, 4) if ulazni else 0.0,
        "cost_usd_total": round(trosak, 6),
        "cost_usd_per_request": round(trosak / len(rezultati), 8),
        "cost_usd_total_without_cache": round(trosak_bez_kesa, 6),
        "cost_usd_per_request_without_cache": round(trosak_bez_kesa / len(rezultati), 8),
        "price_source": (
            ekonomija.price_for(model).source if ekonomija.price_for(model) else "nepoznat model"
        ),
        "retries_total": sum(r.trace.retries for r in rezultati),
        "errors_total": sum(len(r.trace.errors) for r in rezultati),
        "human_review_rate": float(np.mean([r.requires_human_review for r in rezultati])),
    }


def run_experiment(
    processor: RequestProcessor,
    primeri: list[DatasetExample],
    config: DomainConfig,
    ekonomija: Economics,
    *,
    out_root: Path,
    run_id: str | None = None,
    dataset_name: str = "",
    dataset_version: str = "",
    seed: int = 42,
    concurrency: int = 1,
    notes: str = "",
) -> RunSummary:
    """Obrađuje skup, izračunava metrike i sve zapisuje u zaseban direktorijum."""
    run_id = run_id or datetime.now().strftime("%Y%m%d-%H%M%S")
        # Ablacija se upisuje u ime direktorijuma da se prolazi ne bi prepisivali.
    oznaka = processor.name
    if getattr(processor, "ablation", None):
        oznaka = f"{oznaka}_{processor.ablation}"
    izlaz = Path(out_root) / f"{run_id}-{oznaka}"
    izlaz.mkdir(parents=True, exist_ok=True)

    pocetak = time.perf_counter()
    rezultati = process_all(processor, primeri, concurrency=concurrency)
    ukupno_s = time.perf_counter() - pocetak

    tacni = [p.ground_truth for p in primeri]
    ocene: list[ItemScore] = [
        score_item(config, r, t) for r, t in zip(rezultati, tacni)
    ]

    mere = aggregate(config, ocene, rezultati, tacni)
    mere["confidence_intervals"] = {
        "category_accuracy": bootstrap_ci([o.category_correct for o in ocene], seed=seed),
        "priority_accuracy": bootstrap_ci([o.priority_correct for o in ocene], seed=seed),
        "department_accuracy": bootstrap_ci([o.department_correct for o in ocene], seed=seed),
        "extraction_accuracy": bootstrap_ci([o.extraction_accuracy for o in ocene], seed=seed),
        "fully_correct_rate": bootstrap_ci([o.fully_correct for o in ocene], seed=seed),
        "decision_correct_rate": bootstrap_ci([o.decision_correct for o in ocene], seed=seed),
        "required_fields_correct_rate": bootstrap_ci(
            [o.required_fields_correct for o in ocene], seed=seed
        ),
    }
    mere["risk_coverage"] = risk_coverage_all(ocene)

    efikasnost = efficiency_stats(rezultati, ekonomija)
    efikasnost["wall_clock_s"] = round(ukupno_s, 3)
    efikasnost["throughput_per_hour"] = (
        round(len(rezultati) / ukupno_s * 3600, 1) if ukupno_s > 0 else 0.0
    )
    efikasnost["concurrency"] = concurrency

    trag = rezultati[0].trace if rezultati else None
    manifest = {
        "run_id": run_id,
        "system": processor.name,
        # Ablacija se upisuje izricito: bez nje manifest ablacionog prolaza
        # izgleda isto kao manifest punog sistema, pa ih citaoci rezultata
        # (npr. figure) ne mogu razlikovati.
        "ablation": getattr(processor, "ablation", None),
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "git_commit": git_commit(config.base_dir or Path.cwd()),
        "dataset": {"name": dataset_name, "version": dataset_version, "n": len(primeri)},
        "domain": {"name": config.domain, "version": config.version},
        "prompts": dict(trag.prompt_versions) if trag else {},
        "model": {
            "provider": trag.provider if trag else "",
            "name": trag.model if trag else "",
            "reasoning_effort": getattr(getattr(processor, "provider", None), "reasoning_effort", None),
            "temperature": getattr(getattr(processor, "provider", None), "temperature", None),
        },
        "seed": seed,
        "concurrency": concurrency,
        "python": platform.python_version(),
        "notes": notes,
        "determinism_note": (
            "Jezicki model nije potpuno deterministican ni pri istim parametrima. "
            "Varijansa se meri ponovljenim pokretanjem na poduzorku (docs/03, sekcija 3.2)."
        ),
    }

    (izlaz / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (izlaz / "metrics.json").write_text(
        json.dumps({"metrics": mere, "efficiency": efikasnost}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    with (izlaz / "predictions.jsonl").open("w", encoding="utf-8") as f:
        for primer, rezultat, ocena in zip(primeri, rezultati, ocene):
            f.write(
                json.dumps(
                    {
                        "request_id": primer.request_id,
                        "split": primer.split,
                        "subset": primer.subset,
                        "case_flags": primer.generation.noise,
                        "text": primer.text,
                        "ground_truth": primer.ground_truth.model_dump(),
                        "prediction": rezultat.model_dump(mode="json"),
                        "score": ocena.model_dump(),
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )

    return RunSummary(
        run_id=run_id,
        system=processor.name,
        out_dir=str(izlaz),
        n=len(primeri),
        metrics=mere,
        efficiency=efikasnost,
    )
