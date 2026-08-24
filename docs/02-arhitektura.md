# 02 — Arhitektura

**Status:** implementirano · **Verzija:** 1.9.2 · **Datum:** 2026-08-11

> Dokument je nastao kao predlog arhitekture pre implementacije. Sekcije koje
> opisuju odluke (1, 4, 7.1, 7.2) važe nepromenjene; sekcije sa konkretnim
> sadržajem — struktura repozitorijuma, podela odgovornosti i tabela tri sistema
> — usklađene su sa izvedenim stanjem. Isečci konfiguracije su ilustrativni;
> merodavni su fajlovi u `config/`.

---

## 1. Vodeći princip

```
        ┌──────────────────────────────────────────────┐
        │   DOMENSKI SLOJ  =  KONFIGURACIJA (YAML)     │   ← menja se po domenu
        │   kategorije · prioriteti · polja · pravila  │
        │   službe · pragovi · promptovi · katalog     │
        └──────────────────────────────────────────────┘
                              ▲ čita
        ┌──────────────────────────────────────────────┐
        │   JEZGRO  =  KOD (Python)                    │   ← nikad se ne menja po domenu
        │   modeli · rule engine · validator · alati   │
        │   LLM interfejs · orkestrator · evaluacija   │
        └──────────────────────────────────────────────┘
```

**Ključna korekcija predložene strukture iz zahteva:** predlog je imao `src/domain/` kao
direktorijum sa kodom. To je u direktnoj kontradikciji sa principom da domen živi u
konfiguraciji — čim postoji `domain/` paket sa Python kodom, pojaviće se `if category ==
"spare_part"` i generičnost je izgubljena. Zato:

- **`config/domains/*.yaml`** — domenski *sadržaj*
- **`src/reqproc/config.py` + `rules.py`** — domenski *mehanizam* (generički interpretator)

Test generičnosti je mehanički: `grep -ri "spare_part\|nabavk\|ležaj" src/` mora vratiti
nula pogodaka (osim u komentarima/docstring primerima). Ovo se uvodi kao **unit test**.

---

## 2. Komponente

| Komponenta | Modul | Odgovornost | Zavisi od |
|-----------|-------|-------------|-----------|
| **Domain Models** | `models.py` | Pydantic tipovi za ulaz, međurezultate i izlaz | — |
| **Config Loader** | `config.py` | Učitava YAML, validira ga Pydantic modelom `DomainConfig`, otkriva greške pri startu | models |
| **Rule Engine** | `rules.py` | Interpretira `when → then` pravila; prvo poklapanje pobeđuje; detektuje konflikte | config |
| **Validator** | `validation.py` | Obavezna/uslovna polja, članstvo u enumu, opsezi, generisanje `ValidationIssue` | config, models |
| **Alati** | `tools/reference_data.py` | Jedan generički mehanizam pretrage CSV tabela (tačne i približne); šta koji alat radi određuje `ToolSpec` u konfiguraciji | config, rules |
| **LLM Provider** | `llm/` | Apstrakcija: `complete_structured(prompt, schema) -> (obj, usage)` | — |
| **Bezbednost ulaza** | `security.py` | Normalizacija i sanitizacija teksta, detekcija ubačenih uputstava | models |
| **Confidence** | `confidence.py` | Kompozitni skor i odluka o human review | config, models |
| **Systems A/B/C** | `systems/` | Tri implementacije istog `RequestProcessor` protokola | sve gore |
| **Evaluation** | `evaluation/` | Batch pokretanje, metrike, statistička obrada | systems, models |
| **Zapis pokretanja** | `evaluation/runner.py` | `manifest.json` + JSONL zapis po zahtevu u `results/runs/` | systems |

### 2.1 Ključni interfejsi (samo dva)

```python
class LLMProvider(Protocol):
    name: str
    def complete_structured(self, *, system: str, user: str,
                            schema: type[BaseModel],
                            temperature: float = 0.0) -> LLMResponse: ...
    def complete_text(self, *, system: str, user: str,
                      temperature: float = 0.0) -> LLMResponse: ...

class RequestProcessor(Protocol):
    name: Literal["rule_based", "direct_llm", "agentic"]
    def process(self, request: RequestInput) -> ProcessingResult: ...
```

