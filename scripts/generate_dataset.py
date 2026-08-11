"""Generisanje specifikacija zahteva — koraci 1, 2 i 4 metodologije.

    korak 1  izvlačenje činjenica iz kontrolisane mreže   (deterministički, seed)
    korak 2  izračunavanje tačnih oznaka pravilima domena (deterministički)
    korak 3  jezički model piše tekst iz činjenica        <- scripts/render_dataset.py
    korak 4  transformacije teksta (tipfeleri, itd.)      (deterministički, seed)

Ova skripta radi korake 1, 2 i priprema 4. Rezultat je `specs.jsonl`: za svaki
primer činjenice koje treba da se pojave u tekstu i **tačan odgovor izračunat
pre nego što tekst uopšte postoji**. Zato oznake nisu ničije mišljenje.

Generator teksta nikada ne vidi kategoriju, prioritet ni odredište. Da ih vidi,
upisao bi ih u tekst i zadatak bi se sveo na prepoznavanje ključnih reči.

Pokretanje:
    python scripts/generate_dataset.py --profile config/datasets/industrial_procurement_v1.yaml
"""

from __future__ import annotations

import argparse
import json
import random
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from reqproc.config import load_domain_config
from reqproc.dataset import (
    DatasetProfile,
    RequestSpec,
    counts_from_distribution,
    load_dataset_profile,
    weighted_choice,
    write_jsonl,
)
from reqproc.models import GroundTruth
from reqproc.rules import evaluate
from reqproc.tools.reference_data import load_table, run_tool, run_tools
from reqproc.validation import validate

PROJEKAT = Path(__file__).resolve().parents[1]

# Artikli koji zvuče uverljivo ali namerno ne postoje u šifarniku.
# Skripta dodatno proverava da ih približna pretraga zaista ne nalazi.
#
# Razvrstani su po kategoriji jer se za takav artikal kategorija ne može
# pročitati iz šifarnika. Bez toga bi tačna oznaka bila ona koju je slučajno
# dodelio plan uzorkovanja, pa bi remen bio označen kao potrošni materijal —
# a to je pogrešna oznaka, ne težak primer.
VAN_SIFARNIKA: dict[str, list[str]] = {
    "spare_part": [
        "remen klinasti SPB 1800",
        "lanac valjkasti 12B-1 duzine 3m",
        "manometar 0-16 bar radijalni",
        "termostat bimetalni 80 stepeni",
        "reduktor puzni prenos 1:30",
        "amortizer gasni 200N",
        "spojnica elasticna 24/32",
    ],
    "consumable": [
        "krpe industrijske pamucne",
        "silikon sanitarni providni",
        "traka teflonska 12mm",
    ],
    "raw_material": [
        "cev bešavna 60x4 S355",
        "ploca aluminijumska 6mm",
    ],
    "service": [
        "kalibracija dinamometra",
        "ispiranje rashladnog sistema",
    ],
}

# Raspon količine po jedinici mere. Bez ovoga bi se tražilo 300 litara ulja
# i 2 kilograma lima, pa bi zahtevi zvučali neuverljivo.
KOLICINE = {
    "kom": (1, 24),
    "kg": (5, 500),
    "l": (5, 200),
    "pak": (1, 12),
    "usl": (1, 1),
}

HITNOST = {"none": 0.35, "soon": 0.25, "urgent": 0.25, "immediate": 0.15}

# Tipovi slučajeva kojima se ne sme izostaviti podatak: bez njega pravila ne bi
# imala činjenice na osnovu kojih taj slučaj uopšte nastaje.
NEDIRLJIVA_KOMPLETNOST = {"urgency_conflict", "critical_shortage"}


# ---------------------------------------------------------------------------
# Plan uzorkovanja
# ---------------------------------------------------------------------------


