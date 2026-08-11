"""Specifikacije zahteva za drugi domen (IT podrška) — koraci 1 i 2.

Isti postupak kao u primarnom domenu: prvo se izvuku činjenice, zatim se
**pravilima domena izračunaju** tačne oznake, i tek onda (u `render_dataset.py`)
jezički model piše tekst.

Skripta je zasebna zato što je izbor činjenica po prirodi vezan za domen — to
je eksperimentalna oprema, ne deo sistema. Ono što se ne menja je `src/reqproc`:
učitavanje konfiguracije, alati, pravila, validacija i ocena rade nepromenjeni.

Pokretanje:
    python scripts/generate_dataset_it.py --profile config/datasets/it_support_v1.yaml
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

# Problemi opisani laički, koje katalog usluga ne prepoznaje.
VAN_KATALOGA: dict[str, list[str]] = {
    "hardware_fault": ["nesto zvrji u kucistu", "ekran treperi na svakih par minuta"],
    "software_issue": ["polje za datum se ponasa cudno", "brojevi se sami zaokruzuju"],
    "network": ["stranice se ucitavaju na preskok", "veza pukne kad se udaljim od stola"],
    "access_request": ["treba mi ono odobrenje za onaj modul", "kolega ne vidi isto sto i ja"],
}

LOKACIJE = [
    "Kancelarija 204", "Kancelarija 111", "Pogon L1", "Pogon L2", "Magacin",
    "Otprema", "Racunovodstvo", "Uprava", "Komandna soba", "Arhiva",
]

HITNOST = {"none": 0.25, "soon": 0.25, "urgent": 0.30, "immediate": 0.20}

# Slucajevi kojima se ne sme izostaviti podatak — bez njega pravila nemaju
# cinjenicu na osnovu koje slucaj uopste nastaje.
NEDIRLJIVA_KOMPLETNOST = {"urgency_conflict", "critical_asset"}


def napravi_plan(profil: DatasetProfile, rnd: random.Random) -> list[dict]:
    kategorije = counts_from_distribution(profil.size, profil.category_distribution)
    preostalo = dict(kategorije)
    plan: list[dict] = []

    obavezna = {"urgency_conflict": "software_issue", "critical_asset": "hardware_fault"}

    for tezak in profil.hard_cases:
        for _ in range(tezak.count):
            kategorija = obavezna.get(tezak.id)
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

    podobni = [s for s in plan if not (set(s["flags"]) & NEDIRLJIVA_KOMPLETNOST)]
    for stavka in rnd.sample(podobni, min(round(profil.size * profil.incomplete_ratio), len(podobni))):
        stavka["flags"].append("missing_users" if stavka["category"] != "hardware_fault"
                               or rnd.random() < 0.5 else "missing_asset")

    for stavka in plan:
        stavka["style"] = weighted_choice(rnd, {s.id: s.weight for s in profil.styles})
        stavka["length"] = weighted_choice(rnd, profil.length_distribution)
        stavka["noise"] = [i for i, p in profil.noise_operations.items() if rnd.random() < p]

    rnd.shuffle(plan)
    return plan


def _van_kataloga(domen, kategorija: str, rnd: random.Random) -> str:
    spec = next(t for t in domen.tools if t.match == "fuzzy")
    for naziv in rnd.sample(VAN_KATALOGA[kategorija], len(VAN_KATALOGA[kategorija])):
        _, zapis = run_tool(spec, {"issue": naziv}, domen.base_dir)
        if not zapis.matched:
            return naziv
    raise RuntimeError(f"Za '{kategorija}' treba dopuniti listu VAN_KATALOGA.")


def napravi_spec(i: int, stavka: dict, domen, usluge, uredjaji, profil, rnd) -> RequestSpec | None:
    flags = list(stavka["flags"])
    kategorija = stavka["category"]

    if "issue_not_in_catalog" in flags:
        opis = _van_kataloga(domen, kategorija, rnd)
    else:
        kandidati = [u for u in usluge if u["service_category"] == kategorija]
        if not kandidati:
            return None
        opis = rnd.choice(kandidati)["service_name"]

    vidljivo: dict = {"issue": opis}

    if "missing_users" not in flags:
        # Sukob hitnosti nastaje kada problem pogadja jednog coveka.
        vidljivo["affected_users"] = 1 if "urgency_conflict" in flags else rnd.choice(
            [1, 1, 2, 3, 5, 8, 12, 20, 35, 60]
        )

    if kategorija == "hardware_fault" and "missing_asset" not in flags:
        izbor = uredjaji
        if "critical_asset" in flags:
            izbor = [u for u in uredjaji if u["asset_criticality"] == "critical"] or uredjaji
        uredjaj = rnd.choice(izbor)
        vidljivo["asset"] = uredjaj["asset_id"]
        vidljivo["location"] = uredjaj["asset_site"]
    elif rnd.random() < 0.5:
        vidljivo["location"] = rnd.choice(LOKACIJE)

    vidljivo["urgency_text"] = (
        "immediate" if "urgency_conflict" in flags else weighted_choice(rnd, HITNOST)
    )
    if rnd.random() < 0.2:
        vidljivo["needed_by"] = (date.today() + timedelta(days=rnd.randint(1, 14))).isoformat()

    # --- korak 2: oznake se IZRACUNAVAJU istim mehanizmom kao u primarnom domenu
    obogacenje = run_tools(domen, {**vidljivo, "category": kategorija})
    cinjenice = {**vidljivo, "category": kategorija, **obogacenje.data}

    prioritet = evaluate(domen.priority_rules, cinjenice)
    rutiranje = evaluate(domen.routing_rules, cinjenice)
    provera = validate(domen, kategorija, vidljivo)

    prepoznato = obogacenje.data.get("service_id") is not None
    konflikt = bool(prioritet.conflicting_rules or rutiranje.conflicting_rules)
    if konflikt:
        flags.append("rule_conflict")

    polja = dict(vidljivo)
    polja["service_id"] = obogacenje.data.get("service_id")

    stil = next(s for s in profil.styles if s.id == stavka["style"])
    return RequestSpec(
        spec_id=f"S{i:04d}",
        domain=domen.domain,
        seed=profil.seed + i,
        visible_facts=vidljivo,
        item_surface=opis,
        style_id=stil.id,
        style_instruction=stil.instruction,
        length=stavka["length"],
        noise=stavka["noise"],
        case_flags=flags,
        ground_truth=GroundTruth(
            category=kategorija,
            priority=prioritet.value,
            department=rutiranje.value,
            fields=polja,
            is_complete=provera.is_complete,
            missing_fields=provera.missing_fields,
            should_require_review=(
                not provera.is_complete
                or not prepoznato
                or "ambiguous_category" in flags
                or konflikt
            ),
        ),
        split="test",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", default="config/datasets/it_support_v1.yaml")
    parser.add_argument("--out", default=None)
    argumenti = parser.parse_args()

    profil = load_dataset_profile(PROJEKAT / argumenti.profile)
    domen = load_domain_config(PROJEKAT / "config" / "domains" / f"{profil.domain}.yaml")

    usluge = list(load_table(str(domen.base_dir / "data" / "reference" / "it_services.csv")))
    uredjaji = list(load_table(str(domen.base_dir / "data" / "reference" / "it_assets.csv")))

    rnd = random.Random(profil.seed)
    plan = napravi_plan(profil, rnd)
    specifikacije = [
        s for i, stavka in enumerate(plan, start=1)
        if (s := napravi_spec(i, stavka, domen, usluge, uredjaji, profil, rnd)) is not None
    ]
    specifikacije.sort(key=lambda s: s.spec_id)

    izlaz = Path(argumenti.out or PROJEKAT / "data" / "synthetic" / f"{profil.dataset}_specs_v{profil.version}.jsonl")
    write_jsonl(izlaz, specifikacije)

    def broj_po(f):
        return dict(sorted(Counter(f(s) for s in specifikacije).items()))

    manifest = {
        "dataset": profil.dataset,
        "version": profil.version,
        "domain": profil.domain,
        "seed": profil.seed,
        "generated_on": date.today().isoformat(),
        "generator": "scripts/generate_dataset_it.py",
        "stage": "specs",
        "total": len(specifikacije),
        "by_category": broj_po(lambda s: s.ground_truth.category),
        "by_priority": broj_po(lambda s: s.ground_truth.priority),
        "by_department": broj_po(lambda s: s.ground_truth.department),
        "incomplete": sum(1 for s in specifikacije if not s.ground_truth.is_complete),
        "requires_review": sum(1 for s in specifikacije if s.ground_truth.should_require_review),
        "case_flags": dict(sorted(Counter(f for s in specifikacije for f in s.case_flags).items())),
        "note": "Oznake izracunate pravilima domena PRE generisanja teksta.",
    }
    (izlaz.parent / f"{izlaz.stem}_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