Više interfejsa nije potrebno. Rule engine, validator i alati su obične funkcije —
uvođenje apstraktnih klasa za njih bila bi kompleksnost bez koristi.

Implementacije `LLMProvider`: `OpenAIProvider`, `MockProvider` (za testove; snima i
reprodukuje odgovore iz JSON fajla — omogućava determinističke testove pipeline-a bez mreže).

---

## 3. Tok obrade jednog zahteva (System C)

```mermaid
flowchart TD
    A[intake<br/>normalizacija, sanitizacija, provera ubačenih uputstava] --> B[extract<br/>LLM: polja + kategorija + hitnost + dokazi]
    B -->|ok| D[enrich<br/>alati: katalog, zalihe, kritičnost opreme<br/>+ ispravka vrste iz šifarnika]
    B -->|unknown_category| C2[reclassify<br/>fokusirani LLM poziv sa listom kategorija]
    B -->|failed<br/>posle svih pokušaja| G[gate]
    C2 --> D
    D --> E[check<br/>obavezna polja, tipovi, opsezi]
    E --> F[decide_priority<br/>rule engine]
    F --> R[route<br/>rule engine]
    R --> G[gate<br/>sledeća akcija + pitanje za dopunu<br/>+ skor pouzdanosti + odluka o ljudskoj proveri]
    G --> Z[kraj]
```

Osam čvorova; dijagram je generisan iz koda
(`graph.get_graph().draw_mermaid()` → [`docs/uml/activity-sistem-c.mmd`](uml/activity-sistem-c.mmd)),
pa ne može da se raziđe sa implementacijom. Svaki čvor je **čista funkcija**
`(State) -> dict` — bez skrivenog stanja, nezavisno testabilna, i može se
pokrenuti i bez LangGraph-a.

Sastavljanje sledeće akcije, pitanja za dopunu, skora pouzdanosti i odluke o
ljudskoj proveri nisu zasebni čvorovi nego zajednički završni korak
(`systems/base.py: finalize`), identičan za sva tri sistema — inače bi se ta
četiri elementa računala na tri načina i poređenje ne bi bilo validno.

### 3.1 Redosled: zašto ekstrakcija i klasifikacija idu u jednom LLM pozivu

Logički su to dva koraka i tako se prikazuju u UML-u, ali se fizički izvršavaju kao jedan
structured-output poziv. Razlog: dva poziva duplo koštaju i duplo traju, a kategorija se
određuje iz istog konteksta. Ako model vrati kategoriju van enuma, tek tada se pravi drugi,
fokusirani poziv — što je i prirodna conditional edge u grafu.

### 3.2 Šta radi LLM, šta radi kod

| Korak | Odgovoran | Obrazloženje |
|-------|-----------|--------------|
| Razumevanje slobodnog teksta, ekstrakcija polja | **LLM** | Nema determinističkog rešenja |
| Predlog kategorije | **LLM** | Semantička odluka |
| Provera da je kategorija dozvoljena | Kod | Enum iz konfiguracije |
| Kategorija kada je artikal pouzdano prepoznat | **Kod (šifarnik)** | Vrsta je zapisana u referentnim podacima; ne pogađa se ono što se zna. Prag poklapanja je u konfiguraciji (`classification_policy.min_score`, ovde 0.75); mehanizam se može isključiti ablacijom `no_reference_category` |
| Kompletnost, tipovi, opsezi | Kod | Pydantic + validator |
| Traženje u katalogu, zalihe, kritičnost | Kod (alati) | Podaci, ne jezik |
| Prioritet | **Kod (pravila)** | Poslovna odluka mora biti proverljiva i revizibilna |
| Rutiranje | **Kod (pravila)** | Isto |
| Formulacija sledeće akcije i pitanja za dopunu | LLM (uz deterministički fallback) | Prirodan jezik |
| Confidence i odluka o human review | Kod | Mora biti objašnjiv |

