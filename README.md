# Generički sistem za automatizovanu obradu tekstualnih zahteva

Praktični deo master rada: *„Projektovanje i evaluacija generičkog sistema za automatizovanu
obradu tekstualnih zahteva primenom velikih jezičkih modela i agentske arhitekture, sa
primenom u industrijskom okruženju."*

Sistem prima slobodno napisan tekstualni zahtev i proizvodi strukturiran, validiran i
objašnjiv rezultat obrade. Jezgro je domenski nezavisno — sve što je specifično za konkretnu
vrstu zahteva nalazi se u YAML konfiguraciji.

Demonstracioni domen: **nabavka materijala, potrošnog materijala i rezervnih delova u
industrijskom sistemu.** Drugi domen (IT podrška) služi kao dokaz generičnosti.

---

## Dokumentacija

| Dokument | Sadržaj |
|----------|---------|
| [docs/00-literatura.md](docs/00-literatura.md) | Pregled literature dogovoren sa mentorom — svaki izvor povezan sa odlukom koju obrazlaže |
| [docs/01-funkcionalna-specifikacija.md](docs/01-funkcionalna-specifikacija.md) | Šta sistem radi i šta ne radi, ulaz/izlaz, domenski model, confidence, kriterijumi uspeha |
| [docs/02-arhitektura.md](docs/02-arhitektura.md) | Komponente, tok obrade, Pydantic modeli, konfiguracioni model, UML plan |
| [docs/03-eksperimentalni-dizajn.md](docs/03-eksperimentalni-dizajn.md) | Metodologija sintetičkog dataseta, metrike, statistička obrada, tehno-ekonomska analiza |
| [docs/04-roadmap.md](docs/04-roadmap.md) | Obim rada, faze, procene, rizici, pravila razvoja |
| [docs/05-rezultati.md](docs/05-rezultati.md) | **Rezultati, zaključci, ograničenja i odgovori na istraživačka pitanja** |

UML dijagrami su u [docs/uml/](docs/uml/). Dijagram toka obrade se **generiše iz koda**,
pa ne može da se raziđe sa implementacijom.

---

## Glavni rezultat

Test skup od 240 zahteva koje nijedan sistem nije video tokom podešavanja:

| | A — rule-based | B — direktan LLM | C — agentski |
|---|---|---|---|
| Kategorija | 0.988 | 0.887 | **1.000** |
| Prioritet | 0.787 | 0.283 | **0.933** |
| Služba | 0.804 | 0.346 | **0.971** |
| **Tačna odluka** | 0.654 | 0.133 | **0.908** |
| Vreme po zahtevu (medijana) | 846 ms | 5376 ms | 4364 ms |
| Cena po zahtevu | $0 | $0.000738 | $0.000593 |

Sistemi B i C **izdvajaju podatke podjednako dobro** (micro 0.884 naspram 0.853) i dele
doslovno isti prompt za izdvajanje. Razlika na odlukama — 0.133 naspram 0.908 — pripisiva je
isključivo determinističkom sloju: alatima, poslovnim pravilima i validaciji.

Generičnost je izmerena, ne tvrđena: prenos na drugi domen (IT podrška) zahtevao je
**0 izmenjenih linija** u sloju obrade zahteva i 247 linija YAML konfiguracije.

Detalji, intervali poverenja, ograničenja i tehno-ekonomska analiza: [docs/05-rezultati.md](docs/05-rezultati.md).

---

## Pokretanje

### Preduslovi

Anaconda (ili Miniconda). Projekat koristi izdvojeno conda okruženje `master-rad` sa
Python 3.12 — namerno **ne** `base`, da instalacije ne bi uticale na ostale projekte.

### Prvo podešavanje

```bash
conda create -n master-rad python=3.12 -y
conda activate master-rad
pip install -e ".[dev]"
```

### API ključ

```bash
copy .env.example .env
```

Zatim u `.env` upisati OpenAI ključ. Fajl `.env` je u `.gitignore` i nikada ne odlazi u
repozitorijum. Ključ se nigde ne ispisuje u logovima.

