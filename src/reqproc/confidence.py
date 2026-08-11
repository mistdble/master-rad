"""Kompozitni skor pouzdanosti i odluka o ljudskoj proveri.

Skor namerno **nije** verovatnoća koju prijavljuje jezički model. Takav broj se
ne može proveriti, a modeli su poznati po tome da ga precenjuju. Umesto toga se
računa iz nekoliko merljivih signala, svaki sa težinom deklarisanom u domenskoj
konfiguraciji, i uvek se prikazuje razložen na komponente.

Skor se ne uzima zdravo za gotovo ni u radu: u evaluaciji se proverava
risk–coverage krivom da li viši prag zaista podiže tačnost automatski obrađenih
zahteva. Ako ne podiže, skor nema vrednost i to se prijavljuje kao nalaz.
Vidi docs/01 sekcija 6 i docs/03 sekcija 6.
"""

from __future__ import annotations

from typing import Callable

from .config import DomainConfig
from .models import ConfidenceBreakdown, IssueCode, ProcessingResult
from .validation import je_obavezno

# ---------------------------------------------------------------------------
# Komponente skora
# ---------------------------------------------------------------------------


def _udeo_popunjenih_obaveznih(config: DomainConfig, result: ProcessingResult) -> float:
    """Koliko je obaveznih podataka zaista izdvojeno."""
    polja = result.extraction.fields
    obavezna = [
        s for s in config.fields if je_obavezno(s, result.classification.category, polja)
    ]
    if not obavezna:
        return 1.0
    popunjena = sum(1 for s in obavezna if s.name not in result.validation.missing_fields)
    return popunjena / len(obavezna)


def _poklapanje_sa_referencom(config: DomainConfig, result: ProcessingResult) -> float:
    """Koliko je dobro traženo prepoznato u referentnim podacima.

    Vrednost dolazi iz činjenice koju je alat deklarisao kao `score_fact`, pa
    komponenta ostaje domenski neutralna.
    """
    for alat in config.tools:
        if alat.score_fact:
            vrednost = result.enrichment.data.get(alat.score_fact)
            if isinstance(vrednost, (int, float)):
                return float(vrednost)
    return 0.0


def _bez_konflikta(config: DomainConfig, result: ProcessingResult) -> float:
    sukobi = result.priority.conflicting_rules + result.routing.conflicting_rules
    return 0.0 if sukobi else 1.0


def _samoprocena_modela(config: DomainConfig, result: ProcessingResult) -> float:
    """Prosek onoga što je model sam prijavio o svojoj sigurnosti.

    Najslabija komponenta i zato ima najmanju težinu. Kada model ništa ne
    prijavi, uzima se neutralnih 0.5 umesto da se pretpostavi sigurnost.
    """
    vrednosti = [v for v in result.extraction.self_confidence.values() if isinstance(v, (int, float))]
    if not vrednosti:
        return 0.5
    return max(0.0, min(1.0, sum(vrednosti) / len(vrednosti)))


KOMPONENTE: dict[str, Callable[[DomainConfig, ProcessingResult], float]] = {
    "required_fields_present": _udeo_popunjenih_obaveznih,
    "reference_match": _poklapanje_sa_referencom,
    "no_rule_conflict": _bez_konflikta,
    "llm_self_report": _samoprocena_modela,
}