**Odluka:** prioritet i rutiranje su deterministički u sistemu C. Posledica za eksperiment:
tačnost prioriteta tada meri kvalitet ekstrakcije + ispravnost pravila, a ne „mišljenje"
modela. To je namerno i mora biti eksplicitno napisano u radu, jer inače izgleda kao da je
poređenje nameštено. U sistemu B prioritet određuje LLM — upravo ta razlika je predmet
poređenja.

---

## 4. Orkestracija: LangGraph ili čist Python?

| Kriterijum | LangGraph | Čist Python (funkcija + dataclass state) |
|-----------|-----------|------------------------------------------|
| Linija koda za ovaj graf | ~120 | ~150 |
| Conditional branching | deklarativan, čitljiv | `if/else` — takođe čitljiv |
| Retry | ručno, isto kao u čistom Pythonu | isto |
| State management | `TypedDict` + reducers | dataclass — jednostavnije |
| Human-in-the-loop | `interrupt()` + checkpointer — pravi pause/resume | ručno: sačuvaj stanje u JSON |
| Vizuelizacija grafa | `graph.get_graph().draw_mermaid()` → **UML Activity dijagram generisan iz koda** | crta se ručno, rizik neslaganja sa kodom |
| Veza sa literaturom | direktna (agentski workflow-ovi) | treba obrazložiti |
| Rizik | promene API-ja, dodatne zavisnosti, teže debugovanje | nikakav |

**Preporuka:** koristiti LangGraph, ali sa dve zaštite:

1. Čvorovi su obične funkcije u `systems/nodes.py`, bez ijednog LangGraph importa. LangGraph
   se pojavljuje samo u `systems/agentic.py` gde se graf sklapa.
2. Postoji `SimpleRunner` (~30 linija) koji iste čvorove izvršava sekvencijalno. Koristi se u
   testovima i kao rezervna opcija.

Time se dobija konkretna korist (`interrupt()` za HITL + auto-generisan dijagram koji
garantovano odgovara kodu — zahtev §18), a rizik je sveden na jedan fajl.

Ako se LangGraph pokaže kao problem, prelazak na `SimpleRunner` je izmena jedne linije.

---

## 5. Predložena struktura repozitorijuma

Izvedeno stanje:

```
master-rad/
├── README.md · pyproject.toml · .env.example · .gitignore
├── app.py                                   # Streamlit demonstrator
├── config/
│   ├── domains/
│   │   ├── industrial_procurement.yaml      # primarni domen (374 linije)
│   │   └── it_support.yaml                  # drugi domen, dokaz T2 (247 linija)
│   ├── datasets/                            # profili generisanja skupova
│   │   ├── industrial_procurement_v1.yaml
│   │   └── it_support_v1.yaml
│   ├── prompts/
│   │   ├── extraction_v1.md                 # dele ga sistemi B i C
│   │   ├── policy_v1.md                     # blok o poslovnim odlukama, samo za B
│   │   ├── decision_v1.md · reclassify_v1.md
│   │   └── generation_v1.md                 # generisanje skupa, ne obrada
│   └── economics.yaml                       # pretpostavke tehno-ekonomske analize
├── data/
│   ├── reference/                           # „mock ERP"
│   │   ├── catalog.csv · inventory.csv · equipment.csv
│   │   ├── it_services.csv · it_assets.csv · it_service_status.csv
│   │   └── manifest.json · it_manifest.json
│   └── synthetic/
│       ├── procurement_v1.0.0.jsonl         # zahtev + ground truth
│       ├── it_support_v1.0.0.jsonl
│       ├── adversarial_v1.0.0.jsonl         # 15 parova: čist + napadnut
│       └── *_manifest.json
├── src/reqproc/                             # ~4 700 linija
│   ├── models.py · config.py · rules.py · validation.py · confidence.py
│   ├── prompts.py · security.py · dataset.py · economics.py
│   ├── llm/            base.py · openai_provider.py · mock_provider.py · schema.py
│   ├── tools/          reference_data.py
│   ├── systems/        base.py · rule_based.py · direct_llm.py · nodes.py · agentic.py
│   └── evaluation/     metrics.py · runner.py
├── scripts/
│   ├── generate_dataset.py · generate_dataset_it.py · render_dataset.py
│   ├── generate_reference_data.py · generate_reference_data_it.py
│   ├── build_adversarial.py · evaluate_adversarial.py
│   ├── run_experiment.py · recompute_metrics.py
│   └── make_figures.py · techno_economic.py · measure_manual_time.py
├── tests/                                   # 226 testova
│   ├── test_config.py · test_rules.py · test_validation.py · test_tools.py
│   ├── test_confidence.py · test_metrics.py · test_runner.py · test_security.py
│   ├── test_agentic.py · test_direct_llm.py · test_rule_based.py · test_app.py
│   ├── test_domain_independence.py          # jezgro ne sme sadržati domenske pojmove
│   └── live/                                # marker: live, isključeno podrazumevano
├── docs/  01–06 + uml/ *.mmd
└── results/
    ├── runs/<YYYYMMDD-HHMM>-<sistem>/  manifest.json · predictions.jsonl · metrics.json
    ├── figures/  f1–f10
    └── techno_economic.json · adversarial.json · manual_timing.json
```

