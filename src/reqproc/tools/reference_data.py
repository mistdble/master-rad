"""Alati: pretraga referentnih podataka (simulirani informacioni sistem).

Svi alati u sistemu rade istu stvar — traže red u CSV tabeli, tačno ili
približno — pa postoji jedan generički mehanizam umesto zasebnog koda po alatu.
Šta koji alat radi u potpunosti određuje `ToolSpec` u domenskoj konfiguraciji.
Time dodavanje alata za novi domen ne zahteva pisanje koda.

Približna pretraga postoji zato što ljudi greše u kucanju: izostavljaju razmak
pre oznake, pišu slovo O umesto nule, ne koriste dijakritike. Poređenje se radi
nad normalizovanim tekstom, uz `rapidfuzz`.
"""

from __future__ import annotations

import csv
import re
import time
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any

from rapidfuzz import fuzz, process

from ..config import DomainConfig, ToolSpec
from ..models import Enrichment, ToolCallRecord
from ..rules import pravilo_se_poklapa, uporedi_operatorom

SCORERS = {
    "token_set": fuzz.token_set_ratio,
    "partial_token_set": fuzz.partial_token_set_ratio,
    "wratio": fuzz.WRatio,
}

# Slova koja se ne razlažu na osnovni znak + akcenat, pa ih treba mapirati ručno.
POSEBNA_SLOVA = {"đ": "dj", "Đ": "dj", "ђ": "dj", "Ђ": "dj"}

# Granica između slova i cifre. Oznake se u praksi pišu i spojeno i razdvojeno,
# a poređenje po tokenima ih mora videti isto.
GRANICA_SLOVO_CIFRA = re.compile(r"(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z])")


class ToolError(Exception):
    """Referentni podaci se ne mogu učitati."""


# ---------------------------------------------------------------------------
# Učitavanje tabela
# ---------------------------------------------------------------------------


def _kao_vrednost(tekst: str) -> Any:
    """Pretvara tekst iz CSV-a u broj kada je to moguće.

    Bez ovoga bi sve bilo tekst, pa bi numerička pravila ("stanje ispod
    minimuma") tiho prestala da se poklapaju.
    """
    t = tekst.strip()
    if not t:
        return None
    try:
        return int(t)
    except ValueError:
        pass
    try:
        return float(t)
    except ValueError:
        return t


@lru_cache(maxsize=32)
def load_table(putanja: str) -> tuple[dict[str, Any], ...]:
    """Učitava CSV tabelu. Rezultat se kešira jer se tabele ne menjaju tokom rada."""
    p = Path(putanja)
    if not p.is_file():
        raise ToolError(f"Referentni podaci ne postoje: {p}")

    with p.open(encoding="utf-8", newline="") as f:
        citac = csv.DictReader(f)
        return tuple({k: _kao_vrednost(v or "") for k, v in red.items()} for red in citac)


def normalizuj(tekst: str) -> str:
    """Priprema teksta za približno poređenje.

    Radi tri stvari, i svaka rešava konkretan problem iz prakse:

    1. Uklanja dijakritike — isti pojam se piše i sa kvačicama i bez njih.
    2. Prevodi u mala slova.
    3. Razdvaja slova od cifara. Bez toga se oznaka napisana spojeno tretira kao
       jedan token i poređenje po tokenima je promaši; sa razdvajanjem se
       spojeno i razdvojeno pisanje izjednačavaju.
    """
    for slovo, zamena in POSEBNA_SLOVA.items():
        tekst = tekst.replace(slovo, zamena)
    razlozeno = unicodedata.normalize("NFKD", tekst)
    bez_akcenata = "".join(z for z in razlozeno if not unicodedata.combining(z))
    razdvojeno = GRANICA_SLOVO_CIFRA.sub(" ", bez_akcenata.lower())
    return " ".join(razdvojeno.split())


# ---------------------------------------------------------------------------
# Izvršavanje jednog alata
# ---------------------------------------------------------------------------


def _tacna_pretraga(spec: ToolSpec, tabela: tuple[dict, ...], kljuc: Any) -> dict | None:
    for red in tabela:
        if red.get(spec.key_column) == kljuc:
            return red
    return None


def best_match(spec: ToolSpec, base_dir: Path, upit: str) -> tuple[dict | None, float]:
    """Najbolji približan pogodak za dati upit, ili (None, skor) ako je preslab.

    Izdvojeno iz `run_tool` da bi isti postupak poređenja mogao da koristi i
    rule-based baseline, koji pretražuje više isečaka istog teksta.
    """
    tabela = load_table(str(base_dir / spec.source))
    return _priblizna_pretraga(spec, tabela, upit)


