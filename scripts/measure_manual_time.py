"""Mikroeksperiment: koliko traje ručna obrada jednog zahteva.

Tehno-ekonomska analiza stoji ili pada na ovom broju. U radu se ne sme pojaviti
kao pretpostavka ako se može izmeriti — a može, na malom kontrolisanom uzorku.

Postupak: prikazuje se nasumično izabran zahtev, korisnik popunjava ista polja
koja popunjava i sistem, i meri se vreme od prikaza do potvrde. Uz vreme se
dobija i **tačnost čoveka na istom zadatku**, što je korisna referentna tačka:
bez nje se ne zna da li je 90% mašinske tačnosti dobro ili loše.

Ograničenja koja se navode u radu: mali uzorak, jedan izvođač, poznavanje
domena, i to da je obrada u ovakvom alatu brža nego u stvarnom poslovnom
sistemu. Zbog toga rezultat ulazi u analizu osetljivosti, a ne kao tačna
vrednost.

Pokretanje (u interaktivnom terminalu):
    python scripts/measure_manual_time.py --n 25
"""

from __future__ import annotations

import argparse
import json
import random
import time
from datetime import datetime
from pathlib import Path

from reqproc.config import load_domain_config
from reqproc.dataset import read_examples

PROJEKAT = Path(__file__).resolve().parents[1]


def pitaj(oznaka: str, dozvoljene: list[str] | None = None) -> str:
    while True:
        if dozvoljene:
            print(f"    {oznaka} [{' / '.join(dozvoljene)}]: ", end="", flush=True)
        else:
            print(f"    {oznaka}: ", end="", flush=True)
        odgovor = input().strip()
        if not dozvoljene or odgovor in dozvoljene or odgovor == "":
            return odgovor
        print(f"    -> mora biti jedno od: {', '.join(dozvoljene)}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--domain", default="industrial_procurement")
    parser.add_argument("--dataset", default="data/synthetic/procurement_v1.0.0.jsonl")
    parser.add_argument("--n", type=int, default=25)
    parser.add_argument("--split", default="test")
    parser.add_argument("--seed", type=int, default=7)
    argumenti = parser.parse_args()

    domen = load_domain_config(PROJEKAT / "config" / "domains" / f"{argumenti.domain}.yaml")
    primeri = [p for p in read_examples(PROJEKAT / argumenti.dataset) if p.split == argumenti.split]
    uzorak = random.Random(argumenti.seed).sample(primeri, min(argumenti.n, len(primeri)))

    print("=" * 78)
    print("MERENJE VREMENA RUCNE OBRADE")
    print("=" * 78)
    print(f"Zahteva za obradu: {len(uzorak)}")
    print("\nZa svaki zahtev popuni ista polja koja popunjava i sistem.")
    print("Radi normalnim tempom — ni brze ni sporije nego inace.")
    print("Prazan unos znaci 'nije navedeno'. Prekid: Ctrl+C.\n")
    input("Enter za pocetak... ")

    zapisi = []
    try:
        for i, primer in enumerate(uzorak, 1):
            print("\n" + "=" * 78)
            print(f"ZAHTEV {i}/{len(uzorak)}")
            print("-" * 78)
            print(primer.text)
            print("-" * 78)

            pocetak = time.perf_counter()
            unos = {
                "item": pitaj("artikal"),
                "quantity": pitaj("kolicina"),
                "category": pitaj("kategorija", domen.enums.categories),
                "priority": pitaj("prioritet", domen.enums.priorities),
                "department": pitaj("sluzba", domen.enums.departments),
            }
            trajanje = time.perf_counter() - pocetak

            g = primer.ground_truth
            zapisi.append(
                {
                    "request_id": primer.request_id,
                    "seconds": round(trajanje, 2),
                    "answers": unos,
                    "correct": {
                        "category": unos["category"] == g.category,
                        "priority": unos["priority"] == g.priority,
                        "department": unos["department"] == g.department,
                    },
                }
            )
            print(f"    ({trajanje:.1f} s)")

    except KeyboardInterrupt:
        print("\n\nPrekinuto — zapisujem ono sto je izmereno.")

    if not zapisi:
        raise SystemExit("Nista nije izmereno.")

    vremena = sorted(z["seconds"] for z in zapisi)
    n = len(vremena)
    medijana = vremena[n // 2] if n % 2 else (vremena[n // 2 - 1] + vremena[n // 2]) / 2

    def tacnost(kljuc: str) -> float:
        return sum(z["correct"][kljuc] for z in zapisi) / n

    ishod = {
        "measured_on": datetime.now().isoformat(timespec="seconds"),
        "domain": argumenti.domain,
        "dataset": argumenti.dataset,
        "split": argumenti.split,
        "seed": argumenti.seed,
        "n": n,
        "seconds": {
            "mean": round(sum(vremena) / n, 2),
            "median": round(medijana, 2),
            "min": vremena[0],
            "max": vremena[-1],
        },
        "human_accuracy": {
            "category": round(tacnost("category"), 3),
            "priority": round(tacnost("priority"), 3),
            "department": round(tacnost("department"), 3),
        },
        "records": zapisi,
        "limitations": (
            "Mali uzorak, jedan izvodjac koji poznaje domen, obrada u namenskom "
            "alatu bez prebacivanja izmedju ekrana poslovnog sistema. Vrednost "
            "ulazi u analizu osetljivosti, ne kao tacan podatak."
        ),
    }

    izlaz = PROJEKAT / "results" / "manual_timing.json"
    izlaz.parent.mkdir(parents=True, exist_ok=True)
    izlaz.write_text(json.dumps(ishod, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n" + "=" * 78)
    print(f"Obradjeno: {n} zahteva")
    print(f"Vreme po zahtevu: medijana {ishod['seconds']['median']:.1f} s, "
          f"prosek {ishod['seconds']['mean']:.1f} s "
          f"(raspon {ishod['seconds']['min']:.0f}-{ishod['seconds']['max']:.0f} s)")
    print(f"Tvoja tacnost: kategorija {tacnost('category'):.0%}, "
          f"prioritet {tacnost('priority'):.0%}, sluzba {tacnost('department'):.0%}")
    print(f"\nZapisano: {izlaz}")
    print(f"\nUpisi u config/economics.yaml:")
    print(f"  manual_processing_seconds: {ishod['seconds']['median']}   # measured")


if __name__ == "__main__":
    main()