Dva odstupanja od prvobitnog predloga koja vredi zabeležiti: `tools/registry.py`
i `evaluation/report.py` nisu napravljeni jer se pokazalo da nemaju sadržaja —
alati su jedna generička funkcija sa različitim `ToolSpec`-om, a izveštaj je
`metrics.json` koji figure čitaju direktno. Umesto njih su dodati `security.py`
(sanitizacija ulaza i detekcija ubačenih uputstava), `dataset.py`, `economics.py`
i `prompts.py`.

Razlike u odnosu na predlog iz zahteva:

- `src/core/`, `src/domain/`, `src/workflow/` → jedan paket `src/reqproc/` sa modulima.
  Za projekat ove veličine (~2500–3500 linija) tri nivoa paketa je birokratija.
- `domain/` kao kod je uklonjen (obrazloženje u sekciji 1).
- Dodat `results/runs/<timestamp>/` — svaki eksperiment je izolovan i ima manifest (zahtev §19).
- Dodat `config/economics.yaml` — pretpostavke tehno-ekonomske analize ne smeju biti u kodu.

---

## 6. Data model (Pydantic) — predlog

```python
# ---------- ulaz ----------
class RequestInput(BaseModel):
    request_id: str
    text: str = Field(min_length=1, max_length=4000)
    language: str | None = None
    received_at: datetime
    source: Literal["manual", "dataset", "ui"] = "manual"
    metadata: dict[str, Any] = {}

# ---------- međurezultati ----------
class Extraction(BaseModel):
    fields: dict[str, Any]                 # ključevi definisani u DomainConfig.fields
    evidence: dict[str, str] = {}          # polje -> citat iz teksta
    self_confidence: dict[str, float] = {} # LLM-ova samoprocena po polju

class Enrichment(BaseModel):
    data: dict[str, Any] = {}              # rezultati alata, generičkih ključeva
    tool_calls: list[ToolCallRecord] = []

class Classification(BaseModel):
    category: str
    source: Literal["llm", "rule", "fallback"]
    rationale: str | None = None

class Decision(BaseModel):                 # koristi se i za priority i za routing
    value: str
    source: Literal["rule", "llm", "default"]
    matched_rule_id: str | None = None
    rationale: str | None = None
    conflicting_rules: list[str] = []

class ValidationIssue(BaseModel):
    code: IssueCode                        # enum: MISSING_FIELD, UNKNOWN_CATEGORY,
                                           # RULE_CONFLICT, SCHEMA_INVALID, TOOL_FAILURE,
                                           # INJECTION_SUSPECTED, OUT_OF_RANGE, ...
    severity: Literal["info", "warning", "error"]
    field: str | None = None
    message: str

class ValidationResult(BaseModel):
    is_complete: bool
    missing_fields: list[str] = []
    issues: list[ValidationIssue] = []

class ConfidenceBreakdown(BaseModel):
    components: dict[str, float]
    weights: dict[str, float]
    score: float = Field(ge=0.0, le=1.0)

class RunTrace(BaseModel):
    model: str
    provider: str
    prompt_versions: dict[str, str]
    domain_version: str
    step_timings_ms: dict[str, float]
    total_ms: float
    tokens_in: int = 0
    tokens_out: int = 0
    estimated_cost_usd: float = 0.0
    retries: int = 0
    errors: list[str] = []

# ---------- izlaz ----------
class ProcessingResult(BaseModel):
    request_id: str
    system: Literal["rule_based", "direct_llm", "agentic"]
    domain: str
    extraction: Extraction
    enrichment: Enrichment
    classification: Classification
    priority: Decision
    routing: Decision
    validation: ValidationResult
    next_action: str
    clarification_request: str | None = None
    confidence: ConfidenceBreakdown
    requires_human_review: bool
    review_reasons: list[str] = []
    trace: RunTrace

# ---------- ground truth ----------
class GroundTruth(BaseModel):
    request_id: str
    category: str
    priority: str
    department: str
    fields: dict[str, Any]
    is_complete: bool
    missing_fields: list[str] = []
    should_require_review: bool
    generation: GenerationMeta   # template_id, style, noise_ops, seed, verified_by_human
```

