"""Generisanje tekstova zahteva iz specifikacija — korak 3 i 4 metodologije.

Ulaz su specifikacije koje je proizveo `generate_dataset.py`: činjenice i
**već izračunate tačne oznake**. Ovde jezički model dobija jedini zadatak koji
mu pripada — da te činjenice iskaže kao rečenicu. Zatim se deterministički
primenjuju transformacije teksta i zapisuje konačan skup.

Zašto je to važno: generator nikada ne vidi kategoriju, prioritet ni službu.
Da ih vidi, upisao bi ih u tekst i zadatak bi se sveo na prepoznavanje ključnih
reči, pa bi i baseline i model dobili veštački visok rezultat. Obrazloženje i
pretnje validnosti: docs/03, sekcija 2.

Posle generisanja se proverava da li su tražene činjenice zaista završile u
tekstu. Ako nisu, oznake više ne bi odgovarale tekstu — takav primer se
označava i ulazi u ručnu proveru umesto da tiho pokvari skup.

Pokretanje:
    python scripts/render_dataset.py --specs data/synthetic/procurement_specs_v1.0.0.jsonl --limit 10
"""

from __future__ import annotations

import argparse
import json
import random
import re
from datetime import date
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, Field

from reqproc.config import load_domain_config
from reqproc.dataset import (
    DatasetProfile,
    RequestSpec,
    apply_noise,
    load_dataset_profile,
    read_specs,
    write_jsonl,
)
from reqproc.models import DatasetExample, GenerationMeta
from reqproc.prompts import load_prompt, render_system_prompt
from reqproc.tools.reference_data import normalizuj

PROJEKAT = Path(__file__).resolve().parents[1]

# Činjenice koje se ne diktiraju generatoru kao vrednost nego kao uputstvo.
PREKO_UPUTSTVA = {"urgency_text"}

# Male količine se u srpskom prirodno pišu rečima („jedna traka", „dva komada").
# Provera to mora prihvatiti, inače prijavljuje grešku tamo gde je greške nema —
# a takav tekst je i koristan, jer izdvajanje broja iz reči jeste deo zadatka.
BROJEVI_RECIMA: dict[int, tuple[str, ...]] = {
    1: ("jedan", "jedna", "jedno", "jednu", "jednog", "jednim"),
    2: ("dva", "dve", "dvoje"),
    3: ("tri",),
    4: ("cetiri",),
    5: ("pet",),
    6: ("sest",),
    7: ("sedam",),
    8: ("osam",),
    9: ("devet",),
    10: ("deset",),
    12: ("dvanaest",),
}


class GeneratedText(BaseModel):
    """Strukturiran izlaz generatora — samo tekst, bez ičega uz njega."""

    text: str = Field(description="Tekst zahteva, bez naslova i objasnjenja.")


# ---------------------------------------------------------------------------
# Sastavljanje zadatka za generator
# ---------------------------------------------------------------------------


def opisi_cinjenice(spec: RequestSpec, profil: DatasetProfile) -> str:
    """Sastavlja spisak činjenica za generator.

    Za činjenice koje se prenose kao uputstvo bira se jedna od više varijanti,
    po seed-u primera. Time se izbegava da se ista formulacija ponovi kroz ceo
    skup i postane ključna reč koja odaje tačan odgovor.
    """
    rnd = random.Random(spec.seed)
    redovi: list[str] = []

    for ime, vrednost in spec.visible_facts.items():
        if vrednost is None:
            continue
        if ime in PREKO_UPUTSTVA:
            varijante = profil.fact_hints.get(ime, {}).get(str(vrednost)) or []
            if varijante:
                redovi.append(f"- {rnd.choice(varijante).strip()}")
            continue
        redovi.append(f"- {ime}: {vrednost}")

    return "\n".join(redovi)


