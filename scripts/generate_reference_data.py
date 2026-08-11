"""Generisanje sintetičkih referentnih podataka ("simulirani ERP").

Zašto skripta a ne ručno napisani CSV: zahtev za reproduktivnošću. Podaci se
prave iz kuriranih listi komponenti kombinovanjem, sa fiksnim random seed-om,
pa se identičan skup može ponovo dobiti u bilo kom trenutku.

Podaci su izmišljeni. Nazivi artikala i oznake opreme oslanjaju se na uobičajenu
industrijsku terminologiju, ali nijedna vrednost ne potiče iz stvarnog sistema
bilo koje firme.

Proizvodi tri tabele:
  data/reference/catalog.csv     - šifarnik artikala i usluga
  data/reference/inventory.csv   - stanje zaliha (usluge nemaju zalihu)
  data/reference/equipment.csv   - oprema i njena kritičnost

Pokretanje:
    python scripts/generate_reference_data.py --seed 42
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

# ---------------------------------------------------------------------------
# Kurirane komponente od kojih se sklapa katalog
#
# VAŽNO: naziv stavke ne sme sadržati reč koja imenuje njenu kategoriju.
# Nazivi tipa „Materijal lim čelični" ili „Usluga: baždarenje" bi u tekst
# zahteva uneli sam tačan odgovor, pa bi klasifikacija postala prepoznavanje
# ključne reči i svi sistemi bi dobili veštački visok rezultat. Zato naziv
# uvek počinje vrstom proizvoda, nikad vrstom zahteva.
# ---------------------------------------------------------------------------

LEZAJEVI = {
    "prefiks": "BRG",
    "kategorija": "spare_part",
    "jedinica": "kom",
    "cena": (450, 4500),
    "proizvodjaci": ["SKF", "FAG", "NSK", "Timken", "NTN"],
    "oznake": ["6204", "6205", "6206", "6208", "6305", "6306", "22208", "22210", "NU309"],
    "sablon": "Ležaj kuglični {proizvodjac} {oznaka} 2RS",
}

ZAPTIVKE = {
    "prefiks": "SEL",
    "kategorija": "spare_part",
    "jedinica": "kom",
    "cena": (120, 1800),
    "proizvodjaci": ["Simrit", "Elring", "Freudenberg"],
    "oznake": ["25x40x7", "30x47x7", "35x52x7", "40x62x8", "50x72x8", "60x85x10"],
    "sablon": "Simering {proizvodjac} {oznaka}",
}

FILTERI = {
    "prefiks": "FLT",
    "kategorija": "consumable",
    "jedinica": "kom",
    "cena": (600, 5200),
    "proizvodjaci": ["Mann", "Donaldson", "Hydac", "Parker"],
    "oznake": ["10 µm", "25 µm", "40 µm", "vazduha", "ulja", "hidraulike"],
    "sablon": "Filter {proizvodjac} {oznaka}",
}

MAZIVA = {
    "prefiks": "LUB",
    "kategorija": "consumable",
    "jedinica": "l",
    "cena": (700, 3800),
    "proizvodjaci": ["Shell", "Mobil", "Fuchs", "Nis"],
    "oznake": [
        "Ulje hidraulično ISO VG 32",
        "Ulje hidraulično ISO VG 46",
        "Ulje hidraulično ISO VG 68",
        "Mast litijumska EP2",
        "Sprej za lance",
    ],
    "sablon": "{oznaka} {proizvodjac}",
}

ZAVARIVANJE = {
    "prefiks": "WLD",
    "kategorija": "consumable",
    "jedinica": "kg",
    "cena": (900, 6500),
    "proizvodjaci": ["Esab", "Lincoln", "Jesenice"],
    "oznake": [
        "Elektrode E7018 2.5mm",
        "Elektrode E7018 3.25mm",
        "Elektrode E6013 2.5mm",
        "Žica MIG 0.8mm",
        "Žica MIG 1.0mm",
    ],
    "sablon": "{oznaka} {proizvodjac}",
}

ZASTITA = {
    "prefiks": "PPE",
    "kategorija": "consumable",
    "jedinica": "pak",
    "cena": (350, 9500),
    "proizvodjaci": ["Ansell", "3M", "Uvex", "Portwest"],
    "oznake": [
        "Rukavice nitril vel. 9",
        "Rukavice kožne vel. 10",
        "Naočare zaštitne",
        "Šlem zaštitni",
        "Antifoni",
        "Maska FFP2",
        "Cipele zaštitne S3 vel. 43",
    ],
    "sablon": "{oznaka} {proizvodjac}",
}

ELEKTRO = {
    "prefiks": "ELC",
    "kategorija": "spare_part",
    "jedinica": "kom",
    "cena": (800, 42000),
    "proizvodjaci": ["Siemens", "Schneider", "ABB", "Phoenix"],
    "oznake": [
        "Kontaktor 25A",
        "Kontaktor 40A",
        "Automatski osigurač C16",
        "Relej 24VDC",
        "Napajanje 24V 5A",
        "Senzor induktivni M12",
        "Frekventni regulator 2.2kW",
    ],
    "sablon": "{oznaka} {proizvodjac}",
}

PNEUMATIKA = {
    "prefiks": "PNE",
    "kategorija": "spare_part",
    "jedinica": "kom",
    "cena": (1200, 26000),
    "proizvodjaci": ["Festo", "SMC", "Camozzi"],
    "oznake": [
        "Cilindar pneumatski 32x100",
        "Cilindar pneumatski 50x200",
        "Razvodnik 5/2 24V",
        "Regulator pritiska",
        "Crevo PU 8mm",
    ],
    "sablon": "{oznaka} {proizvodjac}",
}

SIROVINE = {
    "prefiks": "RAW",
    "kategorija": "raw_material",
    "jedinica": "kg",
    "cena": (110, 2400),
    "proizvodjaci": ["-"],
    "oznake": [
        "Lim čelični S235 3mm",
        "Lim čelični S235 5mm",
        "Lim nerđajući AISI 304 2mm",
        "Profil kutijasti 40x40x2",
        "Šipka okrugla Ø20 S355",
        "Granulat PP homopolimer",
        "Granulat PE-HD",
        "Granulat PVC",
        "Boja epoksidna siva",
        "Razređivač nitro",
    ],
    "sablon": "{oznaka}",
}

USLUGE = {
    "prefiks": "SRV",
    "kategorija": "service",
    "jedinica": "usl",
    "cena": (12000, 180000),
    "proizvodjaci": ["-"],
    "oznake": [
        "Baždarenje mernih instrumenata",
        "Remont elektromotora",
        "Servis kompresora",
        "Termografsko snimanje",
        "Balansiranje rotora",
        "Čišćenje izmenjivača",
        "Pregled dizalice",
        "Ispitivanje zavarenih spojeva",
    ],
    "sablon": "{oznaka}",
}

GRUPE = [
    LEZAJEVI, ZAPTIVKE, FILTERI, MAZIVA, ZAVARIVANJE,
    ZASTITA, ELEKTRO, PNEUMATIKA, SIROVINE, USLUGE,
]

# ---------------------------------------------------------------------------
# Oprema
# ---------------------------------------------------------------------------

OPREMA = [
    # (oznaka, naziv, linija, kritičnost)
    ("P-101", "Pumpa napojne vode", "L1", "critical"),
    ("P-102", "Pumpa rashladne vode", "L1", "high"),
    ("P-201", "Pumpa za hemikalije", "L2", "high"),
    ("P-301", "Pumpa transportna", "L3", "medium"),
    ("K-101", "Kompresor vazduha glavni", "L1", "critical"),
    ("K-102", "Kompresor vazduha rezervni", "L1", "medium"),
    ("EX-201", "Ekstruder linije 2", "L2", "critical"),
    ("EX-202", "Ekstruder pomoćni", "L2", "high"),
    ("MX-201", "Mešalica šarže", "L2", "high"),
    ("CNC-301", "CNC glodalica", "L3", "high"),
    ("CNC-302", "CNC strug", "L3", "medium"),
    ("PR-401", "Presa hidraulična 100t", "L4", "critical"),
    ("PR-402", "Presa ekscentar 40t", "L4", "medium"),
    ("TR-101", "Transporter trakasti ulaz", "L1", "medium"),
    ("TR-301", "Transporter trakasti izlaz", "L3", "medium"),
    ("VT-101", "Ventilacija hale 1", "L1", "low"),
    ("VT-201", "Ventilacija hale 2", "L2", "low"),
    ("BO-101", "Kotao parni", "L1", "critical"),
    ("CH-101", "Rashladni agregat", "L1", "high"),
    ("PK-401", "Pakerica automatska", "L4", "high"),
    ("PK-402", "Etiketirka", "L4", "medium"),
    ("DZ-501", "Dizalica mosna 5t", "L5", "high"),
    ("VK-501", "Viljuškar električni", "L5", "medium"),
    ("SU-201", "Sušara tunelska", "L2", "high"),
    ("FI-101", "Filter stanica vazduha", "L1", "medium"),
]

# ---------------------------------------------------------------------------
# Generisanje
# ---------------------------------------------------------------------------


def napravi_katalog(rnd: random.Random) -> list[dict]:
    redovi: list[dict] = []
    brojaci: dict[str, int] = {}

    for grupa in GRUPE:
        for oznaka in grupa["oznake"]:
            for proizvodjac in grupa["proizvodjaci"]:
                prefiks = grupa["prefiks"]
                brojaci[prefiks] = brojaci.get(prefiks, 0) + 1
                sifra = f"{prefiks}-{brojaci[prefiks]:03d}"

                naziv = grupa["sablon"].format(proizvodjac=proizvodjac, oznaka=oznaka)
                naziv = naziv.replace(" - ", " ").replace("  ", " ").strip()

                donja, gornja = grupa["cena"]
                cena = round(rnd.uniform(donja, gornja), -1)

                redovi.append(
                    {
                        "catalog_id": sifra,
                        "catalog_name": naziv,
                        "catalog_category": grupa["kategorija"],
                        "unit": grupa["jedinica"],
                        "unit_price_rsd": int(cena),
                    }
                )
    return redovi


def napravi_zalihe(katalog: list[dict], rnd: random.Random) -> list[dict]:
    """Zalihe za sve osim usluga.

    Raspodela stanja je namerno takva da postoji smislen udeo artikala ispod
    minimuma — inače pravila prioriteta koja zavise od zalihe nikada ne bi
    bila aktivirana u dataset-u.
    """
    redovi: list[dict] = []
    for stavka in katalog:
        if stavka["catalog_category"] == "service":
            continue

        # Minimalni nivo mora odgovarati jedinici mere. Bez toga bi se za lim
        # držalo 4 kilograma, pa bi svaki zahtev ispao ispod minimuma.
        if stavka["unit"] in ("kg", "l"):
            minimum = rnd.choice([100, 200, 300, 500, 800])
        else:
            minimum = rnd.choice([2, 3, 4, 5, 8, 10, 20])

        # 30% ispod minimuma, 15% potpuno bez zalihe, ostalo iznad
        kocka = rnd.random()
        if kocka < 0.15:
            stanje = 0
        elif kocka < 0.45:
            stanje = rnd.randint(1, max(1, minimum - 1))
        else:
            stanje = rnd.randint(minimum, minimum * 5)

        redovi.append(
            {
                "catalog_id": stavka["catalog_id"],
                "stock_on_hand": stanje,
                "stock_min_level": minimum,
                "warehouse": rnd.choice(["MAG-1", "MAG-2", "MAG-3"]),
            }
        )
    return redovi


def napravi_opremu() -> list[dict]:
    return [
        {
            "equipment_id": oznaka,
            "equipment_name": naziv,
            "production_line": linija,
            "equipment_criticality": kriticnost,
        }
        for oznaka, naziv, linija, kriticnost in OPREMA
    ]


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

    katalog = napravi_katalog(rnd)
    zalihe = napravi_zalihe(katalog, rnd)
    oprema = napravi_opremu()

    upisi_csv(IZLAZ / "catalog.csv", katalog)
    upisi_csv(IZLAZ / "inventory.csv", zalihe)
    upisi_csv(IZLAZ / "equipment.csv", oprema)

    ispod_minimuma = sum(1 for z in zalihe if z["stock_on_hand"] < z["stock_min_level"])
    manifest = {
        "version": VERZIJA,
        "seed": argumenti.seed,
        "generated_on": date.today().isoformat(),
        "generator": "scripts/generate_reference_data.py",
        "counts": {
            "catalog": len(katalog),
            "inventory": len(zalihe),
            "equipment": len(oprema),
        },
        "by_category": {
            k: sum(1 for s in katalog if s["catalog_category"] == k)
            for k in ("raw_material", "consumable", "spare_part", "service")
        },
        "stock_below_min": ispod_minimuma,
        "note": "Svi podaci su sintetički. Nijedna vrednost ne potiče iz stvarnog sistema.",
    }
    (IZLAZ / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
