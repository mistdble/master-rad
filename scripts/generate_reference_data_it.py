"""Referentni podaci za drugi domen (IT podrška).

Skripte za pravljenje sintetičkih podataka su po prirodi vezane za domen — one
su eksperimentalna oprema, ne deo sistema. Tvrdnja o generičnosti odnosi se na
`src/reqproc`, koji za ovaj domen nije izmenjen nijednom linijom.

Proizvodi tri tabele, strukturno paralelne onima primarnog domena:
  it_services.csv        katalog poznatih vrsta prijava (analogno šifarniku)
  it_assets.csv          registar uređaja (analogno opremi)
  it_service_status.csv  tekuće stanje usluge (analogno zalihama)

Pokretanje:
    python scripts/generate_reference_data_it.py --seed 42
"""

from __future__ import annotations

import argparse
import csv
import json
import random
from datetime import date
from pathlib import Path

PROJEKAT = Path(__file__).resolve().parents[1]
IZLAZ = PROJEKAT / "data" / "reference"
VERZIJA = "1.0.0"

# (naziv, kategorija, SLA u satima)
USLUGE: list[tuple[str, str, int]] = [
    ("Racunar se ne pali", "hardware_fault", 8),
    ("Crn ekran na monitoru", "hardware_fault", 8),
    ("Stampac ne stampa", "hardware_fault", 24),
    ("Tastatura ne reaguje", "hardware_fault", 24),
    ("Mis ne radi", "hardware_fault", 24),
    ("Disk pun ili neispravan", "hardware_fault", 8),
    ("Baterija laptopa se ne puni", "hardware_fault", 48),
    ("Skener ne prepoznaje dokument", "hardware_fault", 24),
    ("Barkod citac ne ocitava", "hardware_fault", 8),
    ("Racunar se sam gasi", "hardware_fault", 8),
    ("Prenosni racunar se pregreva", "hardware_fault", 48),
    ("Zamena projektora u sali", "hardware_fault", 48),

    ("Aplikacija puca pri pokretanju", "software_issue", 8),
    ("Izvestaj se ne generise", "software_issue", 24),
    ("Excel datoteka se ne otvara", "software_issue", 24),
    ("Greska pri cuvanju dokumenta", "software_issue", 24),
    ("Instalacija novog programa", "software_issue", 72),
    ("Azuriranje verzije aplikacije", "software_issue", 72),
    ("Licenca istekla", "software_issue", 24),
    ("Sinhronizacija podataka ne radi", "software_issue", 8),
    ("Program radi vrlo sporo", "software_issue", 24),
    ("Postavke se ne cuvaju", "software_issue", 48),

    ("Zahtev za novi korisnicki nalog", "access_request", 72),
    ("Resetovanje lozinke", "access_request", 4),
    ("Pristup deljenom folderu", "access_request", 24),
    ("Dodela prava u poslovnom sistemu", "access_request", 48),
    ("Pristup VPN vezi", "access_request", 24),
    ("Ukidanje naloga zaposlenom", "access_request", 24),
    ("Prosirenje ovlascenja u aplikaciji", "access_request", 48),
    ("Pristup elektronskoj posti sa telefona", "access_request", 48),

    ("Nema veze sa internetom", "network", 4),
    ("Bezicna mreza se prekida", "network", 8),
    ("Server nije dostupan", "network", 4),
    ("Deljeni folder nedostupan", "network", 8),
    ("Sporo ucitavanje mrezne aplikacije", "network", 24),
    ("Mrezni stampac nedostupan", "network", 8),
    ("Telefonska centrala ne radi", "network", 4),
    ("Pristupna tacka u pogonu ne radi", "network", 8),
]