def napravi_plan(profil: DatasetProfile, rnd: random.Random) -> list[dict]:
    """Pravi listu opisa primera: kategorija, stil, dužina i posebne oznake.

    Problematični slučajevi se ubacuju prvi, da bi im ciljani broj bio
    zagarantovan, a ostatak se popunjava po raspodeli kategorija.
    """
    kategorije = counts_from_distribution(profil.size, profil.category_distribution)
    preostalo = dict(kategorije)
    plan: list[dict] = []

    # Neki problematični tipovi zahtevaju određenu kategoriju.
    obavezna_kategorija = {
        "urgency_conflict": "consumable",
        "ambiguous_category": "service",
        "critical_shortage": "spare_part",
    }

    for tezak in profil.hard_cases:
        for _ in range(tezak.count):
            kategorija = obavezna_kategorija.get(tezak.id)
            if kategorija is None or preostalo.get(kategorija, 0) <= 0:
                dostupne = [k for k, n in preostalo.items() if n > 0]
                if not dostupne:
                    break
                kategorija = rnd.choice(dostupne)
            preostalo[kategorija] -= 1
            plan.append({"category": kategorija, "flags": [tezak.id]})

    for kategorija, koliko in preostalo.items():
        for _ in range(koliko):
            plan.append({"category": kategorija, "flags": []})

    # Nepotpuni zahtevi: ciljani udeo. Slučajevi sa forsiranim sukobom hitnosti
    # se izostavljaju — bez tražene količine i oznake opreme pravila ne bi imala
    # činjenice na osnovu kojih taj sukob nastaje, pa primer ne bi ispunio svrhu.
    podobni = [s for s in plan if not (set(s["flags"]) & NEDIRLJIVA_KOMPLETNOST)]
    koliko_nepotpunih = round(profil.size * profil.incomplete_ratio)
    for stavka in rnd.sample(podobni, min(koliko_nepotpunih, len(podobni))):
        if stavka["category"] == "spare_part" and rnd.random() < 0.35:
            stavka["flags"].append("missing_equipment")
        else:
            stavka["flags"].append("missing_quantity")

    for stavka in plan:
        stavka["style"] = weighted_choice(rnd, {s.id: s.weight for s in profil.styles})
        stavka["length"] = weighted_choice(rnd, profil.length_distribution)
        stavka["noise"] = [
            ime for ime, verovatnoca in profil.noise_operations.items() if rnd.random() < verovatnoca
        ]

    rnd.shuffle(plan)
    return plan


# ---------------------------------------------------------------------------
# Izbor konkretnih činjenica
# ---------------------------------------------------------------------------


def izaberi_artikal(
    katalog: list[dict], zalihe: dict[str, dict], kategorija: str, flags: list[str], rnd: random.Random
) -> dict | None:
    """Bira stavku iz šifarnika, uz uslov koji nameće problematični tip."""
    kandidati = [s for s in katalog if s["catalog_category"] == kategorija]
    if not kandidati:
        return None

    if "urgency_conflict" in flags:
        # Zaliha mora biti IZNAD minimuma, inače nema sukoba između onoga što
        # tekst sugeriše (hitno) i onoga što politika nalaže (nizak prioritet).
        iznad_minimuma = [
            s for s in kandidati
            if zalihe.get(s["catalog_id"], {}).get("stock_on_hand", 0)
            >= zalihe.get(s["catalog_id"], {}).get("stock_min_level", 1)
        ]
        if iznad_minimuma:
            kandidati = iznad_minimuma

    if "critical_shortage" in flags:
        ispod_minimuma = [
            s for s in kandidati
            if zalihe.get(s["catalog_id"], {}).get("stock_on_hand", 0)
            < zalihe.get(s["catalog_id"], {}).get("stock_min_level", 0)
        ]
        if ispod_minimuma:
            kandidati = ispod_minimuma

    return rnd.choice(kandidati)


def izaberi_kolicinu(jedinica: str, rnd: random.Random) -> float:
    donja, gornja = KOLICINE.get(jedinica, (1, 10))
    return rnd.randint(int(donja), int(gornja))


def _naziv_van_sifarnika(domen, kategorija: str, rnd: random.Random) -> str:
    """Bira naziv iz date kategorije za koji pretraga zaista ne nalazi pogodak."""
    spec = next(t for t in domen.tools if t.match == "fuzzy")
    kandidati = VAN_SIFARNIKA.get(kategorija) or []
    for naziv in rnd.sample(kandidati, len(kandidati)):
        _, zapis = run_tool(spec, {"item": naziv}, domen.base_dir)
        if not zapis.matched:
            return naziv
    raise RuntimeError(
        f"Za kategoriju '{kategorija}' nijedan pripremljen naziv ne prolazi kao "
        f"'van šifarnika' — listu VAN_SIFARNIKA treba dopuniti."
    )


