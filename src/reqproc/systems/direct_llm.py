"""Sistem B — jedan strukturiran poziv jezičkog modela.

Model radi sve: čita zahtev, izdvaja podatke, klasifikuje, određuje prioritet,
bira službu i predlaže akciju. Nema alata, nema poslovnih pravila, nema
ponovnog pokušaja, nema pristupa šifarniku ni zalihama.

Ovo je pristup koji se u praksi prvo pomisli i zato je važno da bude u
poređenju. Uputstvo za izdvajanje podataka je **doslovno isto** kao u
agentskom sistemu; razlikuje se samo dodatni blok kojim se od modela traže i
poslovne odluke. Time razlika B prema C ostaje pripisiva agentskom sloju.

Izlaz modela se i ovde validira. To nije deo agentskog sloja nego osnovno
pravilo: strukturirani izlaz se nikada ne prihvata bez provere prema domenskoj
konfiguraciji.
"""

from __future__ import annotations

import time

from ..config import DomainConfig
from ..llm.base import LLMProvider
from ..llm.schema import build_decision_model, category_of, to_extraction
from ..models import (
    Classification,
    Decision,
    IssueCode,
    ProcessingResult,
    RequestInput,
    RunTrace,
    ValidationIssue,
)
from ..prompts import render_system_prompt, wrap_request
from ..validation import validate
from .base import finalize

# Sistem bez alata nema odakle da zna koliko se traženo poklapa sa referentnim
# podacima, pa se ta komponenta skora ne računa nego joj se težina
# preraspodeljuje (obrazloženje u confidence.compute_confidence).
NEDOSTUPNE_KOMPONENTE = frozenset({"reference_match"})


class DirectLLMProcessor:
    """Obrada jednim pozivom modela, bez determinističkog sloja."""

    name = "direct_llm"

    def __init__(self, config: DomainConfig, provider: LLMProvider) -> None:
        self.config = config
        self.provider = provider
        self.schema = build_decision_model(config)
        self.instructions, self.prompt_version = render_system_prompt(
            config, "extraction", "decision"
        )

    def process(self, request: RequestInput) -> ProcessingResult:
        pocetak = time.perf_counter()

        odgovor = self.provider.complete_structured(
            instructions=self.instructions,
            user=wrap_request(request.text),
            schema=self.schema,
            cache_key=f"{self.config.domain}:{self.prompt_version}",
        )

        trag = RunTrace(
            provider=self.provider.name,
            model=self.provider.model,
            prompt_versions={"decision": self.prompt_version},
            domain_version=self.config.version,
            llm_calls=1,
            tokens_in=odgovor.tokens_in,
            tokens_out=odgovor.tokens_out,
            tokens_cached=odgovor.tokens_cached,
            retries=max(0, odgovor.attempts - 1),
            errors=[odgovor.error] if odgovor.error else [],
        )

        if not odgovor.ok or odgovor.parsed is None:
            return self._neuspeh(request, trag, odgovor.error, pocetak)

        parsed = odgovor.parsed
        izdvojeno = to_extraction(self.config, parsed)
        kategorija = category_of(parsed)

        rezultat = ProcessingResult(
            request_id=request.request_id,
            system=self.name,
            domain=self.config.domain,
            extraction=izdvojeno,
            classification=Classification(
                category=kategorija,
                source="llm",
                rationale="Kategoriju je odredio jezički model.",
            ),
            priority=Decision(
                value=getattr(parsed, "priority", None),
                source="llm",
                rationale="Prioritet je procenio jezički model, bez poslovnih pravila.",
            ),
            routing=Decision(
                value=getattr(parsed, "department", None),
                source="llm",
                rationale="Službu je odredio jezički model, bez pravila rutiranja.",
            ),
            next_action=getattr(parsed, "next_action", "") or "",
            validation=validate(self.config, kategorija, izdvojeno.fields),
            trace=trag,
        )

        finalize(
            self.config,
            rezultat,
            schema_first_try=odgovor.first_try_valid,
            unavailable_confidence=NEDOSTUPNE_KOMPONENTE,
        )
        rezultat.trace.total_ms = (time.perf_counter() - pocetak) * 1000
        return rezultat

    def _neuspeh(
        self, request: RequestInput, trag: RunTrace, greska: str | None, pocetak: float
    ) -> ProcessingResult:
        """Model nije vratio upotrebljiv odgovor — slučaj ide čoveku.

        Obrada se ne prekida izuzetkom: jedan neuspeo zahtev ne sme da obori
        prolaz kroz ceo dataset, a evaluacija mora da vidi i ovakve ishode.
        """
        rezultat = ProcessingResult(
            request_id=request.request_id,
            system=self.name,
            domain=self.config.domain,
            classification=Classification(category=None, source="fallback"),
            validation=validate(self.config, None, {}),
            trace=trag,
        )
        rezultat.validation.issues.append(
            ValidationIssue(
                code=IssueCode.SCHEMA_INVALID,
                severity="error",
                message=greska or "Model nije vratio upotrebljiv odgovor.",
            )
        )
        finalize(
            self.config,
            rezultat,
            schema_failed=True,
            unavailable_confidence=NEDOSTUPNE_KOMPONENTE,
        )
        rezultat.trace.total_ms = (time.perf_counter() - pocetak) * 1000
        return rezultat
