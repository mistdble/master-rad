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
| [docs/01-funkcionalna-specifikacija.md](docs/01-funkcionalna-specifikacija.md) | Šta sistem radi i šta ne radi, ulaz/izlaz, domenski model, confidence, kriterijumi uspeha |
| [docs/02-arhitektura.md](docs/02-arhitektura.md) | Komponente, tok obrade, Pydantic modeli, konfiguracioni model, UML plan |
| [docs/03-eksperimentalni-dizajn.md](docs/03-eksperimentalni-dizajn.md) | Metodologija sintetičkog dataseta, metrike, statistička obrada, tehno-ekonomska analiza |
| [docs/04-roadmap.md](docs/04-roadmap.md) | Obim rada, faze, procene, rizici, pravila razvoja |

## Status

Faza 0 (priprema okruženja) — završena. Sledeća: Faza 4 (Pydantic modeli i domenska konfiguracija).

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

---

## Struktura

```
config/domains/     domenske konfiguracije (YAML) - ovde živi sva domenska logika
config/prompts/     verzionisani promptovi
data/reference/     sintetički referentni podaci ("mock ERP"): katalog, zalihe, oprema
data/synthetic/     generisani dataset zahteva sa ground-truth oznakama
src/reqproc/        jezgro sistema - domenski nezavisno
scripts/            generisanje dataseta, pokretanje eksperimenata, figure
tests/              unit testovi determinističkih komponenti
docs/               specifikacija, arhitektura, eksperimentalni dizajn, UML
results/runs/       rezultati eksperimenata (verzionišu se - dokaz za rad)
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
| `rapidfuzz` | Fuzzy poređenje ekstrahovanog naziva artikla sa katalogom (zahtevi sadrže tipfelere) | `difflib` iz stdlib — znatno sporiji; embedding pretraga — dodaje model i trošak bez potrebe za katalog od ~150 stavki |
| `pandas` | Rad sa datasetom i rezultatima eksperimenata | Čist Python — nepraktično za agregacije i izveštaje |
| `scikit-learn` | Metrike klasifikacije: precision, recall, F1, macro/weighted, confusion matrix | Ručna implementacija — rizik od greške u metrici koja nosi zaključke rada |
| `scipy` | Bootstrap intervali poverenja i test značajnosti (McNemar) | `statsmodels` — veća zavisnost za jednu funkciju |
| `matplotlib` | Figure za rad | `seaborn`/`plotly` — dodatna zavisnost bez potrebe |
| `pytest` | Testovi, uz marker za odvajanje LLM testova | `unittest` — više boilerplate-a, slabije markiranje |

Nije korišćeno i **neće** biti bez konkretnog razloga: baza podataka, vektorska baza,
message broker, kontejnerizacija, web framework, async orkestracija.

---

## Napomena o korišćenju AI alata

Pri izradi ovog projekta korišćen je AI asistent (Claude, Anthropic) kao **pomoćni alat** —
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