# ---------------------------------------------------------------------------
# Izrada jedne specifikacije
# ---------------------------------------------------------------------------


def napravi_spec(
    redni_broj: int, stavka: dict, domen, katalog, zalihe, oprema, profil, rnd
) -> RequestSpec | None:
    flags: list[str] = list(stavka["flags"])
    kategorija = stavka["category"]

    van_sifarnika = "item_not_in_catalog" in flags
    if van_sifarnika:
        naziv = _naziv_van_sifarnika(domen, kategorija, rnd)
        jedinice_po_kategoriji = {"raw_material": "kg", "service": "usl"}
        artikal = {
            "catalog_id": None,
            "catalog_name": naziv,
            "unit": jedinice_po_kategoriji.get(kategorija, "kom"),
        }
    else:
        artikal = izaberi_artikal(katalog, zalihe, kategorija, flags, rnd)
        if artikal is None:
            return None
        naziv = artikal["catalog_name"]

    jedinica = artikal.get("unit", "kom")
    kolicina = izaberi_kolicinu(jedinica, rnd)

    # --- činjenice koje treba da se pojave u tekstu ---
    vidljivo: dict = {"item": naziv}

    # Jedinica mere se navodi samo uz količinu. Bez toga generator napiše
    # „potrebno je u kg", što ne liči na ništa što bi čovek napisao.
    if "missing_quantity" not in flags:
        vidljivo["quantity"] = kolicina
        vidljivo["unit"] = jedinica

    if kategorija == "spare_part" and "missing_equipment" not in flags:
        izbor = oprema
        if "critical_shortage" in flags:
            kriticne = [o for o in oprema if o["equipment_criticality"] == "critical"]
            izbor = kriticne or oprema
        vidljivo["equipment"] = rnd.choice(izbor)["equipment_id"]

    vidljivo["urgency_text"] = (
        "immediate" if "urgency_conflict" in flags else weighted_choice(rnd, HITNOST)
    )

    if rnd.random() < 0.25:
        vidljivo["needed_by"] = (date.today() + timedelta(days=rnd.randint(2, 30))).isoformat()

    if "multiple_items" in flags:
        drugi = izaberi_artikal(katalog, zalihe, kategorija, [], rnd)
        if drugi:
            vidljivo["additional_item"] = drugi["catalog_name"]

    # --- korak 2: tačne oznake se IZRAČUNAVAJU iz činjenica ---
    obogacenje = run_tools(domen, {**vidljivo, "category": kategorija})
    cinjenice = {**vidljivo, "category": kategorija, **obogacenje.data}

    prioritet = evaluate(domen.priority_rules, cinjenice)
    rutiranje = evaluate(domen.routing_rules, cinjenice)
    provera = validate(domen, kategorija, vidljivo)

    nasao_u_sifarniku = obogacenje.data.get("catalog_id") is not None
    konflikt = bool(prioritet.conflicting_rules or rutiranje.conflicting_rules)

    trazi_coveka = (
        not provera.is_complete
        or not nasao_u_sifarniku
        or "ambiguous_category" in flags
        or "multiple_items" in flags
        or konflikt
    )
    if konflikt:
        flags.append("rule_conflict")

    polja = {k: v for k, v in vidljivo.items() if k != "additional_item"}
    polja["catalog_id"] = obogacenje.data.get("catalog_id")

    stil = next(s for s in profil.styles if s.id == stavka["style"])
    povrsinski_naziv = naziv

    return RequestSpec(
        spec_id=f"S{redni_broj:04d}",
        domain=domen.domain,
        seed=profil.seed + redni_broj,
        visible_facts=vidljivo,
        item_surface=povrsinski_naziv,
        style_id=stil.id,
        style_instruction=stil.instruction,
        length=stavka["length"],
        noise=stavka["noise"] + (["typo"] if "misspelled_item" in flags else []),
        case_flags=flags,
        ground_truth=GroundTruth(
            category=kategorija,
            priority=prioritet.value,
            department=rutiranje.value,
            fields=polja,
            is_complete=provera.is_complete,
            missing_fields=provera.missing_fields,
            should_require_review=trazi_coveka,
        ),
    )