def sastavi_zadatak(spec: RequestSpec, profil: DatasetProfile) -> str:
    delovi = [
        "CINJENICE koje moraju biti u tekstu:",
        opisi_cinjenice(spec, profil),
        "",
        f"STIL: {spec.style_instruction}",
        f"DUZINA: {profil.length_hints.get(spec.length, spec.length)}",
    ]

    dodatna = [profil.case_hints[f] for f in spec.case_flags if f in profil.case_hints]
    if dodatna:
        delovi += ["", "DODATNO: " + " ".join(u.strip() for u in dodatna)]

    return "\n".join(delovi)


# ---------------------------------------------------------------------------
# Provera da su činjenice zaista u tekstu
# ---------------------------------------------------------------------------


def ocisti(tekst: str) -> str:
    """Ispravlja artefakte strukturiranog izlaza.

    Model ponekad upiše doslovne znakove `\\n` umesto pravog preloma reda.
    Takav tekst ne bi napisao nijedan čovek i pokvario bi primer.
    """
    return tekst.replace("\\n", "\n").replace("\\t", " ").strip()


def proveri_cinjenice(tekst: str, spec: RequestSpec, profil: DatasetProfile) -> list[str]:
    """Vraća imena činjenica koje nisu pronađene u generisanom tekstu.

    **Proverava se tekst pre primene šuma.** Šum namerno kvari oznake
    („VT-101" postane „vt-1O1") i to su korisni teški primeri, ne greške.
    Kada bi se proveravao pokvaren tekst, prava greška — da je generator
    činjenicu prosto izostavio — utopila bi se u lažne uzbune.

    Provera je namerno blaga: traži se broj kao cifra ili reč, i oznaka opreme
    kao niz znakova. Naziv artikla se ne proverava doslovno jer ga generator
    sme napisati malo drugačije — to i jeste svrha varijacije.
    """
    normalizovan = normalizuj(tekst)
    nedostaju: list[str] = []

    ime_broja = profil.verify_number_field
    broj = spec.visible_facts.get(ime_broja) if ime_broja else None
    if broj is not None:
        kao_ceo = int(broj) if float(broj) == int(broj) else None
        obrasci = [str(broj)]
        if kao_ceo is not None:
            obrasci.append(str(kao_ceo))
            obrasci.extend(BROJEVI_RECIMA.get(kao_ceo, ()))
        if not any(re.search(rf"\b{re.escape(o)}\b", normalizovan) for o in obrasci):
            nedostaju.append(ime_broja)

    ime_teksta = profil.verify_text_field
    oznaka = spec.visible_facts.get(ime_teksta) if ime_teksta else None
    if oznaka and normalizuj(str(oznaka)) not in normalizovan:
        nedostaju.append(ime_teksta)

    return nedostaju


