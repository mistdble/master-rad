"""Pydantic modeli jezgra sistema.

Svi modeli ovde su **domenski nezavisni**. Nijedan ne sme sadržati polje ili
vrednost specifičnu za konkretnu vrstu zahteva — takve stvari dolaze iz
domenske konfiguracije (`config/domains/*.yaml`) i završavaju u rečnicima
kao što je `Extraction.fields`.

Centralni tip je `ProcessingResult`. Sva tri sistema (rule-based, direct LLM,
agentic) vraćaju upravo njega. Bez tog zajedničkog izlaznog ugovora poređenje
sistema u eksperimentu ne bi bilo validno.

Vidi docs/02-arhitektura.md, sekcija 6.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

# Imena tri sistema koja se porede u eksperimentu.
SystemName = Literal["rule_based", "direct_llm", "agentic"]

# Odakle je odluka došla. Ključno za objašnjivost: za svaku odluku mora se
# znati da li ju je doneo model, deterministicko pravilo ili podrazumevana vrednost.
DecisionSource = Literal["llm", "rule", "default", "fallback"]

Severity = Literal["info", "warning", "error"]


class IssueCode(str, Enum):
    """Kodirani nalazi validacije.

    Kod je stabilan identifikator koji se koristi u pravilima i u evaluaciji;
    poruka uz njega je slobodan tekst namenjen čoveku.
    """

    # --- kompletnost i struktura ulaza ---
    MISSING_FIELD = "MISSING_FIELD"
    INVALID_ENUM_VALUE = "INVALID_ENUM_VALUE"
    OUT_OF_RANGE = "OUT_OF_RANGE"
    WRONG_TYPE = "WRONG_TYPE"
    INPUT_TOO_LONG = "INPUT_TOO_LONG"

    # --- klasifikacija i pravila ---
    UNKNOWN_CATEGORY = "UNKNOWN_CATEGORY"
    RULE_CONFLICT = "RULE_CONFLICT"
    NO_RULE_MATCHED = "NO_RULE_MATCHED"

    # --- LLM i alati ---
    SCHEMA_INVALID = "SCHEMA_INVALID"
    EVIDENCE_NOT_FOUND = "EVIDENCE_NOT_FOUND"
    TOOL_FAILURE = "TOOL_FAILURE"
    TOOL_NO_MATCH = "TOOL_NO_MATCH"
    API_FAILURE = "API_FAILURE"

    # --- bezbednost ---
    INJECTION_SUSPECTED = "INJECTION_SUSPECTED"


# ---------------------------------------------------------------------------
# Ulaz
# ---------------------------------------------------------------------------


class RequestInput(BaseModel):
    """Jedan tekstualni zahtev na ulazu u sistem."""

    model_config = ConfigDict(extra="forbid")

    request_id: str
    text: str = Field(min_length=1)
    language: str | None = None
    received_at: datetime = Field(default_factory=datetime.now)
    source: Literal["manual", "dataset", "ui"] = "manual"
    metadata: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Međurezultati obrade
# ---------------------------------------------------------------------------


class Extraction(BaseModel):
    """Podaci izdvojeni iz slobodnog teksta.

    `fields` je rečnik jer imena polja dolaze iz domenske konfiguracije.
    Fiksna polja bi vezala jezgro za jedan domen.

    `evidence` čuva doslovan citat iz ulaznog teksta za svako polje. Služi kao
    provera protiv halucinacija: ako citat ne postoji u ulazu, vrednost je
    sumnjiva i confidence se snižava.
    """

    fields: dict[str, Any] = Field(default_factory=dict)
    evidence: dict[str, str] = Field(default_factory=dict)
    self_confidence: dict[str, float] = Field(default_factory=dict)


class ToolCallRecord(BaseModel):
    """Zapis jednog poziva alata. Ulazi u trag izvršenja.

    Tri ishoda se razlikuju jer nose različito značenje:

    * ``skipped=True`` — alat nije ni pokrenut jer nedostaje ulazni podatak.
      To je normalno (npr. podatak koji se traži samo za neke kategorije)
      i nije greška.
    * ``matched=False`` — alat je pokrenut ali ništa nije pronađeno.
      Signal da traženo ne postoji u referentnim podacima.
    * ``ok=False`` — tehnički otkaz (nedostupan izvor, neispravan format).
    """

    tool: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    result: Any = None
    ok: bool = True
    skipped: bool = False
    matched: bool = False
    error: str | None = None
    duration_ms: float = 0.0


class Enrichment(BaseModel):
    """Činjenice dobijene iz referentnih podataka pozivom alata.

    `data` su ravni ključevi (bez ugnežđavanja) da bi mehanizam pravila
    mogao da ostane jednostavan.
    """

    data: dict[str, Any] = Field(default_factory=dict)
    tool_calls: list[ToolCallRecord] = Field(default_factory=list)


class Classification(BaseModel):
    """Svrstavanje zahteva u jednu od kategorija definisanih konfiguracijom."""

    category: str | None = None
    source: DecisionSource = "llm"
    rationale: str | None = None


class Decision(BaseModel):
    """Ishod primene skupa pravila. Koristi se i za prioritet i za rutiranje.

    Razlikuju se dve vrste dodatnih poklapanja:

    * ``also_matched`` — sva pravila koja su se poklopila posle pobednika.
      Kod uređene liste je normalno da ih ima; služi samo kao dijagnostika.
    * ``conflicting_rules`` — podskup onih koja daju drugačiji ishod, a čiji
      se uslovi sa pobednikom **ukrštaju**: nijedan nije specifičniji od drugog.
      Tada redosled u listi arbitrarno presuđuje, što je stvarna dvosmislenost
      politike i razlog da slučaj vidi čovek.
    """

    value: str | None = None
    source: DecisionSource = "default"
    matched_rule_id: str | None = None
    also_matched: list[str] = Field(default_factory=list)
    conflicting_rules: list[str] = Field(default_factory=list)
    rationale: str | None = None


class ValidationIssue(BaseModel):
    """Jedan nalaz validacije."""

    code: IssueCode
    severity: Severity = "error"
    field: str | None = None
    message: str = ""


class ValidationResult(BaseModel):
    """Zbirni rezultat provere kompletnosti i ispravnosti."""

    is_complete: bool = True
    missing_fields: list[str] = Field(default_factory=list)
    issues: list[ValidationIssue] = Field(default_factory=list)

    @property
    def has_errors(self) -> bool:
        return any(i.severity == "error" for i in self.issues)

    def codes(self) -> set[IssueCode]:
        """Skup kodova prisutnih nalaza — pogodno za proveru u politikama."""
        return {i.code for i in self.issues}


class ConfidenceBreakdown(BaseModel):
    """Kompozitni skor pouzdanosti sa razloženim komponentama.

    Skor se nikada ne prikazuje sam — uvek uz komponente i težine, da bi se
    moglo objasniti zašto je ispao takav kakav jeste.
    """

    components: dict[str, float] = Field(default_factory=dict)
    weights: dict[str, float] = Field(default_factory=dict)
    score: float = Field(default=0.0, ge=0.0, le=1.0)


class RunTrace(BaseModel):
    """Trag izvršenja jednog zahteva — osnova za evaluaciju i debugging.

    Ne sme sadržati API ključeve niti bilo koje tajne.
    """

    provider: str = ""
    model: str = ""
    prompt_versions: dict[str, str] = Field(default_factory=dict)
    domain_version: str = ""
    step_timings_ms: dict[str, float] = Field(default_factory=dict)
    total_ms: float = 0.0
    llm_calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    # Ulazni tokeni procitani iz kesa provajdera; naplacuju se jeftinije.
    tokens_cached: int = 0
    estimated_cost_usd: float = 0.0
    retries: int = 0
    errors: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Izlaz
# ---------------------------------------------------------------------------


class ProcessingResult(BaseModel):
    """Rezultat obrade jednog zahteva.

    Zajednički izlazni ugovor za sva tri sistema u eksperimentu.
    """

    request_id: str
    system: SystemName
    domain: str

    extraction: Extraction = Field(default_factory=Extraction)
    enrichment: Enrichment = Field(default_factory=Enrichment)
    classification: Classification = Field(default_factory=Classification)
    priority: Decision = Field(default_factory=Decision)
    routing: Decision = Field(default_factory=Decision)
    validation: ValidationResult = Field(default_factory=ValidationResult)

    next_action: str = ""
    clarification_request: str | None = None

    confidence: ConfidenceBreakdown = Field(default_factory=ConfidenceBreakdown)
    requires_human_review: bool = False
    review_reasons: list[str] = Field(default_factory=list)

    trace: RunTrace = Field(default_factory=RunTrace)


# ---------------------------------------------------------------------------
# Dataset i ground truth
# ---------------------------------------------------------------------------


class GenerationMeta(BaseModel):
    """Kako je primer nastao. Neophodno za reproduktivnost dataseta."""

    spec_id: str
    seed: int
    style: str = ""
    length: str = ""
    noise: list[str] = Field(default_factory=list)
    generator_model: str = ""
    verified_by_human: bool = False
    notes: str | None = None


class GroundTruth(BaseModel):
    """Tačan odgovor za jedan primer.

    Oznake nastaju **pre** teksta: prvo se izvuku činjenice, pa se pravilima
    izračunaju prioritet i odredište, i tek onda se generiše tekst. Zato su
    tačne po konstrukciji. Vidi docs/03, sekcija 2.
    """

    category: str
    priority: str
    department: str
    fields: dict[str, Any] = Field(default_factory=dict)
    is_complete: bool = True
    missing_fields: list[str] = Field(default_factory=list)
    should_require_review: bool = False


class DatasetExample(BaseModel):
    """Jedan red u fajlu dataseta (JSONL)."""

    request_id: str
    text: str
    domain: str
    ground_truth: GroundTruth
    generation: GenerationMeta
    split: Literal["dev", "test"] = "test"
    subset: Literal["synthetic", "handwritten", "adversarial"] = "synthetic"

    def to_request(self) -> RequestInput:
        """Pretvara primer iz dataseta u ulaz za obradu."""
        return RequestInput(
            request_id=self.request_id,
            text=self.text,
            source="dataset",
        )