# ---------------------------------------------------------------------------
# Glavni tok
# ---------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--out", default=None)
    argumenti = parser.parse_args()

    profil = load_dataset_profile(argumenti.profile)
    domen = load_domain_config(PROJEKAT / "config" / "domains" / f"{profil.domain}.yaml")

    katalog = list(load_table(str(domen.base_dir / "data" / "reference" / "catalog.csv")))
    oprema = list(load_table(str(domen.base_dir / "data" / "reference" / "equipment.csv")))
    zalihe = {
        red["catalog_id"]: red
        for red in load_table(str(domen.base_dir / "data" / "reference" / "inventory.csv"))
    }

    rnd = random.Random(profil.seed)
    plan = napravi_plan(profil, rnd)

    specifikacije: list[RequestSpec] = []
    for i, stavka in enumerate(plan, start=1):
        spec = napravi_spec(i, stavka, domen, katalog, zalihe, oprema, profil, rnd)
        if spec is not None:
            specifikacije.append(spec)

    # Podela na dev i test. Stratifikovana po kategoriji da obe strane imaju
    # istu strukturu; inače bi podešavanje na dev skupu bilo pristrasno.
    po_kategoriji: dict[str, list[RequestSpec]] = {}
    for s in specifikacije:
        po_kategoriji.setdefault(s.ground_truth.category, []).append(s)

    for grupa in po_kategoriji.values():
        rnd.shuffle(grupa)
        koliko_dev = round(len(grupa) * profil.dev_ratio)
        for s in grupa[:koliko_dev]:
            s.split = "dev"

    specifikacije.sort(key=lambda s: s.spec_id)

    izlaz = Path(argumenti.out or PROJEKAT / "data" / "synthetic" / f"{profil.dataset}_specs_v{profil.version}.jsonl")
    write_jsonl(izlaz, specifikacije)

    manifest = napravi_manifest(profil, specifikacije, izlaz)
    (izlaz.parent / f"{izlaz.stem}_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


def napravi_manifest(profil: DatasetProfile, specifikacije: list[RequestSpec], izlaz: Path) -> dict:
    def broj_po(kljuc) -> dict:
        return dict(sorted(Counter(kljuc(s) for s in specifikacije).items()))

    zastave = Counter(f for s in specifikacije for f in s.case_flags)
    sukob_hitnosti = [s for s in specifikacije if "urgency_conflict" in s.case_flags]
    stvarni_sukobi = [s for s in sukob_hitnosti if s.ground_truth.priority in ("low", "medium")]

    return {
        "dataset": profil.dataset,
        "version": profil.version,
        "domain": profil.domain,
        "seed": profil.seed,
        "generated_on": date.today().isoformat(),
        "generator": "scripts/generate_dataset.py",
        "stage": "specs",  # tekstovi jos nisu generisani
        "output": str(izlaz.name),
        "total": len(specifikacije),
        "by_split": broj_po(lambda s: s.split),
        "by_category": broj_po(lambda s: s.ground_truth.category),
        "by_priority": broj_po(lambda s: s.ground_truth.priority),
        "by_department": broj_po(lambda s: s.ground_truth.department),
        "by_style": broj_po(lambda s: s.style_id),
        "by_length": broj_po(lambda s: s.length),
        "incomplete": sum(1 for s in specifikacije if not s.ground_truth.is_complete),
        "requires_review": sum(1 for s in specifikacije if s.ground_truth.should_require_review),
        "case_flags": dict(sorted(zastave.items())),
        "urgency_conflict_effective": (
            f"{len(stvarni_sukobi)}/{len(sukob_hitnosti)} primera sa forsiranom hitnošću "
            f"zaista ima nizak poslovni prioritet"
        ),
        "note": "Oznake su izracunate pravilima domena PRE generisanja teksta.",
    }


if __name__ == "__main__":
    main()
