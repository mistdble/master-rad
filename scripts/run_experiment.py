"""Pokretanje eksperimenta nad skupom zahteva.

Obrađuje isti skup kroz izabrane sisteme i zapisuje rezultate, metrike i
manifest u `results/runs/`. Kada se pokrene više sistema odjednom, računa i
uparena poređenja među njima.

Primeri:

    # samo baseline, bez troska
    python scripts/run_experiment.py --systems rule_based --split dev

    # sva tri sistema na test delu skupa
    python scripts/run_experiment.py --systems rule_based,direct_llm,agentic \\
        --split test --concurrency 4

    # probni prolaz na malom uzorku pre punog pokretanja
    python scripts/run_experiment.py --systems agentic --split dev --limit 10
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

from reqproc.config import load_domain_config
from reqproc.dataset import read_examples
from reqproc.economics import load_economics
from reqproc.evaluation.metrics import mcnemar
from reqproc.evaluation.runner import RunSummary, run_experiment
from reqproc.models import DatasetExample

PROJEKAT = Path(__file__).resolve().parents[1]

SISTEMI_SA_MODELOM = {"direct_llm", "agentic"}


def trazi_model(ime: str) -> bool:
    return ime in SISTEMI_SA_MODELOM or ime.startswith("agentic:")


def napravi_sistem(ime: str, domen, provajder):
    """Ime moze biti i ablacija oblika `agentic:no_tools`."""
    if ime.startswith("agentic:"):
        from reqproc.systems.agentic import AgenticProcessor

        return AgenticProcessor(domen, provajder, ablation=ime.split(":", 1)[1])
    if ime == "rule_based":
        from reqproc.systems.rule_based import RuleBasedProcessor

        return RuleBasedProcessor(domen)
    if ime == "direct_llm":
        from reqproc.systems.direct_llm import DirectLLMProcessor

        return DirectLLMProcessor(domen, provajder)
    if ime == "agentic":
        from reqproc.systems.agentic import AgenticProcessor

        return AgenticProcessor(domen, provajder)
    raise SystemExit(f"Nepoznat sistem: {ime}")


def uparena_poredjenja(sazeci: dict[str, RunSummary], izlaz: Path) -> dict:
    """McNemar test za svaki par sistema, nad istim zahtevima.

    Poredi se mera „potpuno tačan zahtev", jer je to jedina koja objedinjuje
    sve ciljeve. Uparivanje je moguće zato što svi sistemi obrađuju isti skup
    istim redosledom.
    """
    poredjenja = {}
    imena = list(sazeci)

    for i, prvi in enumerate(imena):
        for drugi in imena[i + 1:]:
            a = _tacnost_po_zahtevu(Path(sazeci[prvi].out_dir))
            b = _tacnost_po_zahtevu(Path(sazeci[drugi].out_dir))
            zajednicki = sorted(set(a) & set(b))
            poredjenja[f"{prvi}_vs_{drugi}"] = {
                "n_paired": len(zajednicki),
                **mcnemar([a[k] for k in zajednicki], [b[k] for k in zajednicki]),
                "fully_correct_rate": {
                    prvi: round(sum(a[k] for k in zajednicki) / max(1, len(zajednicki)), 4),
                    drugi: round(sum(b[k] for k in zajednicki) / max(1, len(zajednicki)), 4),
                },
            }

    (izlaz / "comparison.json").write_text(
        json.dumps(poredjenja, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return poredjenja


def _tacnost_po_zahtevu(dir_pokretanja: Path) -> dict[str, bool]:
    ishodi = {}
    for red in (dir_pokretanja / "predictions.jsonl").read_text(encoding="utf-8").splitlines():
        if red.strip():
            zapis = json.loads(red)
            ishodi[zapis["request_id"]] = bool(zapis["score"]["fully_correct"])
    return ishodi


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--domain", default="industrial_procurement")
    parser.add_argument("--dataset", default=None, help="putanja do JSONL skupa sa tekstovima")
    parser.add_argument("--systems", default="rule_based", help="lista razdvojena zarezom")
    parser.add_argument("--split", default=None, choices=["dev", "test"])
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--concurrency", type=int, default=1)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--notes", default="")
    parser.add_argument("--model", default=None,
                        help="nadjacava REQPROC_MODEL; koristi se za poredjenje modela")
    argumenti = parser.parse_args()

    load_dotenv(PROJEKAT / ".env")

    domen = load_domain_config(PROJEKAT / "config" / "domains" / f"{argumenti.domain}.yaml")
    ekonomija = load_economics(PROJEKAT / "config" / "economics.yaml")

    putanja_skupa = Path(argumenti.dataset) if argumenti.dataset else (
        PROJEKAT / "data" / "synthetic" / f"{argumenti.domain}_v1.jsonl"
    )
    primeri: list[DatasetExample] = read_examples(putanja_skupa)

    # Skup i domen se moraju poklapati. Bez ove provere bi se skup jednog
    # domena tiho obradio pravilima drugog i dao brojeve koji izgledaju
    # uverljivo a ne znače ništa. Ista greška se već dogodila u analizi
    # troškova, pa se ovde hvata pri startu.
    strani = {p.domain for p in primeri} - {domen.domain}
    if strani:
        raise SystemExit(
            f"Skup sadrži zahteve iz domena {sorted(strani)}, a učitana je "
            f"konfiguracija domena '{domen.domain}'. Zadati --domain koji odgovara skupu."
        )

    if argumenti.split:
        primeri = [p for p in primeri if p.split == argumenti.split]
    if argumenti.limit:
        primeri = primeri[: argumenti.limit]
    if not primeri:
        raise SystemExit("Nijedan primer ne odgovara zadatim uslovima.")

    imena = [s.strip() for s in argumenti.systems.split(",") if s.strip()]

    provajder = None
    if any(trazi_model(i) for i in imena):
        from reqproc.llm.openai_provider import OpenAIProvider

        provajder = OpenAIProvider(model=argumenti.model)

    run_id = datetime.now().strftime("%Y%m%d-%H%M%S")
    koren_izlaza = PROJEKAT / "results" / "runs"

    print(f"Skup: {putanja_skupa.name}  |  primera: {len(primeri)}  |  run_id: {run_id}\n")

    sazeci: dict[str, RunSummary] = {}
    for ime in imena:
        print(f"[{ime}] pokretanje...")
        sazetak = run_experiment(
            napravi_sistem(ime, domen, provajder),
            primeri,
            domen,
            ekonomija,
            out_root=koren_izlaza,
            run_id=run_id,
            dataset_name=putanja_skupa.stem,
            dataset_version=domen.version,
            seed=argumenti.seed,
            concurrency=argumenti.concurrency,
            notes=argumenti.notes,
        )
        sazeci[ime] = sazetak

        m, e = sazetak.metrics, sazetak.efficiency
        print(
            f"[{ime}] kategorija={m['category']['accuracy']:.3f} "
            f"prioritet={m['priority']['accuracy']:.3f} "
            f"sluzba={m['department']['accuracy']:.3f} "
            f"potpuno_tacno={m['end_to_end']['fully_correct_rate']:.3f}"
        )
        print(
            f"[{ime}] {e['duration_ms']['median']:.0f} ms/zahtev (medijana), "
            f"${e['cost_usd_total']:.4f} ukupno, "
            f"ljudska provera {e['human_review_rate']:.1%}\n"
        )

    if len(sazeci) > 1:
        poredjenja = uparena_poredjenja(sazeci, koren_izlaza)
        print("Uparena poredjenja (mera: potpuno tacan zahtev):")
        for par, ishod in poredjenja.items():
            znacajno = "znacajno" if ishod.get("significant_at_005") else "nije znacajno"
            print(f"  {par}: p={ishod['p_value']:.4f} ({znacajno})")

    print(f"\nRezultati: {koren_izlaza}")


if __name__ == "__main__":
    main()