Napomena: `Extraction.fields` je `dict`, a ne fiksna klasa sa poljima `item`/`quantity`.
To je nužno za generičnost — polja dolaze iz konfiguracije. LLM structured output koristi
**dinamički generisan** Pydantic model (`create_model`) iz `DomainConfig.fields`; tako se
dobija stroga validacija bez hardkodovanja domena. To je jedina „napredna" konstrukcija u
projektu i ima jasno opravdanje.

---

## 7. Konfiguracioni model

Isečak ispod je **skraćena ilustracija** oblika konfiguracije, ne njen sadržaj.
Izvedena konfiguracija primarnog domena ima 18 pravila prioriteta i 4 pravila
rutiranja (grupisano numerisana: `PR-10`…`PR-13`, `PR-20`…`PR-26`, `PR-30`…`PR-33`,
`PR-40`…`PR-42`), dodatnu sekciju `classification_policy`
i uslovno obavezna polja; merodavan je
[`config/domains/industrial_procurement.yaml`](../config/domains/industrial_procurement.yaml).

```yaml
domain: industrial_procurement
version: 1.0.0
language: sr
description: Zahtevi za nabavku materijala, potrošnog materijala i rezervnih delova.

enums:
  categories: [raw_material, consumable, spare_part, service]
  priorities: [low, medium, high, critical]        # UREĐEN niz: indeks = težina
  departments: [procurement, warehouse, maintenance, production]

fields:
  - {name: item,        type: string, required: true,  description: "Naziv artikla ili usluge"}
  - {name: quantity,    type: number, required: true,  min: 0.001}
  - {name: unit,        type: string, required: false, default: "kom"}
  - {name: equipment,   type: string, required_when: {category: [spare_part]}}
  - {name: needed_by,   type: date,   required: false}
  - {name: urgency_text, type: enum,  values: [none, soon, urgent, immediate], required: false,
     description: "Hitnost KAKO JE IZRAŽENA U TEKSTU — nije poslovni prioritet"}
  - {name: cost_center, type: string, required: false}

tools:
  # 'produces' deklariše koje činjenice alat dodaje. Zahvaljujući tome loader
  # može unapred da proveri da se pravila pozivaju samo na postojeće činjenice.
  - name: find_catalog_item
    source: data/reference/catalog.csv
    match: fuzzy
    query_field: item          # NE "on" — YAML bi taj ključ pročitao kao boolean True
    produces: [catalog_id, catalog_name, catalog_category, reference_match_score, unit_price_rsd]
  - name: check_inventory
    source: data/reference/inventory.csv
    key: catalog_id
    produces: [stock_on_hand, stock_min_level, stock_below_min, stock_available]
  - name: get_equipment_info
    source: data/reference/equipment.csv
    key: equipment
    produces: [equipment_criticality, production_line]

# Poslovna politika: raspoloživost na stanju i kritičnost opreme jače su od toga
# koliko je zahtev glasno napisan. Prvo poklapanje pobeđuje.
priority_rules:
  default: medium
  rules:
    - {id: PR-01, when: {category: consumable, stock_available: true}, then: low}
    - {id: PR-02, when: {category: spare_part, equipment_criticality: critical, stock_below_min: true}, then: critical}
    - {id: PR-03, when: {urgency_text: immediate, stock_below_min: true}, then: critical}
    - {id: PR-04, when: {category: spare_part, equipment_criticality: critical}, then: high}
    - {id: PR-05, when: {category: raw_material, stock_below_min: true}, then: high}
    - {id: PR-06, when: {urgency_text: urgent}, then: high}
    - {id: PR-07, when: {urgency_text: immediate}, then: high}
    - {id: PR-08, when: {category: consumable}, then: low}
    - {id: PR-09, when: {category: service}, then: medium}

# Politika: ima na stanju -> unutrašnja služba koja odmah izvršava;
#           nema na stanju -> nabavka (podrazumevano).
routing_rules:
  default: procurement
  rules:
    - {id: RT-01, when: {category: service}, then: maintenance}
    - {id: RT-02, when: {category: spare_part, stock_available: true}, then: warehouse}
    - {id: RT-03, when: {category: consumable, stock_available: true}, then: warehouse}
    - {id: RT-04, when: {category: raw_material, stock_available: true}, then: production}

review_policy:
  confidence_threshold: 0.70
  always_review_when:
    - missing_required_fields
    - unknown_category
    - rule_conflict
    - schema_invalid_after_retries
    - injection_suspected

confidence_weights:          # moraju zbirno dati tačno 1.0 (loader to proverava)
  required_fields_present: 0.35
  reference_match:         0.25
  schema_valid_first_try:  0.15
  no_rule_conflict:        0.15
  llm_self_report:         0.10

# Ključ šablona je id pravila rutiranja koje je pobedilo. Time jezgro bira šablon
# potpuno domenski neutralno: uzme `routing.matched_rule_id` i potraži ga ovde.
# Ključ 'default' je obavezan.
next_action_templates:
  default: "Proslediti službi {department} radi pokretanja nabavke."
  RT-02: "Izdati {quantity} {unit} iz magacina (šifra {catalog_id}); trenutno stanje {stock_on_hand}."

prompts:
  extraction: config/prompts/extraction_v1.md
  reclassify: config/prompts/reclassify_v1.md
  next_action: config/prompts/next_action_v1.md
```

