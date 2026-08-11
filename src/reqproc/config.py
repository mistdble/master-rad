"""Domenska konfiguracija: model, učitavanje i validacija.

Ovo je mehanizam koji čita domenski *sadržaj* iz YAML-a. Sam sadržaj (kategorije,
polja, pravila) nije ovde — nalazi se u `config/domains/*.yaml`. Zahvaljujući tome
isti programski kod radi za različite vrste zahteva.

Validacija konfiguracije je namerno stroga i izvršava se pri učitavanju. Loša
konfiguracija mora pasti odmah i sa jasnom porukom, a ne da se ispolji kao čudno
ponašanje sistema tokom obrade (vidi docs/01, nefunkcionalni zahtev N5 i
docs/02, sekcija 9).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

# Operatori mini-jezika za pravila. Skup je namerno mali — vidi docs/02, sekcija 7.1.
ALLOWED_OPERATORS: frozenset[str] = frozenset({"gte", "lte", "gt", "lt", "ne"})

# Dozvoljene komponente kompozitnog skora pouzdanosti.
# Svaka od njih ima definisan način izračunavanja u `confidence.py`.
CONFIDENCE_COMPONENTS: frozenset[str] = frozenset(
    {
        "required_fields_present",
        "reference_match",
        "schema_valid_first_try",
        "no_rule_conflict",
        "llm_self_report",
    }
)

# Uslovi koji bezuslovno šalju zahtev čoveku, nezavisno od skora.
REVIEW_TRIGGERS: frozenset[str] = frozenset(
    {
        "missing_required_fields",
        "unknown_category",
        "rule_conflict",
        "schema_invalid_after_retries",
        "injection_suspected",
        "tool_failure",
        "tool_no_match",
        # Opšti okidač: bilo koji nalaz težine „error". Postoji da nabrajanje
        # pojedinačnih slučajeva ne bi moralo da bude potpuno — prvo nabrajanje
        # je propustilo predugačak ulaz, koji je time prolazio bez provere.
        "validation_error",
    }
)

FieldType = Literal["string", "number", "integer", "date", "enum", "boolean"]


class ConfigError(Exception):
    """Konfiguracija je neispravna ili se ne može učitati."""


# ---------------------------------------------------------------------------
# Delovi konfiguracije
# ---------------------------------------------------------------------------


class Enums(BaseModel):
    """Zatvoreni skupovi vrednosti koje domen dozvoljava.

    `priorities` je **uređena** lista — redosled nosi značenje težine, od
    najblažeg ka najtežem. Na tome se zasniva ordinalna metrika u evaluaciji.
    """

    model_config = ConfigDict(extra="forbid")

    categories: list[str] = Field(min_length=1)
    priorities: list[str] = Field(min_length=1)
    departments: list[str] = Field(min_length=1)

    @model_validator(mode="after")
    def _bez_duplikata(self) -> Enums:
        for ime, vrednosti in (
            ("categories", self.categories),
            ("priorities", self.priorities),
            ("departments", self.departments),
        ):
            if len(set(vrednosti)) != len(vrednosti):
                raise ValueError(f"enums.{ime} sadrži duplikate")
        return self


class FieldSpec(BaseModel):
    """Definicija jednog podatka koji se izdvaja iz teksta zahteva."""

    model_config = ConfigDict(extra="forbid")

    name: str
    type: FieldType = "string"
    required: bool = False
    # Uslovna obaveznost: {"category": ["x", "y"]} znači "obavezno samo za te kategorije".
    required_when: dict[str, list[str]] | None = None
    values: list[str] | None = None  # samo za type == "enum"
    min: float | None = None
    max: float | None = None
    default: Any = None
    description: str = ""

    @model_validator(mode="after")
    def _enum_ima_vrednosti(self) -> FieldSpec:
        if self.type == "enum" and not self.values:
            raise ValueError(f"polje '{self.name}': type=enum zahteva listu 'values'")
        if self.type != "enum" and self.values:
            raise ValueError(f"polje '{self.name}': 'values' ima smisla samo uz type=enum")
        return self


class DerivedFact(BaseModel):
    """Činjenica izvedena poređenjem dve druge činjenice.

    Postoji da bi izvođenja tipa „zaliha je ispod minimuma" ostala u
    konfiguraciji umesto da se kao `if` naredba nasele u jezgro. Namerno
    podržava samo poređenje dve vrednosti jednim operatorom — ništa složenije.
    """

    model_config = ConfigDict(extra="forbid")

    name: str
    left: str  # ime činjenice sa leve strane poređenja
    op: str
    right: str | None = None  # ime činjenice sa desne strane
    value: Any = None  # ili konstanta, ako se poredi sa fiksnom vrednošću

    @model_validator(mode="after")
    def _tacno_jedna_desna_strana(self) -> DerivedFact:
        if (self.right is None) == (self.value is None):
            raise ValueError(
                f"izvedena činjenica '{self.name}': navesti tačno jedno od 'right' ili 'value'"
            )
        if self.op not in ALLOWED_OPERATORS:
            raise ValueError(
                f"izvedena činjenica '{self.name}': nepodržan operator '{self.op}'; "
                f"dozvoljeni: {sorted(ALLOWED_OPERATORS)}"
            )
        return self


class ToolSpec(BaseModel):
    """Deterministički alat: pretraga jedne tabele referentnih podataka.

    Svi alati u sistemu su ista stvar — pretraga CSV tabele, tačna ili
    približna — pa postoji jedan generički mehanizam umesto posebnog koda po
    alatu. Šta koji alat radi u potpunosti određuje ova specifikacija.

    `produces` deklariše koje činjenice alat dodaje. Zahvaljujući tome
    konfiguracija može unapred da proveri da se pravila pozivaju samo na
    činjenice koje zaista postoje.
    """

    model_config = ConfigDict(extra="forbid")

    name: str
    source: str  # putanja do CSV fajla sa referentnim podacima
    match: Literal["exact", "fuzzy"] = "exact"

    # --- približna pretraga ---
    # Ime ekstrahovanog polja koje daje tekst upita.
    # NAPOMENA: ovo polje se namerno ne zove "on" — YAML bi taj ključ protumačio
    # kao logičku vrednost True (YAML 1.1 tretira on/off/yes/no kao boolean).
    query_field: str | None = None
    match_column: str | None = None  # kolona tabele sa kojom se upit poredi
    min_score: float = Field(default=0.55, ge=0.0, le=1.0)
    score_fact: str | None = None  # činjenica u koju se upisuje ostvareni skor
    # Način poređenja. `token_set` je za kratke upite (izdvojen naziv),
    # `partial_token_set` za slučaj kada se kandidat traži unutar dužeg teksta.
    scorer: Literal["token_set", "partial_token_set", "wratio"] = "token_set"

    # Uslov pod kojim alat uopšte ima smisla. Isti oblik kao `when` u pravilima.
    # Bez ovoga bi izostanak pogotka tamo gde ga po prirodi stvari i nema
    # (npr. zaliha za nešto što se ne skladišti) bio prijavljen kao problem.
    applies_when: dict[str, Any] | None = None

    # --- tačna pretraga ---
    key: str | None = None  # ime činjenice čija vrednost je ključ
    key_column: str | None = None  # kolona tabele koja se poredi sa ključem

    # Činjenica koja nosi identifikator pronađenog zapisa. Evaluacija je koristi
    # da bi slobodno napisan naziv poredila preko šifre umesto doslovno.
    # Bez nje bi ime tog polja moralo biti ukucano u kodu za merenje, čime bi se
    # jezgro vezalo za jedan domen — na čemu je drugi domen i pao pri prenosu.
    id_fact: str | None = None

    produces: list[str] = Field(min_length=1)
    derived: list[DerivedFact] = Field(default_factory=list)

    @model_validator(mode="after")
    def _potpuna_specifikacija(self) -> ToolSpec:
        if self.match == "fuzzy" and not (self.query_field and self.match_column):
            raise ValueError(
                f"alat '{self.name}': približna pretraga zahteva 'query_field' i 'match_column'"
            )
        if self.match == "exact" and not (self.key and self.key_column):
            raise ValueError(
                f"alat '{self.name}': tačna pretraga zahteva 'key' i 'key_column'"
            )
        if self.score_fact and self.score_fact not in self.produces:
            raise ValueError(
                f"alat '{self.name}': 'score_fact' mora biti naveden i u 'produces'"
            )
        if self.id_fact and self.id_fact not in self.produces:
            raise ValueError(
                f"alat '{self.name}': 'id_fact' mora biti naveden i u 'produces'"
            )
        for d in self.derived:
            if d.name not in self.produces:
                raise ValueError(
                    f"alat '{self.name}': izvedena činjenica '{d.name}' nije u 'produces'"
                )
        return self


class Rule(BaseModel):
    """Jedno pravilo oblika `when -> then`.

    Svi uslovi u `when` moraju biti ispunjeni (logičko I). Vrednost uslova može
    biti skalar (jednakost), lista (pripadnost) ili rečnik sa jednim operatorom
    iz `ALLOWED_OPERATORS`.
    """

    model_config = ConfigDict(extra="forbid")

    id: str
    when: dict[str, Any] = Field(min_length=1)
    then: str
    description: str = ""


_NEMA = object()


def obuhvata(sire: Rule, uze: Rule) -> bool:
    """Da li je `sire` opštije pravilo od `uze`.

    Tačno kada `uze` sadrži sve uslove pravila `sire` sa istim vrednostima, uz
    eventualno još neke. Tada je odnos između njih namerna specijalizacija —
    specifičnije pravilo pokriva podslučaj opštijeg — a ne dvosmislenost.

    Posledica koja se koristi pri validaciji: ako opštije pravilo stoji ispre
    specifičnijeg, specifičnije nikada ne može pobediti.
    """
    return all(uze.when.get(k, _NEMA) == v for k, v in sire.when.items())


class RuleSet(BaseModel):
    """Uređeni skup pravila sa podrazumevanim ishodom.

    Pobeđuje **prvo** pravilo koje se poklopi, pa je redosled deo specifikacije,
    a ne slučajnost. Sva ostala poklapanja se i dalje evaluiraju da bi se
    detektovao konflikt (vidi `rules.evaluate`).
    """

    model_config = ConfigDict(extra="forbid")

    rules: list[Rule] = Field(default_factory=list)
    default: str

    @model_validator(mode="after")
    def _jedinstveni_id(self) -> RuleSet:
        ids = [r.id for r in self.rules]
        if len(set(ids)) != len(ids):
            raise ValueError("pravila u istom skupu moraju imati jedinstvene id-jeve")
        return self


class BaselineConfig(BaseModel):
    """Podešavanja rule-based baseline sistema.

    I baseline mora biti domenski konfigurabilan. Da su ključne reči u kodu,
    poređenje sa ostalim sistemima na drugom domenu bilo bi nemoguće bez
    prepravke jezgra — a upravo prenosivost je jedna od tvrdnji rada.

    Obrasci (`entity_patterns`) se primenjuju na izvorni tekst, a ključne reči
    na normalizovan tekst (mala slova, bez dijakritika), pa ih treba pisati
    bez kvačica.
    """

    model_config = ConfigDict(extra="forbid")

    min_match_score: float = Field(default=0.45, ge=0.0, le=1.0)
    # Reči koje poništavaju ključnu reč koja neposredno sledi ("nije hitno").
    # Bez ovoga baseline pada na negaciji, što bi ga učinilo slabijim nego što
    # rule-based pristup zaista jeste — a preslab baseline naduvava prednost
    # jezičkog modela i predstavlja pretnju validnosti poređenja.
    negation_words: list[str] = Field(default_factory=list)
    entity_patterns: dict[str, str] = Field(default_factory=dict)
    keyword_fields: dict[str, dict[str, list[str]]] = Field(default_factory=dict)
    category_keywords: dict[str, list[str]] = Field(default_factory=dict)
    unit_words: dict[str, list[str]] = Field(default_factory=dict)
    quantity_field: str | None = None
    unit_field: str | None = None


class ClassificationPolicy(BaseModel):
    """Kada se kategorija uzima iz referentnih podataka umesto od modela.

    Ako je traženo pouzdano prepoznato u sistemu evidencije, njegova vrsta je
    tamo zapisana i nema razloga da se pogađa. Ovo je isti princip po kome se
    prioritet računa pravilima: podatku iz sistema se veruje više nego modelu.

    Model ostaje jedini izvor kada prepoznavanje ne uspe — a tada slučaj ionako
    ide na ljudsku proveru.
    """

    model_config = ConfigDict(extra="forbid")

    category_fact: str  # činjenica koja nosi vrstu zapisanu u referentnim podacima
    score_fact: str  # činjenica sa merom pouzdanosti prepoznavanja
    min_score: float = Field(default=0.75, ge=0.0, le=1.0)


class ReviewPolicy(BaseModel):
    """Kada zahtev ide čoveku."""

    model_config = ConfigDict(extra="forbid")

    confidence_threshold: float = Field(ge=0.0, le=1.0)
    always_review_when: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _poznati_okidaci(self) -> ReviewPolicy:
        nepoznati = set(self.always_review_when) - REVIEW_TRIGGERS
        if nepoznati:
            raise ValueError(
                f"nepoznati okidači za ljudsku proveru: {sorted(nepoznati)}. "
                f"Dozvoljeni: {sorted(REVIEW_TRIGGERS)}"
            )
        return self


# ---------------------------------------------------------------------------
# Cela konfiguracija
# ---------------------------------------------------------------------------


class DomainConfig(BaseModel):
    """Kompletna definicija jednog domena."""

    model_config = ConfigDict(extra="forbid")

    domain: str
    version: str
    language: str = "sr"
    description: str = ""

    enums: Enums
    fields: list[FieldSpec] = Field(min_length=1)
    tools: list[ToolSpec] = Field(default_factory=list)

    priority_rules: RuleSet
    routing_rules: RuleSet
    review_policy: ReviewPolicy
    classification_policy: ClassificationPolicy | None = None
    baseline: BaselineConfig = Field(default_factory=BaselineConfig)
    confidence_weights: dict[str, float]
    next_action_templates: dict[str, str]
    prompts: dict[str, str] = Field(default_factory=dict)

    max_input_chars: int = 4000

    # Koren projekta u odnosu na koji se tumače relativne putanje (izvori alata,
    # fajlovi promptova). Ne dolazi iz YAML-a nego ga postavlja `load_domain_config`
    # na osnovu lokacije same konfiguracije.
    base_dir: Path | None = Field(default=None, exclude=True)

    # -- izvedeni pogledi ----------------------------------------------------

    @property
    def field_names(self) -> list[str]:
        return [f.name for f in self.fields]

    @property
    def required_field_names(self) -> list[str]:
        return [f.name for f in self.fields if f.required]

    def field(self, name: str) -> FieldSpec | None:
        for f in self.fields:
            if f.name == name:
                return f
        return None

    def known_facts(self) -> set[str]:
        """Sve činjenice na koje pravilo sme da se pozove.

        To su: kategorija, sva ekstrahovana polja i sve što alati proizvode.
        """
        facts = {"category"} | set(self.field_names)
        for t in self.tools:
            facts |= set(t.produces)
        return facts

    def reference_lookup(self) -> ToolSpec | None:
        """Alat koji slobodan tekst razrešava u zapis referentnih podataka.

        Evaluacija ga koristi da bi znala koje polje nosi naziv traženog i koja
        činjenica nosi njegovu šifru — bez toga bi ta imena morala biti ukucana
        u kodu za merenje.
        """
        return next((t for t in self.tools if t.match == "fuzzy" and t.id_fact), None)

    def priority_index(self, value: str) -> int:
        """Redni broj prioriteta u uređenoj listi.

        Koristi se za ordinalnu metriku: greška „za jedan nivo" nije ista kao
        greška „za tri nivoa".
        """
        return self.enums.priorities.index(value)

    # -- unakrsne provere ----------------------------------------------------

    @model_validator(mode="after")
    def _proveri_konzistentnost(self) -> DomainConfig:
        greske: list[str] = []

        imena = self.field_names
        if len(set(imena)) != len(imena):
            greske.append("imena polja moraju biti jedinstvena")

        greske += self._proveri_uslovnu_obaveznost()
        greske += self._proveri_pravila(self.priority_rules, "priority_rules", self.enums.priorities)
        greske += self._proveri_pravila(self.routing_rules, "routing_rules", self.enums.departments)
        greske += self._proveri_alate()
        greske += self._proveri_tezine()
        greske += self._proveri_baseline()

        if self.classification_policy is not None:
            cinjenice = self.known_facts()
            for ime, polje in (
                ("category_fact", self.classification_policy.category_fact),
                ("score_fact", self.classification_policy.score_fact),
            ):
                if polje not in cinjenice:
                    greske.append(
                        f"classification_policy.{ime} se poziva na nepoznatu činjenicu '{polje}'"
                    )

        if "default" not in self.next_action_templates:
            greske.append("next_action_templates mora sadržati ključ 'default'")

        if greske:
            raise ValueError("Neispravna konfiguracija domena:\n  - " + "\n  - ".join(greske))
        return self

    def _proveri_uslovnu_obaveznost(self) -> list[str]:
        greske: list[str] = []
        for f in self.fields:
            if not f.required_when:
                continue
            for kljuc, vrednosti in f.required_when.items():
                if kljuc == "category":
                    nepoznate = set(vrednosti) - set(self.enums.categories)
                    if nepoznate:
                        greske.append(
                            f"polje '{f.name}'.required_when.category sadrži "
                            f"nepostojeće kategorije: {sorted(nepoznate)}"
                        )
                elif kljuc not in self.field_names:
                    greske.append(
                        f"polje '{f.name}'.required_when se poziva na nepoznato polje '{kljuc}'"
                    )
        return greske

    def _proveri_pravila(self, skup: RuleSet, ime: str, dozvoljeni: list[str]) -> list[str]:
        greske: list[str] = []
        cinjenice = self.known_facts()

        if skup.default not in dozvoljeni:
            greske.append(f"{ime}.default = '{skup.default}' nije dozvoljena vrednost")

        # Nedostižno pravilo: opštije stoji ispred specifičnijeg, pa specifičnije
        # nikada ne može pobediti. Skoro uvek je greška u redosledu, i tiha je —
        # sistem radi, samo jedno pravilo nikad ne dođe na red.
        for i, raniji in enumerate(skup.rules):
            for kasniji in skup.rules[i + 1:]:
                if obuhvata(raniji, kasniji):
                    greske.append(
                        f"{ime}[{kasniji.id}] je nedostižno: pravilo {raniji.id} je opštije "
                        f"i stoji ispred njega, pa uvek pobeđuje. Zameniti im redosled."
                    )

        for r in skup.rules:
            if r.then not in dozvoljeni:
                greske.append(f"{ime}[{r.id}].then = '{r.then}' nije dozvoljena vrednost")
            for kljuc, uslov in r.when.items():
                if kljuc not in cinjenice:
                    greske.append(
                        f"{ime}[{r.id}].when se poziva na nepoznatu činjenicu '{kljuc}'. "
                        f"Poznate: {sorted(cinjenice)}"
                    )
                if isinstance(uslov, dict):
                    if len(uslov) != 1:
                        greske.append(
                            f"{ime}[{r.id}].when['{kljuc}'] mora imati tačno jedan operator"
                        )
                    nepoznati = set(uslov) - ALLOWED_OPERATORS
                    if nepoznati:
                        greske.append(
                            f"{ime}[{r.id}].when['{kljuc}'] koristi nepodržan operator "
                            f"{sorted(nepoznati)}; dozvoljeni: {sorted(ALLOWED_OPERATORS)}"
                        )
        return greske

    def _proveri_alate(self) -> list[str]:
        greske: list[str] = []
        imena = [t.name for t in self.tools]
        if len(set(imena)) != len(imena):
            greske.append("imena alata moraju biti jedinstvena")
        cinjenice = self.known_facts()
        for t in self.tools:
            if t.query_field and t.query_field not in self.field_names:
                greske.append(
                    f"alat '{t.name}'.query_field se poziva na nepoznato polje '{t.query_field}'"
                )
            if t.key and t.key not in cinjenice:
                greske.append(
                    f"alat '{t.name}'.key se poziva na nepoznatu činjenicu '{t.key}'"
                )
            for d in t.derived:
                for strana, ime in (("left", d.left), ("right", d.right)):
                    if ime is not None and ime not in cinjenice:
                        greske.append(
                            f"alat '{t.name}', izvedena činjenica '{d.name}'.{strana} "
                            f"se poziva na nepoznatu činjenicu '{ime}'"
                        )
        return greske

    def _proveri_baseline(self) -> list[str]:
        import re

        greske: list[str] = []
        b = self.baseline

        for polje in list(b.entity_patterns) + list(b.keyword_fields):
            if polje not in self.field_names:
                greske.append(f"baseline se poziva na nepoznato polje '{polje}'")

        for polje, obrazac in b.entity_patterns.items():
            try:
                re.compile(obrazac)
            except re.error as e:
                greske.append(f"baseline.entity_patterns['{polje}']: neispravan regularni izraz ({e})")

        for polje, mapa in b.keyword_fields.items():
            spec = self.field(polje)
            if spec and spec.type == "enum" and spec.values:
                nepoznate = set(mapa) - set(spec.values)
                if nepoznate:
                    greske.append(
                        f"baseline.keyword_fields['{polje}'] sadrži vrednosti van enum-a: "
                        f"{sorted(nepoznate)}"
                    )

        nepoznate = set(b.category_keywords) - set(self.enums.categories)
        if nepoznate:
            greske.append(f"baseline.category_keywords sadrži nepostojeće kategorije: {sorted(nepoznate)}")

        for ime, polje in (("quantity_field", b.quantity_field), ("unit_field", b.unit_field)):
            if polje and polje not in self.field_names:
                greske.append(f"baseline.{ime} se poziva na nepoznato polje '{polje}'")

        return greske

    def _proveri_tezine(self) -> list[str]:
        greske: list[str] = []
        nepoznate = set(self.confidence_weights) - CONFIDENCE_COMPONENTS
        if nepoznate:
            greske.append(
                f"nepoznate komponente confidence skora: {sorted(nepoznate)}. "
                f"Dozvoljene: {sorted(CONFIDENCE_COMPONENTS)}"
            )
        zbir = sum(self.confidence_weights.values())
        if abs(zbir - 1.0) > 1e-6:
            greske.append(f"confidence_weights moraju zbirno dati 1.0, a daju {zbir:.4f}")
        return greske


# ---------------------------------------------------------------------------
# Učitavanje
# ---------------------------------------------------------------------------


def load_domain_config(path: str | Path) -> DomainConfig:
    """Učitava i validira domensku konfiguraciju iz YAML fajla.

    Podiže `ConfigError` sa čitljivom porukom ako fajl ne postoji, nije validan
    YAML, ili ne zadovoljava pravila konzistentnosti.
    """
    p = Path(path)
    if not p.is_file():
        raise ConfigError(f"Konfiguracija ne postoji: {p}")

    try:
        sirovo = yaml.safe_load(p.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise ConfigError(f"Neispravan YAML u {p}:\n{e}") from e

    if not isinstance(sirovo, dict):
        raise ConfigError(f"Očekivan je YAML rečnik na najvišem nivou u {p}")

    try:
        konfiguracija = DomainConfig.model_validate(sirovo)
    except Exception as e:
        raise ConfigError(f"Neispravna konfiguracija u {p}:\n{e}") from e

    # config/domains/<ime>.yaml  ->  koren projekta je dva nivoa iznad
    konfiguracija.base_dir = p.resolve().parents[2]
    return konfiguracija