### Testovi

```bash
pytest
```

LLM testovi su odvojeni jer koštaju novac i nisu deterministički — podrazumevano se **ne**
pokreću. Za njih:

```bash
pytest -m live
```

### Demonstracija uživo

```bash
streamlit run app.py
```

Prikazuje odluku i, što je važnije, **zašto** je doneta: koje je pravilo pobedilo,
šta su alati vratili, od čega je sastavljen skor pouzdanosti i zbog čega zahtev ide
čoveku. Radi na oba domena i sa sva tri sistema. Sistem A ne traži API ključ.

Aplikacija ima četiri stranice:

- **Obrada zahteva** — obrada uživo. Padajući meni **„Primeri"** nudi gotove zahteve za oba
  domena; podrazumevano se pokreću sva tri sistema jedan pored drugog, a ispod su detalji za
  svaki, poređani redom kojim sistem radi: *pročitano iz teksta → nađeno u tabelama → odluka
  (koje pravilo i zašto) → skor (komponente × težine) → provere → trag izvršenja*.
- **Primeri iz test skupa** — sačuvani izlazi prijavljenog prolaza za svih 240 zahteva, uz
  unapred poznat tačan odgovor. Ne poziva model, pa radi i bez mreže.
- **Rezultati eksperimenta** — brojevi iz rada, čitani direktno iz `results/`.
- **Kako sistem radi** — tok obrade, tri sistema, podešavanje domena i rečnik pojmova.

Uz svaki prikazan podatak postoji objašnjenje: šta prikazuje, odakle dolazi i kako je
izračunat. Sistem A radi bez ključa i bez poziva modela — dobar prvi test da se vidi da
aplikacija uopšte radi.

### Ponavljanje eksperimenta

Redosled je bitan: referentni podaci, pa specifikacije, pa tekstovi, pa obrada.

```bash
python scripts/generate_reference_data.py --seed 42
```

```bash
python scripts/generate_dataset.py --profile config/datasets/industrial_procurement_v1.yaml
```

```bash
python scripts/render_dataset.py --specs data/synthetic/procurement_specs_v1.0.0.jsonl
```

```bash
python scripts/run_experiment.py --dataset data/synthetic/procurement_v1.0.0.jsonl --systems rule_based,direct_llm,agentic --split test --concurrency 6
```

```bash
python scripts/techno_economic.py --system agentic --domain industrial_procurement --run 20260811-193540
```

`--run` je obavezan kada na istom domenu postoje pokretanja sa različitim modelima:
isti sistem sa jeftinijim modelom daje šest puta manju cenu, pa se trošak ne sme
birati automatski.

```bash
python scripts/make_figures.py
```

Koraci koji zovu jezički model (`render_dataset.py` i sistemi B i C) traže `.env` sa
ključem. Ostali rade bez njega. Ceo prolaz košta oko **0.5 USD**.

Metrike se mogu preračunati bez ijednog novog poziva modela — korisno kada se promeni
način merenja:

```bash
python scripts/recompute_metrics.py
```

---

## Struktura

```
config/domains/     domenske konfiguracije (YAML) - ovde živi sva domenska logika
config/datasets/    profili generisanja skupova po domenu
config/prompts/     verzionisani promptovi
config/economics.yaml   pretpostavke tehno-ekonomske analize, svaka sa izvorom
data/reference/     sintetički referentni podaci ("mock ERP"): katalog, zalihe, oprema
data/synthetic/     generisani dataset zahteva sa ground-truth oznakama
src/reqproc/        jezgro sistema - domenski nezavisno
scripts/            generisanje dataseta, pokretanje eksperimenata, figure, analize
app.py              Streamlit prikaz za demonstraciju (nije deo eksperimenta)
aplikacija/         stranice i objašnjenja Streamlit prikaza
tests/              unit testovi determinističkih komponenti
docs/               specifikacija, arhitektura, eksperimentalni dizajn, UML
results/runs/       rezultati eksperimenata (verzionišu se - dokaz za rad)
results/figures/    figure f1-f10, generisane iz zapisanih rezultata
```