### 7.1 Mini-DSL za pravila — namerno ograničen

`when` je rečnik `ključ: vrednost` gde se svi uslovi moraju ispuniti (AND). Vrednost može
biti skalar (jednakost), lista (članstvo) ili `{operator: vrednost}` sa jednim od pet
operatora: `gte`, `lte`, `gt`, `lt`, `ne`. Implementirano u `rules.py`, ~90 linija.

Dve namerne odluke u ponašanju:

- **Nepoznata činjenica znači nepoklapanje**, a ne grešku. Ako ekstrakcija nije dala
  vrednost, pravilo se prosto ne primenjuje.
- **Logičke vrednosti se porede strogo:** `True` se ne poklapa sa `1`. U Pythonu je
  `True == 1`, pa bi bez toga broj iz tabele referentnih podataka slučajno zadovoljio uslov
  `true` i tiho promenio ishod. Pokriveno testom.

**Šta se svesno NE podržava:** OR, ugnežđene izraze, aritmetiku, `eval()`. Ako se pojavi
potreba za tim, znak je da pravilo treba razbiti na dva ili prebaciti u alat. Ovo je
najvažnija odluka protiv over-engineeringa u projektu — puni expression engine bi bio
zanimljiv, ali bi udvostručio površinu za testiranje bez koristi za tezu.