# (oznaka, tip, kritičnost, lokacija)
UREDJAJI: list[tuple[str, str, str, str]] = [
    ("SRV-001", "server", "critical", "Serverska sala"),
    ("SRV-002", "server", "critical", "Serverska sala"),
    ("SRV-010", "server", "high", "Serverska sala"),
    ("PLC-101", "kontroler", "critical", "Pogon L1"),
    ("PLC-201", "kontroler", "critical", "Pogon L2"),
    ("SCD-001", "SCADA stanica", "critical", "Komandna soba"),
    ("SCD-002", "SCADA stanica", "high", "Komandna soba"),
    ("PC-0101", "racunar", "high", "Proizvodnja"),
    ("PC-0102", "racunar", "standard", "Proizvodnja"),
    ("PC-0205", "racunar", "standard", "Nabavka"),
    ("PC-0206", "racunar", "standard", "Nabavka"),
    ("PC-0310", "racunar", "high", "Racunovodstvo"),
    ("PC-0311", "racunar", "standard", "Racunovodstvo"),
    ("PC-0412", "racunar", "standard", "Kadrovska"),
    ("PC-0421", "racunar", "standard", "Kancelarija 204"),
    ("NB-0501", "laptop", "standard", "Prodaja"),
    ("NB-0502", "laptop", "high", "Uprava"),
    ("NB-0503", "laptop", "standard", "Prodaja"),
    ("PRN-0601", "stampac", "standard", "Kancelarija 204"),
    ("PRN-0602", "stampac", "high", "Otprema"),
    ("PRN-0603", "stampac", "standard", "Kadrovska"),
    ("SCN-0701", "skener", "standard", "Arhiva"),
    ("BCR-0801", "barkod citac", "high", "Magacin"),
    ("BCR-0802", "barkod citac", "high", "Otprema"),
    ("SWT-0901", "mrezni svic", "critical", "Serverska sala"),
    ("SWT-0902", "mrezni svic", "high", "Pogon L1"),
    ("APN-1001", "pristupna tacka", "standard", "Kancelarije"),
    ("APN-1002", "pristupna tacka", "high", "Pogon L2"),
]


def napravi_status(usluge: list[dict], rnd: random.Random) -> list[dict]:
    """Tekuće stanje po usluzi.

    Udeo poznatih ispada je namerno mali ali ne zanemarljiv — inače pravilo
    koje na njima počiva nikada ne bi bilo aktivirano u skupu.
    """
    redovi = []
    for u in usluge:
        ispad = rnd.random() < 0.12
        redovi.append(
            {
                "service_id": u["service_id"],
                "known_outage": "true" if ispad else "false",
                "impacted_users": rnd.randint(20, 300) if ispad else rnd.randint(0, 6),
                "open_tickets": rnd.randint(0, 14),
            }
        )
    return redovi


def upisi_csv(putanja: Path, redovi: list[dict]) -> None:
    putanja.parent.mkdir(parents=True, exist_ok=True)
    with putanja.open("w", encoding="utf-8", newline="") as f:
        pisac = csv.DictWriter(f, fieldnames=list(redovi[0].keys()))
        pisac.writeheader()
        pisac.writerows(redovi)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=42)
    argumenti = parser.parse_args()
    rnd = random.Random(argumenti.seed)

    brojaci: dict[str, int] = {}
    usluge = []
    for naziv, kategorija, sla in USLUGE:
        prefiks = {"hardware_fault": "HW", "software_issue": "SW",
                   "access_request": "AC", "network": "NW"}[kategorija]
        brojaci[prefiks] = brojaci.get(prefiks, 0) + 1
        usluge.append(
            {
                "service_id": f"{prefiks}-{brojaci[prefiks]:03d}",
                "service_name": naziv,
                "service_category": kategorija,
                "sla_hours": sla,
            }
        )

    uredjaji = [
        {"asset_id": o, "asset_type": t, "asset_criticality": k, "asset_site": l}
        for o, t, k, l in UREDJAJI
    ]
    status = napravi_status(usluge, rnd)

    upisi_csv(IZLAZ / "it_services.csv", usluge)
    upisi_csv(IZLAZ / "it_assets.csv", uredjaji)
    upisi_csv(IZLAZ / "it_service_status.csv", status)

    manifest = {
        "version": VERZIJA,
        "seed": argumenti.seed,
        "generated_on": date.today().isoformat(),
        "generator": "scripts/generate_reference_data_it.py",
        "counts": {"services": len(usluge), "assets": len(uredjaji), "status": len(status)},
        "by_category": {
            k: sum(1 for u in usluge if u["service_category"] == k)
            for k in ("hardware_fault", "software_issue", "access_request", "network")
        },
        "by_criticality": {
            k: sum(1 for u in uredjaji if u["asset_criticality"] == k)
            for k in ("critical", "high", "standard")
        },
        "known_outages": sum(1 for s in status if s["known_outage"] == "true"),
        "note": "Svi podaci su sinteticki.",
    }
    (IZLAZ / "it_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
