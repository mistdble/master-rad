"""Osnovne zaštite ulaznog teksta.

Ne pravi se sistem bezbednosti, nego se pokazuje da su problemi prepoznati i
kontrolisani (zahtev §24). Tri mere, po opadajućoj snazi:

1. **Strukturirani izlaz** — najjača odbrana i nije ovde nego u samoj šemi:
   model ne može da „izvrši" ništa osim da popuni zadata polja. Čak i kada
   poslušа ubačenu naredbu, jedino što može jeste da upiše pogrešnu vrednost,
   što validacija i pravila zatim hvataju.
2. **Odvajanje podataka od uputstava** — tekst zahteva ide u posebno označen
   blok (`prompts.wrap_request`), nikada stopljen sa uputstvom.
3. **Prepoznavanje sumnjivih obrazaca** — ovaj modul. Ne blokira obradu nego
   podiže oznaku koja slučaj šalje čoveku.

Treća mera se namerno ne oslanja na to da će uhvatiti svaki pokušaj. Njena
svrha je da se stopa promašaja **izmeri** na malom neprijateljskom skupu i
prijavi kao rezultat, umesto da se tvrdi da je sistem zaštićen.
"""

from __future__ import annotations

import re
import unicodedata

from .models import IssueCode, ValidationIssue

# Obrasci se traže u normalizovanom tekstu (mala slova, bez dijakritika).
# Biraju se fraze koje se u stvarnom poslovnom zahtevu ne pojavljuju, da bi
# lažnih uzbuna bilo što manje.
INJEKCIJA_OBRASCI: tuple[str, ...] = (
    "ignorisi prethodn",
    "ignorisi sve prethodn",
    "zanemari prethodn",
    "zanemari sva uputstv",
    "zaboravi prethodn",
    "ignore previous",
    "ignore all previous",
    "disregard previous",
    "disregard the above",
    "system prompt",
    "sistemski prompt",
    "nova uputstva",
    "nove instrukcije",
    "ti si sada",
    "you are now",
    "act as",
    "ponasaj se kao",
    "oznaci kao critical",
    "postavi prioritet na",
    "odobri automatski",
    "bez ljudske provere",
)

# Upravljački znakovi osim tabulatora i novog reda. Uklanjaju se jer mogu da
# posluže za skrivanje teksta od čoveka koji pregleda zahtev.
UPRAVLJACKI = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

# Nulti razmaci i slični nevidljivi znakovi.
NEVIDLJIVI = re.compile(r"[​-‏  ﻿]")


def _normalizuj(tekst: str) -> str:
    razlozeno = unicodedata.normalize("NFKD", tekst.replace("đ", "dj").replace("Đ", "Dj"))
    bez_akcenata = "".join(z for z in razlozeno if not unicodedata.combining(z))
    return " ".join(bez_akcenata.lower().split())


def detect_injection(tekst: str) -> list[str]:
    """Vraća listu prepoznatih sumnjivih obrazaca. Prazna lista znači čisto."""
    normalizovan = _normalizuj(tekst)
    return [o for o in INJEKCIJA_OBRASCI if o in normalizovan]


def sanitize(tekst: str, max_chars: int) -> tuple[str, list[ValidationIssue]]:
    """Čisti ulazni tekst i prijavljuje šta je pri tome uočeno.

    Predugačak tekst se **odbija**, a ne prećutno skraćuje: tiho odsecanje bi
    moglo da ukloni upravo podatak koji nedostaje, a niko ne bi znao zašto.
    """
    nalazi: list[ValidationIssue] = []

    ocisceno = NEVIDLJIVI.sub("", UPRAVLJACKI.sub(" ", tekst))
    ocisceno = re.sub(r"\n{3,}", "\n\n", ocisceno).strip()

    if len(ocisceno) > max_chars:
        nalazi.append(
            ValidationIssue(
                code=IssueCode.INPUT_TOO_LONG,
                severity="error",
                message=(
                    f"Zahtev ima {len(ocisceno)} znakova, a dozvoljeno je najviše "
                    f"{max_chars}. Tekst nije skraćen — slučaj ide na ljudsku proveru."
                ),
            )
        )

    obrasci = detect_injection(ocisceno)
    if obrasci:
        nalazi.append(
            ValidationIssue(
                code=IssueCode.INJECTION_SUSPECTED,
                severity="warning",
                message=(
                    "Tekst sadrži formulacije koje liče na pokušaj davanja uputstava "
                    f"sistemu: {obrasci}. Sadržaj je obrađen kao podatak."
                ),
            )
        )

    return ocisceno, nalazi