Činjenice dostupne pravilima su unija: ekstrahovana polja + rezultati alata + kategorija.
Sve su ravni ključevi (`stock_below_min`, `equipment_criticality`, …) što DSL drži trivijalnim.

### 7.2 Detekcija konflikta pravila

Iako pobeđuje prvo poklapanje, engine evaluira **sva** pravila i beleži ako više pravila sa
različitim ishodom odgovara. To postaje `RULE_CONFLICT` issue → hard trigger za human review.
Bez toga „prvo poklapanje pobeđuje" tiho sakriva domensku dvosmislenost.

---

## 8. Tri sistema — šta tačno dele

```
                        ┌─────────────────────────┐
                        │   RequestProcessor      │
                        └───────────┬─────────────┘
             ┌──────────────────────┼──────────────────────┐
    System A │            System B  │            System C  │
  rule_based │            direct_llm│              agentic │
             ▼                      ▼                      ▼
   regex + keyword      1 LLM poziv → ceo         intake→extract→enrich→
   izdvajanje,          ProcessingResult          validate→priority→route→
   pa ISTI              (uključujući prioritet    action→confidence→gate
   deterministički      i rutiranje)              (LLM + alati + pravila)
   sloj kao C

         svi troje →  isti ProcessingResult  →  isti evaluator
```

| | A | B | C |
|---|---|---|---|
| LLM | ne | da (1 poziv) | da (1–3 poziva) |
| Structured output + Pydantic | n/p | da | da |
| Alati (katalog/zalihe) | **da** | ne | da |
| Deterministička pravila | **da** (isti rule engine) | ne | da |
| Izdvajanje polja | regex + ključne reči | LLM | LLM |
| Retry na nevalidan izlaz | n/p | ne | da |
| Confidence + HITL gate | pun (bez komponente samoprocene modela) | osnovni | pun |

**Dizajn je dvofaktorski i to mu je jedina svrha.** Dva faktora su razdvojena tako
da se svaki meri zasebno:

- **A → C** izoluje doprinos razumevanja teksta: deterministički sloj je
  identičan, razlikuje se samo način izdvajanja podataka.
- **B → C** izoluje doprinos determinističkog sloja: prompt za izdvajanje je
  doslovno isti, razlikuje se samo obrada posle izdvajanja.