def _priblizna_pretraga(
    spec: ToolSpec, tabela: tuple[dict, ...], upit: str
) -> tuple[dict | None, float]:
    kandidati = [normalizuj(str(red.get(spec.match_column, ""))) for red in tabela]
    nadjeno = process.extractOne(normalizuj(upit), kandidati, scorer=SCORERS[spec.scorer])
    if nadjeno is None:
        return None, 0.0

    _, skor, indeks = nadjeno
    skor = skor / 100.0
    if skor < spec.min_score:
        return None, skor
    return tabela[indeks], skor


def _izvedene_cinjenice(spec: ToolSpec, cinjenice: dict[str, Any]) -> dict[str, Any]:
    """Računa činjenice izvedene poređenjem, prema specifikaciji alata.

    Ako neki od učesnika u poređenju nedostaje, izvedena činjenica se ne
    postavlja — pravila je onda prosto neće naći, umesto da se izmisli vrednost.
    """
    rezultat: dict[str, Any] = {}
    for d in spec.derived:
        leva = cinjenice.get(d.left)
        desna = d.value if d.right is None else cinjenice.get(d.right)
        if leva is None or desna is None:
            continue
        rezultat[d.name] = uporedi_operatorom(d.op, desna, leva)
    return rezultat


def run_tool(
    spec: ToolSpec, cinjenice: dict[str, Any], base_dir: Path
) -> tuple[dict[str, Any], ToolCallRecord]:
    """Izvršava jedan alat nad tekućim skupom činjenica.

    Returns:
        Par (nove činjenice, zapis poziva). Nove činjenice su ograničene na ono
        što je alat u konfiguraciji deklarisao kroz `produces`.
    """
    pocetak = time.perf_counter()
    izvor = str(base_dir / spec.source)

    ulaz = spec.query_field if spec.match == "fuzzy" else spec.key
    vrednost_ulaza = cinjenice.get(ulaz) if ulaz else None

    def _zapis(**kwargs: Any) -> ToolCallRecord:
        return ToolCallRecord(
            tool=spec.name,
            arguments={ulaz: vrednost_ulaza},
            duration_ms=(time.perf_counter() - pocetak) * 1000,
            **kwargs,
        )

    if vrednost_ulaza is None or (isinstance(vrednost_ulaza, str) and not vrednost_ulaza.strip()):
        return {}, _zapis(ok=True, skipped=True)

    # Alat koji po prirodi stvari nije primenljiv se preskače, a ne prijavljuje
    # kao promašaj. Inače bi svaki takav slučaj bez potrebe išao čoveku.
    if spec.applies_when is not None and not pravilo_se_poklapa(spec.applies_when, cinjenice):
        return {}, _zapis(ok=True, skipped=True)

    try:
        tabela = load_table(izvor)
    except ToolError as e:
        return {}, _zapis(ok=False, error=str(e))

    skor = 1.0
    if spec.match == "fuzzy":
        red, skor = _priblizna_pretraga(spec, tabela, str(vrednost_ulaza))
    else:
        red = _tacna_pretraga(spec, tabela, vrednost_ulaza)

    if red is None:
        return {}, _zapis(ok=True, matched=False, result=None)

    nove: dict[str, Any] = {ime: red[ime] for ime in spec.produces if ime in red}
    if spec.score_fact:
        nove[spec.score_fact] = round(skor, 4)

    # Izvedene činjenice mogu da koriste i tek dobijene vrednosti iz tabele.
    nove.update(_izvedene_cinjenice(spec, {**cinjenice, **nove}))

    # Alat sme da postavi samo ono što je deklarisao.
    nove = {k: v for k, v in nove.items() if k in spec.produces}

    return nove, _zapis(ok=True, matched=True, result=nove)


# ---------------------------------------------------------------------------
# Izvršavanje svih alata domena
# ---------------------------------------------------------------------------


def run_tools(config: DomainConfig, cinjenice: dict[str, Any]) -> Enrichment:
    """Redom izvršava sve alate definisane u domenu.

    Redosled je bitan: kasniji alat sme da koristi činjenicu koju je raniji
    proizveo. To je namerno i deo je specifikacije domena.

    Args:
        config: učitana domenska konfiguracija.
        cinjenice: polazne činjenice — izdvojena polja i kategorija.

    Returns:
        `Enrichment` sa prikupljenim činjenicama i zapisima svih poziva.
    """
    if config.base_dir is None:
        # Tiho vraćanje na tekući direktorijum bi čitalo pogrešne tabele ili
        # nijednu, a rezultat bi izgledao kao da alati prosto nisu našli ništa.
        raise ToolError(
            "Konfiguracija nema 'base_dir' — učitati je preko load_domain_config, "
            "koji ga postavlja prema lokaciji YAML fajla."
        )

    base_dir = config.base_dir
    prikupljeno: dict[str, Any] = {}
    pozivi: list[ToolCallRecord] = []

    for spec in config.tools:
        nove, zapis = run_tool(spec, {**cinjenice, **prikupljeno}, base_dir)
        prikupljeno.update(nove)
        pozivi.append(zapis)

    return Enrichment(data=prikupljeno, tool_calls=pozivi)