# ---------------------------------------------------------------------------
# Glavni tok
# ---------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--profile", default="config/datasets/industrial_procurement_v1.yaml")
    parser.add_argument("--specs", required=True)
    parser.add_argument("--out", default=None)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--model", default=None)
    parser.add_argument("--concurrency", type=int, default=4)
    argumenti = parser.parse_args()

    load_dotenv(PROJEKAT / ".env")

    profil = load_dataset_profile(PROJEKAT / argumenti.profile)
    domen = load_domain_config(PROJEKAT / "config" / "domains" / f"{profil.domain}.yaml")
    specifikacije = read_specs(argumenti.specs)
    if argumenti.limit:
        specifikacije = specifikacije[: argumenti.limit]

    import os

    from reqproc.llm.openai_provider import OpenAIProvider

    model = argumenti.model or os.getenv("REQPROC_GENERATOR_MODEL", "gpt-4o-mini")
    # Generator je namerno drugi model od onog koji se evaluira. Rezonovanje se
    # izricito iskljucuje jer ga model bez te sposobnosti odbija.
    provajder = OpenAIProvider(model=model, reasoning_effort=None)

    uputstvo, verzija_prompta = render_system_prompt(domen, "generation")

    print(f"Specifikacija: {len(specifikacije)}  |  generator: {model}  |  prompt: {verzija_prompta}\n")

    from concurrent.futures import ThreadPoolExecutor

    def _generisi(spec: RequestSpec, dopuna: str = "") -> tuple[str, str]:
        odgovor = provajder.complete_structured(
            instructions=uputstvo,
            user=sastavi_zadatak(spec, profil) + dopuna,
            schema=GeneratedText,
            cache_key=f"generation:{verzija_prompta}",
        )
        if not odgovor.ok or odgovor.parsed is None:
            return "", f"generisanje nije uspelo: {odgovor.error}"
        return ocisti(odgovor.parsed.text), ""

    def napravi(spec: RequestSpec) -> DatasetExample:
        sirov, napomena = _generisi(spec)
        nedostaju = proveri_cinjenice(sirov, spec, profil) if sirov else ["sve"]

        # Jedan ponovni pokušaj sa izričitom napomenom. Izostavljena činjenica
        # znači da tačna oznaka više ne odgovara tekstu, pa takav primer ne sme
        # tiho da uđe u skup.
        if nedostaju and sirov:
            sirov, napomena = _generisi(
                spec,
                "\n\nVAZNO: prethodni pokusaj je izostavio ove obavezne podatke: "
                f"{', '.join(nedostaju)}. Obavezno ih ukljuci u tekst.",
            )
            nedostaju = proveri_cinjenice(sirov, spec, profil) if sirov else ["sve"]

        if nedostaju:
            napomena = (napomena + " | " if napomena else "") + (
                f"cinjenice nedostaju i posle ponovnog pokusaja: {nedostaju}"
            )

        # Korak 4: transformacije se primenjuju POSLE provere, sa seed-om, pa su
        # potpuno ponovljive. Šum sme da pokvari oznaku — to je i svrha.
        tekst = apply_noise(sirov, spec.noise, spec.seed) if sirov else ""

        return DatasetExample(
            request_id=spec.spec_id.replace("S", "req_"),
            text=tekst,
            domain=spec.domain,
            ground_truth=spec.ground_truth,
            generation=GenerationMeta(
                spec_id=spec.spec_id,
                seed=spec.seed,
                style=spec.style_id,
                length=spec.length,
                noise=spec.noise,
                generator_model=model,
                verified_by_human=False,
                notes=napomena or None,
            ),
            split=spec.split,
            subset="synthetic",
        )

    with ThreadPoolExecutor(max_workers=argumenti.concurrency) as izvrsilac:
        primeri = list(izvrsilac.map(napravi, specifikacije))

    izlaz = Path(argumenti.out or PROJEKAT / "data" / "synthetic" / f"{profil.dataset}_v{profil.version}.jsonl")
    write_jsonl(izlaz, primeri)

    sa_problemom = [p for p in primeri if p.generation.notes]
    duzine = [len(p.text.split()) for p in primeri if p.text]

    manifest = {
        "dataset": profil.dataset,
        "version": profil.version,
        "domain": profil.domain,
        "stage": "texts",
        "generated_on": date.today().isoformat(),
        "generator_model": model,
        "generation_prompt": verzija_prompta,
        "seed_base": profil.seed,
        "n": len(primeri),
        "words": {
            "min": min(duzine) if duzine else 0,
            "median": sorted(duzine)[len(duzine) // 2] if duzine else 0,
            "max": max(duzine) if duzine else 0,
        },
        "needs_attention": len(sa_problemom),
        "needs_attention_ids": [p.request_id for p in sa_problemom][:50],
        "note": (
            "Generator nije video kategoriju, prioritet ni sluzbu. "
            "Oznake su izracunate pravilima pre generisanja teksta."
        ),
    }
    (izlaz.parent / f"{izlaz.stem}_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    print(f"\nUpisano: {izlaz}")
    print("\n--- prva tri primera ---")
    for p in primeri[:3]:
        print(f"\n[{p.request_id}] stil={p.generation.style} sum={p.generation.noise}")
        print(f"  {p.text}")
        print(
            f"  -> kategorija={p.ground_truth.category} prioritet={p.ground_truth.priority} "
            f"sluzba={p.ground_truth.department} kompletno={p.ground_truth.is_complete}"
        )


if __name__ == "__main__":
    main()