**Pravilo:** u `src/` ne sme postojati nijedan domenski pojam (`spare_part`, `nabavka`, …).
Postoji test koji to proverava.

---

## Zavisnosti i opravdanje

Svaki paket mora imati razlog postojanja. Bez toga se ne dodaje.

| Paket | Zašto je potreban | Alternativa i zašto nije izabrana |
|-------|-------------------|-----------------------------------|
| `pydantic` | Validacija strukturiranog izlaza LLM-a i svih internih modela. Šema za ekstrakciju se generiše dinamički iz domenske konfiguracije. | `dataclasses` + ručna validacija — više koda, bez JSON Schema izvoza koji traži OpenAI structured output |
| `pyyaml` | Učitavanje domenske konfiguracije | JSON — čitljiviji je YAML, a konfiguraciju čita čovek |
| `python-dotenv` | Učitavanje API ključa iz `.env` bez upisivanja u kod | Ručno čitanje env varijabli — radi, ali `.env` je standard i olakšava reproduktivnost |
| `openai` | Zvanični SDK provajdera; native structured outputs | HTTP pozivi ručno — nepotreban rad |
| `langgraph` | Orkestracija workflow-a u Sistemu C: uslovno grananje, stanje, `interrupt()` za human-in-the-loop, i generisanje dijagrama toka **iz koda** | Čist Python orkestrator — postoji kao `SimpleRunner` rezerva; vidi [docs/02, sekcija 4](docs/02-arhitektura.md) |
| `rapidfuzz` | Fuzzy poređenje ekstrahovanog naziva artikla sa katalogom (zahtevi sadrže tipfelere) | `difflib` iz stdlib — znatno sporiji; embedding pretraga — dodaje model i trošak bez potrebe za katalog od 211 stavki |
| `pandas` | Rad sa datasetom i rezultatima eksperimenata | Čist Python — nepraktično za agregacije i izveštaje |
| `scikit-learn` | Metrike klasifikacije: precision, recall, F1, macro/weighted, confusion matrix | Ručna implementacija — rizik od greške u metrici koja nosi zaključke rada |
| `scipy` | Bootstrap intervali poverenja i test značajnosti (McNemar) | `statsmodels` — veća zavisnost za jednu funkciju |
| `matplotlib` | Figure za rad | `seaborn`/`plotly` — dodatna zavisnost bez potrebe |
| `pytest` | Testovi, uz marker za odvajanje LLM testova | `unittest` — više boilerplate-a, slabije markiranje |
| `streamlit` | *(opciono)* prikaz za demonstraciju na odbrani; nije deo eksperimenta | bez prikaza — sve ostalo su tabele, ništa se ne može pokazati uživo |

Nije korišćeno i **neće** biti bez konkretnog razloga: baza podataka, vektorska baza,
message broker, kontejnerizacija, web framework, async orkestracija.

---

## Napomena o korišćenju AI alata

Pri izradi ovog projekta korišćen je asistent zasnovan na velikom jezičkom modelu, kao **pomoćni alat** —
za pisanje i pregled programskog koda, dokumentacije i testova, i kao sagovornik pri
razmatranju arhitektonskih opcija.

Odluke o obimu rada, arhitekturi, domenskim pravilima, eksperimentalnom dizajnu i tumačenju
rezultata donosi autor rada i za njih odgovara. Alat nije autor ni koautor rada.

Istu napomenu treba uključiti i u sam tekst master rada, u skladu sa pravilima matične
ustanove o objavljivanju upotrebe AI alata.

## Reproduktivnost

Svako pokretanje eksperimenta upisuje `results/runs/<timestamp>/manifest.json` sa verzijom
dataseta, konfiguracije i prompta, imenom modela i parametrima, random seed-om, datumom i
git commit-om. LLM nije potpuno determinističan ni na `temperature=0`; varijansa se meri i
prijavljuje umesto da se prećuti.
