"""Čvorovi agentskog workflow-a (Sistem C).

Svaki čvor je funkcija oblika `(stanje) -> izmene stanja`. **Nijedan ne uvozi
LangGraph.** To je namerno: čvorovi se testiraju pojedinačno i mogu se izvršiti
običnim sekvencijalnim pokretačem, pa biblioteka za orkestraciju ostaje zamenljiva
jednim fajlom. Obrazloženje te odluke je u docs/02, sekcija 4.

Podela odgovornosti unutar workflow-a:

* jezički model — razumevanje slobodnog teksta i predlog kategorije,
* alati — činjenice iz referentnih podataka,
* pravila i validacija — sve poslovne odluke.

Nijedan čvor ne podiže izuzetak. Svaki problem se pretvara u nalaz koji na
kraju vodi u ljudsku proveru; jedan loš zahtev ne sme da obori ceo prolaz.
"""

from __future__ import annotations

import time
from typing import Any, TypedDict

from ..config import DomainConfig
from ..llm.base import LLMProvider
from ..llm.schema import (
    build_classification_model,
    build_policy_model,
    build_decision_model,
    build_extraction_model,
    category_of,
    to_extraction,
)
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
from ..rules import evaluate
from ..security import sanitize
from ..tools.reference_data import run_tools
from ..validation import validate
from .base import finalize


class GraphState(TypedDict, total=False):
    """Stanje koje putuje kroz workflow."""

    request: RequestInput
    text: str
    result: ProcessingResult
    schema_first_try: bool
    schema_failed: bool
    started_at: float


