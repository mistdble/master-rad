"""Učitavanje i sastavljanje promptova.

Promptovi su u zasebnim fajlovima i verzionisani imenom (`extraction_v1.md`).
Razlog je reproduktivnost: verzija prompta ulazi u trag izvršenja, pa se za
svaki rezultat zna kojim je tekstom dobijen. Menjanje prompta bez promene
verzije nije dozvoljeno posle zamrzavanja eksperimenta.

Domenski deo prompta — spisak kategorija i polja — sastavlja se iz
konfiguracije, pa isti fajl služi svim domenima.
"""

from __future__ import annotations

from pathlib import Path

from .config import DomainConfig

# Granica oko korisničkog teksta. Model dobija jasno obeležen blok podataka
# umesto teksta stopljenog sa uputstvima — prva i najjednostavnija mera protiv
# pokušaja ubacivanja naredbi kroz sadržaj zahteva.
POCETAK_ZAHTEVA = "<<<POCETAK ZAHTEVA>>>"
KRAJ_ZAHTEVA = "<<<KRAJ ZAHTEVA>>>"


class PromptError(Exception):
    """Fajl prompta ne postoji ili nije upotrebljiv."""


def load_prompt(config: DomainConfig, kljuc: str) -> tuple[str, str]:
    """Učitava sirov tekst prompta. Vraća (tekst, verzija).

    Verzija je ime fajla bez ekstenzije, npr. `extraction_v1`.
    """
    relativna = config.prompts.get(kljuc)
    if not relativna:
        raise PromptError(f"Domen '{config.domain}' nema definisan prompt '{kljuc}'")

    putanja = Path(config.base_dir or ".") / relativna
    if not putanja.is_file():
        raise PromptError(f"Fajl prompta ne postoji: {putanja}")

    return putanja.read_text(encoding="utf-8"), putanja.stem


def _spisak_kategorija(config: DomainConfig) -> str:
    return "\n".join(f"- {k}" for k in config.enums.categories)


def _spisak_polja(config: DomainConfig) -> str:
    redovi = []
    for spec in config.fields:
        oznake = []
        if spec.required:
            oznake.append("obavezno")
        if spec.required_when:
            uslovi = ", ".join(f"{k}={v}" for k, v in spec.required_when.items())
            oznake.append(f"obavezno kada {uslovi}")
        if spec.values:
            oznake.append("dozvoljene vrednosti: " + ", ".join(spec.values))

        opis = spec.description.strip().replace("\n", " ")
        sufiks = f" [{'; '.join(oznake)}]" if oznake else ""
        redovi.append(f"- {spec.name} ({spec.type}): {opis}{sufiks}")
    return "\n".join(redovi)


def render_system_prompt(config: DomainConfig, kljuc: str) -> tuple[str, str]:
    """Sastavlja uputstvo za model iz šablona i domenske konfiguracije."""
    sablon, verzija = load_prompt(config, kljuc)
    tekst = sablon.format(
        domain_description=config.description.strip().replace("\n", " "),
        category_list=_spisak_kategorija(config),
        field_list=_spisak_polja(config),
        language=config.language,
    )
    return tekst, verzija


def wrap_request(tekst: str) -> str:
    """Pakuje korisnički tekst u jasno obeležen blok podataka."""
    return f"{POCETAK_ZAHTEVA}\n{tekst}\n{KRAJ_ZAHTEVA}"