def compute_confidence(
    config: DomainConfig,
    result: ProcessingResult,
    *,
    schema_first_try: bool = True,
    schema_failed: bool = False,
    unavailable: frozenset[str] = frozenset(),
) -> ConfidenceBreakdown:
    """Računa skor iz komponenti navedenih u konfiguraciji.

    Args:
        schema_first_try: da li je strukturirani izlaz prošao iz prvog pokušaja.
        schema_failed: da li je i posle svih pokušaja ostao neispravan.
        unavailable: komponente koje dati sistem po svojoj građi ne može da
            izračuna. Njihove težine se **preraspodeljuju** na ostale umesto da
            se računaju kao nula.

    Zašto preraspodela: sistem bez alata nema odakle da zna koliko se traženo
    poklopilo sa referentnim podacima. Upisati nulu značilo bi tvrditi da se
    ne poklapa, što nije isto što i „ne zna se". Skor bi tada merio arhitekturu
    sistema umesto njegove sigurnosti u sopstveni odgovor, a arhitektura se
    ionako meri tačnošću. Odluka je zabeležena u docs/03.
    """
    tezine = {k: v for k, v in config.confidence_weights.items() if k not in unavailable}
    zbir_tezina = sum(tezine.values())
    if zbir_tezina <= 0:
        return ConfidenceBreakdown(components={}, weights={}, score=0.0)
    tezine = {k: v / zbir_tezina for k, v in tezine.items()}

    vrednosti: dict[str, float] = {}
    for ime in tezine:
        if ime == "schema_valid_first_try":
            vrednosti[ime] = 0.0 if schema_failed else (1.0 if schema_first_try else 0.5)
        else:
            vrednosti[ime] = KOMPONENTE[ime](config, result)

    skor = sum(tezine[k] * v for k, v in vrednosti.items())
    return ConfidenceBreakdown(
        components={k: round(v, 4) for k, v in vrednosti.items()},
        weights={k: round(v, 4) for k, v in tezine.items()},
        score=round(max(0.0, min(1.0, skor)), 4),
    )


# ---------------------------------------------------------------------------
# Odluka o ljudskoj proveri
# ---------------------------------------------------------------------------


def _nedostaju_obavezna(result: ProcessingResult) -> bool:
    return bool(result.validation.missing_fields)


def _nepoznata_kategorija(result: ProcessingResult) -> bool:
    return IssueCode.UNKNOWN_CATEGORY in result.validation.codes()


def _konflikt_pravila(result: ProcessingResult) -> bool:
    return bool(result.priority.conflicting_rules or result.routing.conflicting_rules)


def _shema_neispravna(result: ProcessingResult) -> bool:
    return IssueCode.SCHEMA_INVALID in result.validation.codes()


def _sumnja_na_injekciju(result: ProcessingResult) -> bool:
    return IssueCode.INJECTION_SUSPECTED in result.validation.codes()


def _otkaz_alata(result: ProcessingResult) -> bool:
    return any(not p.ok for p in result.enrichment.tool_calls)


def _alat_bez_pogotka(result: ProcessingResult) -> bool:
    return any(p.ok and not p.skipped and not p.matched for p in result.enrichment.tool_calls)


def _bilo_koja_greska(result: ProcessingResult) -> bool:
    """Opšti okidač — bilo koji nalaz težine „error".

    Postoji zato što nabrajanje pojedinačnih slučajeva neizbežno ostane
    nepotpuno: predugačak ulaz je prvo nabrajanje propustilo.
    """
    return result.validation.has_errors


OKIDACI: dict[str, Callable[[ProcessingResult], bool]] = {
    "missing_required_fields": _nedostaju_obavezna,
    "unknown_category": _nepoznata_kategorija,
    "rule_conflict": _konflikt_pravila,
    "schema_invalid_after_retries": _shema_neispravna,
    "injection_suspected": _sumnja_na_injekciju,
    "tool_failure": _otkaz_alata,
    "tool_no_match": _alat_bez_pogotka,
    "validation_error": _bilo_koja_greska,
}


def decide_review(config: DomainConfig, result: ProcessingResult) -> tuple[bool, list[str]]:
    """Odlučuje da li zahtev ide čoveku i navodi sve razloge.

    Bezuslovni okidači imaju prednost nad skorom: nedostajući podatak ili
    konflikt pravila ne postaju prihvatljivi zato što je skor visok.
    """
    razlozi: list[str] = []

    for ime in config.review_policy.always_review_when:
        if OKIDACI[ime](result):
            razlozi.append(ime)

    prag = config.review_policy.confidence_threshold
    if result.confidence.score < prag:
        razlozi.append(f"confidence_below_threshold ({result.confidence.score:.2f} < {prag:.2f})")

    return bool(razlozi), razlozi
