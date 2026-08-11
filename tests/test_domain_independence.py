"""Provera da jezgro sistema ne sadrži domensku logiku.

Ovo je izvršni oblik glavne arhitektonske tvrdnje rada. Tvrdnja „sistem je
generičan" se ovde ne opisuje nego proverava: nijedna vrednost iz bilo koje
domenske konfiguracije ne sme se pojaviti u programskom kodu u `src/`.

Ako ovaj test padne, znači da je domenska logika procurila u jezgro i da bi
prelazak na drugi domen zahtevao izmenu koda — čime tvrdnja o generičnosti
prestaje da važi. Vidi docs/02, sekcija 1.
"""

from __future__ import annotations

from pathlib import Path

import yaml

# Reči koje su istovremeno vrednost u nekom domenu i uobičajen programerski
# pojam. Njih ne posmatramo kao domensko curenje.
OPSTE_RECI = {
    "service",
    "maintenance",
    "low",
    "medium",
    "high",
    "critical",
    "none",
    "soon",
    "urgent",
    "immediate",
    # Dodato pri uvođenju drugog domena: te reči su tamo imena službi, ali su
    # istovremeno uobičajeni programerski pojmovi. Modul `security.py` bavi se
    # čišćenjem ulaza i nema veze sa istoimenom službom — to je poklapanje
    # imena, ne curenje domena.
    "security",
    "network",
}

# Domenski pojmovi na srpskom koji nikako ne smeju biti u jezgru.
SRPSKI_DOMENSKI_POJMOVI = [
    "nabavk",
    "lezaj",
    "ležaj",
    "magacin",
    "rukavic",
    "pumpa",
]


def _izvorni_fajlovi(koren: Path) -> list[Path]:
    return sorted((koren / "src").rglob("*.py"))


def _domenske_vrednosti(koren: Path) -> set[str]:
    """Skuplja sve vrednosti iz enum-a svih domenskih konfiguracija."""
    vrednosti: set[str] = set()
    for putanja in (koren / "config" / "domains").glob("*.yaml"):
        podaci = yaml.safe_load(putanja.read_text(encoding="utf-8")) or {}
        for lista in (podaci.get("enums") or {}).values():
            vrednosti |= set(lista)
    return {v for v in vrednosti if v.lower() not in OPSTE_RECI}


def test_postoje_izvorni_fajlovi(putanja_projekta):
    """Zaštita od lažno pozitivnog rezultata ako se struktura promeni."""
    assert _izvorni_fajlovi(putanja_projekta), "nijedan .py fajl nije pronađen u src/"


def test_jezgro_ne_sadrzi_vrednosti_iz_domenskih_konfiguracija(putanja_projekta):
    zabranjeno = _domenske_vrednosti(putanja_projekta)
    assert zabranjeno, "nijedna domenska konfiguracija nije pronađena"

    nalazi: list[str] = []
    for fajl in _izvorni_fajlovi(putanja_projekta):
        sadrzaj = fajl.read_text(encoding="utf-8")
        for pojam in zabranjeno:
            if pojam in sadrzaj:
                nalazi.append(f"{fajl.relative_to(putanja_projekta)}: '{pojam}'")

    assert not nalazi, "Domenski pojmovi pronađeni u jezgru:\n  " + "\n  ".join(nalazi)


def test_jezgro_ne_sadrzi_srpske_domenske_pojmove(putanja_projekta):
    nalazi: list[str] = []
    for fajl in _izvorni_fajlovi(putanja_projekta):
        sadrzaj = fajl.read_text(encoding="utf-8").lower()
        for pojam in SRPSKI_DOMENSKI_POJMOVI:
            if pojam in sadrzaj:
                nalazi.append(f"{fajl.relative_to(putanja_projekta)}: '{pojam}'")

    assert not nalazi, "Domenski pojmovi pronađeni u jezgru:\n  " + "\n  ".join(nalazi)


def test_llm_sdk_se_uvozi_samo_u_llm_sloju(putanja_projekta):
    """Provajder mora biti zamenljiv — SDK sme da postoji samo iza interfejsa.

    Vidi docs/01, nefunkcionalni zahtev N3.
    """
    prekrsaji = []
    for fajl in _izvorni_fajlovi(putanja_projekta):
        if fajl.parent.name == "llm":
            continue
        sadrzaj = fajl.read_text(encoding="utf-8")
        if "import openai" in sadrzaj or "from openai" in sadrzaj:
            prekrsaji.append(str(fajl.relative_to(putanja_projekta)))

    assert not prekrsaji, "SDK provajdera se uvozi izvan llm/ sloja:\n  " + "\n  ".join(prekrsaji)
