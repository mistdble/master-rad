"""Zajednički ugovor i zajednički završni koraci za sva tri sistema.

Tri sistema koja se porede u radu razlikuju se po tome kako dolaze do
izdvojenih podataka i odluka, ali **moraju vratiti isti tip rezultata**. Bez tog
zajedničkog ugovora poređenje ne bi bilo validno, jer bi se merile različite
stvari. Zato je `RequestProcessor` jedini interfejs koji evaluacija poznaje.

Ono što je kod sva tri isto — formulisanje sledeće akcije, sastavljanje pitanja
za dopunu, skor pouzdanosti i odluka o ljudskoj proveri — nalazi se ovde, da se
ne bi triput pisalo i triput razlikovalo.
"""

from __future__ import annotations

import string
from typing import Any, Protocol, runtime_checkable

from ..config import DomainConfig
from ..confidence import compute_confidence, decide_review
from ..models import ProcessingResult, RequestInput, SystemName


@runtime_checkable
class RequestProcessor(Protocol):
    """Jedini interfejs koji evaluacija poznaje."""

    name: SystemName

    def process(self, request: RequestInput) -> ProcessingResult:
        """Obrađuje jedan zahtev i vraća potpun rezultat."""
        ...


# ---------------------------------------------------------------------------
# Sledeća akcija
# ---------------------------------------------------------------------------


class _BlagiRecnik(dict):
    """Rečnik koji za nepoznat ključ vraća oznaku umesto da podigne izuzetak.

    Šablon akcije sme da pomene podatak koji u konkretnom zahtevu nedostaje.
    Pad obrade zbog toga bio bi nesrazmeran — bolje je da tekst prizna prazninu.
    """

    def __missing__(self, kljuc: str) -> str:
        return "?"


def render_next_action(config: DomainConfig, result: ProcessingResult) -> str:
    """Sastavlja predlog sledeće akcije iz šablona u konfiguraciji.

    Šablon se bira po identifikatoru pravila rutiranja koje je pobedilo. Time
    jezgro nema pojma o kakvom je domenu reč — samo potraži ključ.
    """
    kljuc = result.routing.matched_rule_id or "default"
    sablon = config.next_action_templates.get(kljuc, config.next_action_templates["default"])

    podaci: dict[str, Any] = {
        **result.extraction.fields,
        **result.enrichment.data,
        "category": result.classification.category,
        "priority": result.priority.value,
        "department": result.routing.value,
    }
    return string.Formatter().vformat(sablon, (), _BlagiRecnik(podaci))


def render_clarification(config: DomainConfig, result: ProcessingResult) -> str | None:
    """Sastavlja zahtev za dopunu kada nedostaju obavezni podaci.

    Deterministički oblik. Sistemi koji imaju jezički model mogu ovaj tekst
    kasnije preformulisati, ali ovaj uvek postoji kao osnova.
    """
    if not result.validation.missing_fields:
        return None

    opisi = []
    for ime in result.validation.missing_fields:
        spec = config.field(ime)
        opis = (spec.description.strip() if spec and spec.description else "") or ime
        opisi.append(f"- {ime}: {opis}")

    return "Za dalju obradu nedostaju sledeći podaci:\n" + "\n".join(opisi)


# ---------------------------------------------------------------------------
# Završni koraci, isti za sva tri sistema
# ---------------------------------------------------------------------------


def finalize(
    config: DomainConfig,
    result: ProcessingResult,
    *,
    schema_first_try: bool = True,
    schema_failed: bool = False,
    unavailable_confidence: frozenset[str] = frozenset(),
) -> ProcessingResult:
    """Dopunjava rezultat akcijom, skorom i odlukom o ljudskoj proveri.

    Poziva se kao poslednji korak u svakom sistemu, da bi ta tri elementa bila
    izračunata na identičan način bez obzira na to kako se do rezultata došlo.
    """
    if not result.next_action:
        result.next_action = render_next_action(config, result)

    if result.clarification_request is None:
        result.clarification_request = render_clarification(config, result)

    result.confidence = compute_confidence(
        config,
        result,
        schema_first_try=schema_first_try,
        schema_failed=schema_failed,
        unavailable=unavailable_confidence,
    )
    result.requires_human_review, result.review_reasons = decide_review(config, result)
    return result