class Nodes:
    """Skup čvorova vezanih za jednu konfiguraciju i jednog provajdera."""

    # Delovi determinističkog sloja koji se mogu isključiti radi ablacije.
    ABLACIJE = frozenset(
        {"no_tools", "no_rules", "no_rules_with_facts", "no_reference_category"}
    )

    def __init__(
        self, config: DomainConfig, provider: LLMProvider, *, ablation: str | None = None
    ) -> None:
        if ablation is not None and ablation not in self.ABLACIJE:
            raise ValueError(
                f"Nepoznata ablacija '{ablation}'. Dostupne: {sorted(self.ABLACIJE)}"
            )
        self.config = config
        self.provider = provider
        self.ablation = ablation

        # Kada su pravila isključena, model mora sam da donese odluke, pa
        # dobija istu šemu i isti dodatni blok uputstva kao Sistem B. Deo o
        # izdvajanju ostaje doslovno isti, pa razlika i dalje nije u promptu.
        self._bez_pravila = ablation == "no_rules"
        if self._bez_pravila:
            self.extraction_schema = build_decision_model(config)
            self.extraction_instructions, self.extraction_version = render_system_prompt(
                config, "extraction", "decision"
            )
        else:
            self.extraction_schema = build_extraction_model(config)
            self.extraction_instructions, self.extraction_version = render_system_prompt(
                config, "extraction"
            )

        self.classification_schema = build_classification_model(config)

        # Ablacija u kojoj model odlucuje POSTO je dobio cinjenice iz sistema.
        self._model_odlucuje_sa_cinjenicama = ablation == "no_rules_with_facts"
        if self._model_odlucuje_sa_cinjenicama:
            self.policy_schema = build_policy_model(config)
            self.policy_instructions, self.policy_version = render_system_prompt(config, "policy")

        self.reclassify_instructions, self.reclassify_version = render_system_prompt(
            config, "reclassify"
        )

    # -- pomoćno ------------------------------------------------------------

    @staticmethod
    def _merenje(rezultat: ProcessingResult, ime: str, pocetak: float) -> None:
        rezultat.trace.step_timings_ms[ime] = (time.perf_counter() - pocetak) * 1000

    def _cinjenice(self, result: ProcessingResult) -> dict[str, Any]:
        """Sve što pravila smeju da vide: izdvojena polja, kategorija, alati."""
        return {
            **result.extraction.fields,
            "category": result.classification.category,
            **result.enrichment.data,
        }

    # -- čvorovi ------------------------------------------------------------

    def intake(self, state: GraphState) -> dict:
        """Priprema ulaza: čišćenje, granica dužine, sumnja na ubačena uputstva."""
        pocetak = time.perf_counter()
        request = state["request"]

        tekst, nalazi = sanitize(request.text, self.config.max_input_chars)

        rezultat = ProcessingResult(
            request_id=request.request_id,
            system="agentic",
            domain=self.config.domain,
            trace=RunTrace(
                provider=self.provider.name,
                model=self.provider.model,
                prompt_versions={
                    "extraction": self.extraction_version,
                    "reclassify": self.reclassify_version,
                },
                domain_version=self.config.version,
            ),
        )
        rezultat.validation.issues.extend(nalazi)

        self._merenje(rezultat, "intake", pocetak)
        return {
            "result": rezultat,
            "text": tekst,
            "schema_first_try": True,
            "schema_failed": False,
            "started_at": pocetak,
        }

    def extract(self, state: GraphState) -> dict:
        """Jedan strukturiran poziv: polja, kategorija i dokazi odjednom.

        Izdvajanje i klasifikacija su logički dva koraka i tako se i prikazuju
        u dijagramu toka, ali se izvršavaju jednim pozivom — kategorija se
        određuje iz istog konteksta, pa bi drugi poziv duplo koštao bez koristi.
        """
        pocetak = time.perf_counter()
        rezultat = state["result"]

        odgovor = self.provider.complete_structured(
            instructions=self.extraction_instructions,
            user=wrap_request(state["text"]),
            schema=self.extraction_schema,
            cache_key=f"{self.config.domain}:{self.extraction_version}",
        )

        trag = rezultat.trace
        trag.llm_calls += 1
        trag.tokens_in += odgovor.tokens_in
        trag.tokens_out += odgovor.tokens_out
        trag.tokens_cached += odgovor.tokens_cached
        trag.retries += max(0, odgovor.attempts - 1)
        if odgovor.error:
            trag.errors.append(odgovor.error)

        if not odgovor.ok or odgovor.parsed is None:
            rezultat.validation.issues.append(
                ValidationIssue(
                    code=IssueCode.SCHEMA_INVALID,
                    severity="error",
                    message=odgovor.error or "Model nije vratio upotrebljiv odgovor.",
                )
            )
            self._merenje(rezultat, "extract", pocetak)
            return {"schema_failed": True, "schema_first_try": False}

        rezultat.extraction = to_extraction(self.config, odgovor.parsed)
        rezultat.classification = Classification(
            category=category_of(odgovor.parsed),
            source="llm",
            rationale="Kategoriju je predložio jezički model uz izdvajanje podataka.",
        )

        if self._bez_pravila:
            # Ablacija: odluke dolaze od modela i tako se i beleže, da izvor
            # ostane vidljiv u rezultatu.
            rezultat.priority = Decision(
                value=getattr(odgovor.parsed, "priority", None),
                source="llm",
                rationale="Ablacija bez pravila — prioritet je procenio model.",
            )
            rezultat.routing = Decision(
                value=getattr(odgovor.parsed, "department", None),
                source="llm",
                rationale="Ablacija bez pravila — službu je odredio model.",
            )
            rezultat.next_action = getattr(odgovor.parsed, "next_action", "") or ""

        self._merenje(rezultat, "extract", pocetak)
        return {"schema_first_try": odgovor.first_try_valid}

    def reclassify(self, state: GraphState) -> dict:
        """Fokusiran drugi poziv kada kategorija nije iz dozvoljenog skupa."""
        pocetak = time.perf_counter()
        rezultat = state["result"]

        odgovor = self.provider.complete_structured(
            instructions=self.reclassify_instructions,
            user=wrap_request(state["text"]),
            schema=self.classification_schema,
            cache_key=f"{self.config.domain}:{self.reclassify_version}",
        )

        trag = rezultat.trace
        trag.llm_calls += 1
        trag.tokens_in += odgovor.tokens_in
        trag.tokens_out += odgovor.tokens_out
        trag.tokens_cached += odgovor.tokens_cached
        if odgovor.error:
            trag.errors.append(odgovor.error)

        if odgovor.ok and odgovor.parsed is not None:
            kategorija = category_of(odgovor.parsed)
            if kategorija in self.config.enums.categories:
                rezultat.classification = Classification(
                    category=kategorija,
                    source="llm",
                    rationale=getattr(odgovor.parsed, "rationale", None),
                )

        self._merenje(rezultat, "reclassify", pocetak)
        return {}

    def enrich(self, state: GraphState) -> dict:
        """Poziva alate nad referentnim podacima i, po potrebi, ispravlja vrstu.

        Ako je traženo pouzdano prepoznato u sistemu evidencije, njegova vrsta
        je tamo zapisana i uzima se odatle. Nagađanje modela se koristi samo
        kada prepoznavanje ne uspe.

        Posle ispravke se alati pokreću ponovo, jer neki od njih zavise od
        kategorije (uslov primenljivosti). Tabele su keširane, pa je to jeftino.
        """
        pocetak = time.perf_counter()
        rezultat = state["result"]

        if self.ablation == "no_tools":
            # Ablacija: pravila rade samo nad onim sto je model izdvojio.
            self._merenje(rezultat, "enrich", pocetak)
            return {}

        rezultat.enrichment = run_tools(self.config, self._cinjenice(rezultat))

        if self._ispravi_kategoriju(rezultat):
            rezultat.enrichment = run_tools(self.config, self._cinjenice(rezultat))

        self._merenje(rezultat, "enrich", pocetak)
        return {}

    def _ispravi_kategoriju(self, rezultat: ProcessingResult) -> bool:
        """Vraća True ako je kategorija zamenjena onom iz referentnih podataka."""
        politika = self.config.classification_policy
        if politika is None or self.ablation == "no_reference_category":
            return False

        iz_reference = rezultat.enrichment.data.get(politika.category_fact)
        skor = rezultat.enrichment.data.get(politika.score_fact)

        if (
            iz_reference not in self.config.enums.categories
            or not isinstance(skor, (int, float))
            or skor < politika.min_score
            or iz_reference == rezultat.classification.category
        ):
            return False

        rezultat.classification = Classification(
            category=iz_reference,
            source="rule",
            rationale=(
                f"Vrsta preuzeta iz referentnih podataka (poklapanje {skor:.2f}); "
                f"model je predložio '{rezultat.classification.category}'."
            ),
        )
        return True

    def check(self, state: GraphState) -> dict:
        """Provera kompletnosti i ispravnosti izdvojenih podataka.

        Nalazi iz ranijih koraka (npr. sumnja na ubačena uputstva) se čuvaju —
        validacija ih dopunjuje, ne briše.
        """
        pocetak = time.perf_counter()
        rezultat = state["result"]

        raniji = list(rezultat.validation.issues)
        rezultat.validation = validate(
            self.config, rezultat.classification.category, rezultat.extraction.fields
        )
        rezultat.validation.issues = raniji + rezultat.validation.issues

        for poziv in rezultat.enrichment.tool_calls:
            if not poziv.ok:
                rezultat.validation.issues.append(
                    ValidationIssue(
                        code=IssueCode.TOOL_FAILURE,
                        severity="error",
                        message=f"Alat '{poziv.tool}' nije uspeo: {poziv.error}",
                    )
                )
            elif not poziv.skipped and not poziv.matched:
                rezultat.validation.issues.append(
                    ValidationIssue(
                        code=IssueCode.TOOL_NO_MATCH,
                        severity="warning",
                        message=f"Alat '{poziv.tool}' nije pronašao odgovarajući zapis.",
                    )
                )

        self._merenje(rezultat, "check", pocetak)
        return {}

    def _odluka_modela_sa_cinjenicama(self, rezultat: ProcessingResult) -> None:
        """Ablacija: model odlučuje, ali tek pošto je dobio činjenice iz sistema.

        Postoji da bi se razdvojilo „modelu nedostaju pravila" od „modelu
        nedostaju podaci". Bez ove varijante ostaje otvoreno pitanje da li bi
        model doneo ispravnu odluku da je uopšte video stanje zaliha.
        """
        cinjenice = self._cinjenice(rezultat)
        vidljive = "\n".join(f"- {k}: {v}" for k, v in sorted(cinjenice.items()) if v is not None)

        odgovor = self.provider.complete_structured(
            instructions=self.policy_instructions,
            user=f"CINJENICE O ZAHTEVU:\n{vidljive}",
            schema=self.policy_schema,
            cache_key=f"{self.config.domain}:{self.policy_version}",
        )

        trag = rezultat.trace
        trag.llm_calls += 1
        trag.tokens_in += odgovor.tokens_in
        trag.tokens_out += odgovor.tokens_out
        trag.tokens_cached += odgovor.tokens_cached
        if odgovor.error:
            trag.errors.append(odgovor.error)
            return

        obrazlozenje = getattr(odgovor.parsed, "rationale", None)
        rezultat.priority = Decision(
            value=getattr(odgovor.parsed, "priority", None), source="llm", rationale=obrazlozenje
        )
        rezultat.routing = Decision(
            value=getattr(odgovor.parsed, "department", None), source="llm", rationale=obrazlozenje
        )
        rezultat.next_action = getattr(odgovor.parsed, "next_action", "") or ""

    def decide_priority(self, state: GraphState) -> dict:
        pocetak = time.perf_counter()
        rezultat = state["result"]

        if self._model_odlucuje_sa_cinjenicama:
            self._odluka_modela_sa_cinjenicama(rezultat)
            self._merenje(rezultat, "decide_priority", pocetak)
            return {}

        if self._bez_pravila:
            self._merenje(rezultat, "decide_priority", pocetak)
            return {}
        rezultat.priority = evaluate(self.config.priority_rules, self._cinjenice(rezultat))
        self._merenje(rezultat, "decide_priority", pocetak)
        return {}

    def route(self, state: GraphState) -> dict:
        pocetak = time.perf_counter()
        rezultat = state["result"]
        if self._bez_pravila or self._model_odlucuje_sa_cinjenicama:
            self._merenje(rezultat, "route", pocetak)
            return {}
        rezultat.routing = evaluate(self.config.routing_rules, self._cinjenice(rezultat))
        self._merenje(rezultat, "route", pocetak)
        return {}

    def gate(self, state: GraphState) -> dict:
        """Sledeća akcija, skor pouzdanosti i odluka o ljudskoj proveri."""
        pocetak = time.perf_counter()
        rezultat = state["result"]

        finalize(
            self.config,
            rezultat,
            schema_first_try=state.get("schema_first_try", True),
            schema_failed=state.get("schema_failed", False),
        )

        self._merenje(rezultat, "gate", pocetak)
        rezultat.trace.total_ms = (time.perf_counter() - state["started_at"]) * 1000
        return {}

    # -- uslovi grananja ----------------------------------------------------

    def after_extract(self, state: GraphState) -> str:
        """Ako model nije vratio upotrebljiv odgovor, preskaču se ostali koraci."""
        return "failed" if state.get("schema_failed") else "ok"

    def after_classification(self, state: GraphState) -> str:
        """Nepoznata kategorija vodi u jedan fokusiran pokušaj ispravke."""
        kategorija = state["result"].classification.category
        return "ok" if kategorija in self.config.enums.categories else "unknown"

    def branch_after_extract(self, state: GraphState) -> str:
        """Objedinjena odluka posle izdvajanja — tri moguća nastavka.

        Ponovni pokušaj kod neispravnog strukturiranog izlaza ne postoji kao
        petlja u grafu: obavlja ga sloj provajdera, jer je to njegova
        odgovornost i jer petlja u grafu ne bi donela ništa osim složenosti.
        """
        if state.get("schema_failed"):
            return "failed"
        return "ok" if self.after_classification(state) == "ok" else "unknown_category"
