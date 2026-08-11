"""Tehno-ekonomska analiza: koliko automatizacija štedi i pod kojim uslovima.

    Rucno    = N × t_rucno × c_rada
    Auto     = N × (c_modela + c_infrastrukture) + N × udeo_provere × t_provere × c_rada
    Usteda   = Rucno − Auto

Cena modela i udeo zahteva koji ide čoveku **ne pretpostavljaju se** — čitaju se
iz izvršenog eksperimenta. Vreme ručne obrade dolazi iz merenja
(`measure_manual_time.py`). Cena rada i infrastruktura su scenario i tako se i
navode.

Skripta odbija da radi ako neki parametar nedostaje. Bolje je da analiza ne
postoji nego da u radu stoji ušteda izračunata iz izmišljenih brojeva.

Uz svaki scenario ide analiza osetljivosti na dva najnesigurnija parametra i
tačka u kojoj automatizacija prestaje da se isplati.

Pokretanje:
    python scripts/techno_economic.py --system agentic
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

from reqproc.economics import load_economics

PROJEKAT = Path(__file__).resolve().parents[1]


def poslednje_pokretanje(sistem: str, domen: str) -> tuple[Path, dict]:
    """Poslednje pokretanje datog sistema **na traženom domenu**.

    Domen se mora poklopiti: vreme ručne obrade je mereno na jednom domenu, pa
    bi mešanje sa rezultatima drugog dalo besmislen račun. Prva verzija skripte
    je uzimala hronološki poslednje pokretanje i upravo to se dogodilo.
    """
    koren = PROJEKAT / "results" / "runs"
    kandidati = []
    for d in sorted(koren.glob(f"*-{sistem}")):
        manifest = d / "manifest.json"
        if not manifest.is_file():
            continue
        if json.loads(manifest.read_text(encoding="utf-8"))["domain"]["name"] == domen:
            kandidati.append(d)

    if not kandidati:
        raise SystemExit(
            f"Nema izvrsenog eksperimenta za sistem '{sistem}' na domenu '{domen}'."
        )
    d = kandidati[-1]
    return d, json.loads((d / "metrics.json").read_text(encoding="utf-8"))


def racun(
    n: int,
    *,
    t_rucno_s: float,
    c_rada_sat: float,
    c_modela_po_zahtevu: float,
    c_infra_mesecno: float,
    udeo_provere: float,
    t_provere_s: float,
) -> dict:
    c_rada_s = c_rada_sat / 3600.0

    rucno = n * t_rucno_s * c_rada_s
    trosak_modela = n * c_modela_po_zahtevu
    trosak_provere = n * udeo_provere * t_provere_s * c_rada_s
    auto = trosak_modela + c_infra_mesecno + trosak_provere

    return {
        "requests_per_month": n,
        "manual_cost": round(rucno, 2),
        "automated_cost": round(auto, 2),
        "automated_breakdown": {
            "model": round(trosak_modela, 4),
            "infrastructure": round(c_infra_mesecno, 2),
            "human_review": round(trosak_provere, 2),
        },
        "savings": round(rucno - auto, 2),
        "savings_pct": round((rucno - auto) / rucno * 100, 1) if rucno > 0 else 0.0,
        "hours_saved": round(n * t_rucno_s * (1 - udeo_provere * t_provere_s / t_rucno_s) / 3600, 1),
    }


def prelomna_tacka(
    n: int, *, c_rada_sat: float, c_modela_po_zahtevu: float, c_infra_mesecno: float,
    udeo_provere: float, t_provere_s: float,
) -> float | None:
    """Vreme ručne obrade pri kom ušteda pada na nulu.

    Ispod te vrednosti se ručna obrada isplati više od automatske.
    """
    c_rada_s = c_rada_sat / 3600.0
    imenilac = n * c_rada_s
    if imenilac <= 0:
        return None
    fiksno = n * c_modela_po_zahtevu + c_infra_mesecno + n * udeo_provere * t_provere_s * c_rada_s
    return round(fiksno / imenilac, 1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--system", default="agentic")
    parser.add_argument("--domain", default="industrial_procurement",
                        help="domen na kom je mereno vreme rucne obrade")
    parser.add_argument("--out", default="results/techno_economic.json")
    argumenti = parser.parse_args()

    ekonomija = load_economics(PROJEKAT / "config" / "economics.yaml")
    nedostaju = ekonomija.tea.missing()
    if nedostaju:
        print("Analiza se ne moze izracunati — nedostaju parametri u config/economics.yaml:\n")
        for ime in nedostaju:
            print(f"  {ime}: null")
        print(
            "\nVreme rucne obrade i vreme provere se dobijaju merenjem:\n"
            "    python scripts/measure_manual_time.py --n 25\n"
            "Cena rada i infrastruktura su scenario koji treba izricito usvojiti\n"
            "i u radu oznaciti kao pretpostavku."
        )
        raise SystemExit(1)

    tea = ekonomija.tea
    dir_pokretanja, mere = poslednje_pokretanje(argumenti.system, argumenti.domain)
    efikasnost = mere["efficiency"]

    c_modela = efikasnost["cost_usd_per_request"]
    udeo_provere = efikasnost["human_review_rate"]

    scenariji = [
        racun(
            n,
            t_rucno_s=tea.manual_processing_seconds,
            c_rada_sat=tea.labour_cost_per_hour,
            c_modela_po_zahtevu=c_modela,
            c_infra_mesecno=tea.infrastructure_per_month,
            udeo_provere=udeo_provere,
            t_provere_s=tea.review_seconds,
        )
        for n in tea.scenarios_requests_per_month
    ]

    # Osetljivost na dva parametra sa najvecom nesigurnoscu.
    raspon = tea.sensitivity_range
    osetljivost = []
    for ime, osnovna in (
        ("manual_processing_seconds", tea.manual_processing_seconds),
        ("labour_cost_per_hour", tea.labour_cost_per_hour),
        ("review_seconds", tea.review_seconds),
    ):
        for faktor, oznaka in ((1 - raspon, "nisko"), (1.0, "osnovno"), (1 + raspon, "visoko")):
            parametri = {
                "t_rucno_s": tea.manual_processing_seconds,
                "c_rada_sat": tea.labour_cost_per_hour,
                "c_modela_po_zahtevu": c_modela,
                "c_infra_mesecno": tea.infrastructure_per_month,
                "udeo_provere": udeo_provere,
                "t_provere_s": tea.review_seconds,
            }
            parametri[
                {
                    "manual_processing_seconds": "t_rucno_s",
                    "labour_cost_per_hour": "c_rada_sat",
                    "review_seconds": "t_provere_s",
                }[ime]
            ] = osnovna * faktor
            srednji_scenario = tea.scenarios_requests_per_month[len(tea.scenarios_requests_per_month) // 2]
            osetljivost.append(
                {
                    "parameter": ime,
                    "level": oznaka,
                    "value": round(osnovna * faktor, 3),
                    "requests_per_month": srednji_scenario,
                    "savings": racun(srednji_scenario, **parametri)["savings"],
                }
            )

    ishod = {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "system": argumenti.system,
        "domain": argumenti.domain,
        "source_run": dir_pokretanja.name,
        "currency": ekonomija.currency,
        "inputs": {
            "model_cost_per_request": {"value": c_modela, "source": "measured (eksperiment)"},
            "human_review_rate": {"value": udeo_provere, "source": "measured (eksperiment)"},
            "manual_processing_seconds": {
                "value": tea.manual_processing_seconds,
                "source": "measured (medijana od 25 rucno obradjenih zahteva)",
            },
            # Vreme provere vec popunjenog rezultata nije mereno. Postavljeno je
            # kao udeo pune rucne obrade i zato ulazi u analizu osetljivosti.
            "review_seconds": {"value": tea.review_seconds, "source": "assumption"},
            "labour_cost_per_hour": {"value": tea.labour_cost_per_hour, "source": "assumption"},
            "infrastructure_per_month": {"value": tea.infrastructure_per_month, "source": "assumption"},
        },
        "scenarios": scenariji,
        "sensitivity": osetljivost,
        "break_even_manual_seconds": {
            s["requests_per_month"]: prelomna_tacka(
                s["requests_per_month"],
                c_rada_sat=tea.labour_cost_per_hour,
                c_modela_po_zahtevu=c_modela,
                c_infra_mesecno=tea.infrastructure_per_month,
                udeo_provere=udeo_provere,
                t_provere_s=tea.review_seconds,
            )
            for s in scenariji
        },
        "note": (
            "Trosak razvoja sistema nije ukljucen. Analiza poredi tekuce troskove "
            "obrade, ne povracaj ulaganja. Vrednosti oznacene kao assumption su "
            "scenario, ne podatak."
        ),
    }

    izlaz = PROJEKAT / argumenti.out
    izlaz.parent.mkdir(parents=True, exist_ok=True)
    izlaz.write_text(json.dumps(ishod, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Sistem: {argumenti.system}  |  izvor: {dir_pokretanja.name}")
    print(f"Cena modela po zahtevu: ${c_modela:.6f}  |  ljudska provera: {udeo_provere:.1%}\n")
    print(f"{'zahteva/mesec':>14}{'rucno':>12}{'auto':>12}{'usteda':>12}{'usteda %':>10}")
    print("-" * 60)
    for s in scenariji:
        print(f"{s['requests_per_month']:>14}{s['manual_cost']:>12.2f}"
              f"{s['automated_cost']:>12.2f}{s['savings']:>12.2f}{s['savings_pct']:>10.1f}")
    print(f"\nZapisano: {izlaz}")


if __name__ == "__main__":
    main()