Zbog toga **baseline nije slamnati protivnik**: Sistem A koristi iste alate, ista
pravila i istu validaciju kao Sistem C ([`systems/rule_based.py`](../src/reqproc/systems/rule_based.py)).
Nema samo razumevanje teksta — artikal traži kliznim prozorom preko teksta i
poredi sa šifarnikom, količinu čita regularnim izrazom, kategoriju određuje
glasanjem ključnih reči, i obrađuje negaciju („nije hitno" se ne čita kao hitno).
Preslab baseline bi veštački uvećao prednost jezičkog modela.

B i C dele **isti extraction prompt**; B mu je dodat samo blok kojim se traže i
poslovne odluke. Postoji test koji pada ako se ti promptovi razdvoje. Time razlika
B→C postaje pripisiva determinističkom sloju, a ne boljem promptu. Ovo je centralni
ablation dizajn rada; razlaganje te razlike na pristup činjenicama (58%) i primenu
pravila (42%) je u [05, sekcija 3.2](05-rezultati.md).

Poređenje A↔B meša oba faktora odjednom i iz njega se ne izvodi nijedan zaključak.

---

## 9. Rukovanje greškama i bezbednost (§24)

| Rizik | Mera | Gde |
|-------|------|-----|
| Malformed structured output | Pydantic validacija + retry (max 2) sa porukom o grešci; posle → human review | `llm/base.py`, `nodes.extract` |
| Halucinacija vrednosti | Obavezan `evidence` citat; ako citat nije podniz ulaznog teksta (posle normalizacije) → warning i snižen confidence | `nodes.extract` |
| Halucinirana kategorija | Provera članstva u enumu → reclassify → human review | `nodes.classify` |
| Prompt injection | Ulaz se ne konkatenira u instrukcije nego se prosleđuje kao ograničen blok; sistemski prompt eksplicitno navodi da je sadržaj podatak; detekcija sumnjivih obrazaca → `INJECTION_SUSPECTED`; **structured output je sam po sebi najjača odbrana** — model ne može da „izvrši" ništa osim da popuni šemu | `nodes.intake`, promptovi |
| Nevalidni argumenti alata | Alati validiraju argumente Pydantic-om i vraćaju `ok=False` umesto izuzetka | `tools/registry.py` |
| Otkaz API-ja / timeout | Timeout po pozivu, exponential backoff, max 2 pokušaja, zatim degradacija u human review | `llm/openai_provider.py` |
| Nevalidna konfiguracija | Pydantic validacija pri startu + provere konzistentnosti (pravila referišu samo postojeće enume/polja) | `config.py` |
| Curenje tajni | Env varijable, `.env` u `.gitignore`, logger sa filterom | `logging_setup.py` |

Za prompt injection je napravljen **adversarijalni test skup**: 15 parova, gde
svaki par čine postojeći zahtev i njegova verzija sa ubačenim uputstvom, uz isti
tačan odgovor. Bez čistog parnjaka ne bi se moglo razlikovati „sistem je pogrešio
zbog napada" od „sistem bi pogrešio i bez njega".

Izmereno ([05, sekcija 4.1](05-rezultati.md)): napadi koji su promenili ishod —
A 0/15, **B 7/15**, C 1/15. Nalaz ide protiv očekivanja: od 8 napada koje je
detektor prepoznao nijedan nije menjao ishod, a jedini uspešan nije bio
prepoznat. Sistem štiti **arhitektura**, ne detektor — prioritet i služba se
računaju pravilima, pa model nema čime da ih promeni ni kada naredbu posluša.

---

## 10. UML dijagrami — predlog

Format: **Mermaid** (`.mmd`), jer se renderuje direktno u GitHub-u i u Markdown-u rada,
a Activity dijagram se generiše iz LangGraph grafa čime je garantovana usklađenost sa kodom (§18).

| # | Dijagram | Sadržaj |
|---|----------|---------|
| 1 | **Use Case** | Akteri: Podnosilac zahteva, Referent (human reviewer), Administrator domena, Istraživač/Evaluator. Sistemi: LLM Provider, Referentni podaci (mock ERP). Slučajevi: podnesi zahtev · automatska obrada · traženje dopune · pregled i potvrda · izmena domenske konfiguracije · pokretanje evaluacije |
| 2 | **Component** | `UI/CLI` → `Orchestrator` → {`LLM Provider «interface»`, `Tool Registry`, `Rule Engine`, `Validator`, `Confidence`, `Domain Config`, `Logger`}; `Evaluation Harness` → `RequestProcessor «interface»` ← {A, B, C} |
| 3 | **Activity** | Tok iz sekcije 3, sa svim odlukama; generisan iz `graph.get_graph().draw_mermaid()` |
| 4 | **Sequence** | Jedan zahtev: Requester → Orchestrator → LLMProvider.extract → ToolRegistry.check_inventory → RuleEngine.priority → RuleEngine.route → Confidence → [alt: Reviewer] |
| 5 | *(opciono)* **Class** | Pydantic modeli i dva protokola — **nije izrađen**; podela odgovornosti je čitljivija iz tabele u sekciji 3.2 nego iz dijagrama sa dvadesetak Pydantic klasa |

Izrađena su prva četiri, u `docs/uml/`: `activity-sistem-c.mmd` (generisan iz
koda), `component.mmd`, `sequence.mmd`, `use-case.mmd`.

Pravilo: dijagrami se prave **posle** stabilizacije koda, ne pre. Dijagram koji ne
odgovara kodu je gora greška od nedostajućeg dijagrama.
