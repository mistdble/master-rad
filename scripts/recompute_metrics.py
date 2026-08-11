"""Ponovno računanje metrika iz već zapisanih predviđanja.

Predviđanja sadrže sve što je potrebno za ocenu, pa promena načina merenja ne
zahteva ponovno pokretanje sistema. To je važno iz dva razloga: pozivi modela
koštaju, a ponovno pokretanje bi dalo malo drugačije odgovore, pa se metrike
više ne bi odnosile na iste izlaze.

`manifest.json` se ne dira — on opisuje pokretanje, ne merenje.

Pokretanje:
    python scripts/recompute_metrics.py                 # sva pokretanja
    python scripts/recompute_metrics.py --run 20260811-171250
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from reqproc.config import load_domain_config
from reqproc.evaluation.metrics import (
    aggregate,
    bootstrap_ci,
    risk_coverage_all,
    score_item,
)
from reqproc.models import GroundTruth, ProcessingResult

PROJEKAT = Path(__file__).resolve().parents[1]


def prepravi(dir_pokretanja: Path, seed: int = 42) -> dict:
    manifest = json.loads((dir_pokretanja / "manifest.json").read_text(encoding="utf-8"))
    domen = load_domain_config(
        PROJEKAT / "config" / "domains" / f"{manifest['domain']['name']}.yaml"
    )

    rezultati: list[ProcessingResult] = []
    tacni: list[GroundTruth] = []
    for red in (dir_pokretanja / "predictions.jsonl").read_text(encoding="utf-8").splitlines():
        if not red.strip():
            continue
        zapis = json.loads(red)
        rezultati.append(ProcessingResult.model_validate(zapis["prediction"]))
        tacni.append(GroundTruth.model_validate(zapis["ground_truth"]))

    ocene = [score_item(domen, r, t) for r, t in zip(rezultati, tacni)]
    mere = aggregate(domen, ocene, rezultati, tacni)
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

    putanja = dir_pokretanja / "metrics.json"
    postojece = json.loads(putanja.read_text(encoding="utf-8"))
    postojece["metrics"] = mere
    postojece["recomputed"] = True
    putanja.write_text(json.dumps(postojece, ensure_ascii=False, indent=2), encoding="utf-8")

    # Ocene se prepisuju i u predviđanja, da ostanu usklađene sa metrikama.
    redovi = (dir_pokretanja / "predictions.jsonl").read_text(encoding="utf-8").splitlines()
    with (dir_pokretanja / "predictions.jsonl").open("w", encoding="utf-8") as f:
        for red, ocena in zip([r for r in redovi if r.strip()], ocene):
            zapis = json.loads(red)
            zapis["score"] = ocena.model_dump()
            f.write(json.dumps(zapis, ensure_ascii=False) + "\n")

    return mere


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", default=None, help="prefiks run_id; podrazumevano sva pokretanja")
    argumenti = parser.parse_args()

    koren = PROJEKAT / "results" / "runs"
    obrasci = f"{argumenti.run}*" if argumenti.run else "*"
    direktorijumi = sorted(d for d in koren.glob(obrasci) if (d / "predictions.jsonl").is_file())

    if not direktorijumi:
        raise SystemExit("Nema pokretanja sa zapisanim predviđanjima.")

    for d in direktorijumi:
        mere = prepravi(d)
        e = mere["end_to_end"]
        print(
            f"{d.name:<34} odluka={e['decision_correct_rate']:.3f} "
            f"obavezna={e['required_fields_correct_rate']:.3f} "
            f"sve={e['fully_correct_rate']:.3f}"
        )


if __name__ == "__main__":
    main()
