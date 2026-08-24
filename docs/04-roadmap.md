# 04 — Obim rada i roadmap

**Status:** sve faze završene · **Verzija:** 1.9.2 · **Datum:** 2026-08-11

---

## 1. Pojednostavljenja u odnosu na početni predlog

Sve niže navedeno je predlog smanjenja kompleksnosti uz obrazloženje. Ništa nije uklonjeno
iz onoga što nosi naučnu vrednost.

| # | Predlog iz zahteva | Predlog izmene | Obrazloženje |
|---|--------------------|----------------|--------------|
| S1 | `src/{core,domain,llm,tools,workflow,evaluation}/` | jedan paket `src/reqproc/` sa modulima; `llm/`, `tools/`, `systems/`, `evaluation/` kao podpaketi | Projekat od ~3000 linija ne treba šest top-level paketa. Važnije: `domain/` **kao kod** protivreči principu da domen živi u konfiguraciji. |
| S2 | Ekstrakcija i klasifikacija kao dva LLM poziva | jedan structured poziv; drugi samo ako kategorija ispadne van enuma | Duplo manji trošak i vreme, isti rezultat; conditional edge ostaje u grafu i u UML-u |
| S3 | Puni skup alata (5 funkcija) | 3 alata: `find_catalog_item`, `check_inventory`, `get_equipment_info` | `get_department` i `evaluate_priority_rules` nisu alati nego rule engine — pretvaranje pravila u „alat" bi bilo lažno demonstriranje tool callinga |
| S4 | Izražajan jezik pravila | mini-DSL: AND nad ravnim ključevima + `in`/`gte`/`lte`; bez OR, bez izraza, bez `eval` | ~60 linija koda, potpuno testabilno i objašnjivo na odbrani |
| S5 | Confidence kao broj | kompozitni skor sa razloženim komponentama + **eksperimentalna validacija** krivom | Zahtev §14 traži objašnjiv skor; validacija ga pretvara u rezultat rada |
| S6 | Fiksni Pydantic model izlaza sa poljima `item`, `quantity`… | `fields: dict` + **dinamički** generisana šema iz konfiguracije | Fiksna polja bi ubila generičnost. Jedina „napredna" konstrukcija u projektu, sa jasnim opravdanjem |
| S7 | Streamlit UI | ostaje poslednji, sa tvrdim budžetom od 1–2 dana | §23 |
| S8 | — (nije bilo u predlogu) | **dodat drugi domen** kao obavezan | Bez njega tvrdnja o generičnosti nije dokazana, a to je pola naslova rada |
| S9 | — | **dodata statistička obrada** (bootstrap CI, McNemar, varijansa ×3) | Bez toga poređenje tri sistema nema naučnu težinu |

---

## 2. Obavezno vs. opciono

### OBAVEZNO (bez ovoga rad nije potpun)

| Grupa | Stavke |
|-------|--------|
| Jezgro | Pydantic modeli · loader i validacija konfiguracije · rule engine · validator · confidence · logovanje |
| LLM | `LLMProvider` interfejs · jedna prava implementacija · `MockProvider` za testove · structured output sa retry-jem |
| Alati | 3 alata nad sintetičkim CSV referentnim podacima |
| Sistemi | A (rule-based) · B (direct LLM) · C (agentic workflow) — svi iza istog protokola |
| Podaci | generator dataset-a · 300 primera primarnog domena · ručna verifikacija poduzorka · dokumentovana metodologija |
| Generičnost | drugi domen kroz konfiguraciju · test koji dokazuje da jezgro ne sadrži domenske pojmove |
| Evaluacija | jedinstveni evaluation framework · sve metrike iz §11 · CI · uparени test značajnosti |
| Efikasnost | vreme, tokeni, cena, review rate |
| TEA | tri scenarija + sensitivity + break-even |
| Kvalitet | unit testovi determinističkih modula · odvojeni live LLM testovi |
| Dokumentacija | 4 UML dijagrama usklađena sa kodom · README · manifest reproduktivnosti |

### OPCIONO (po prioritetu; radi se samo ako ostane vremena)

| Prio | Stavka | Vrednost / cena |
|------|--------|-----------------|
| 1 | Risk–coverage validacija confidence-a | vrlo visoka / ~40 linija — *praktično bi trebalo tretirati kao obavezno* |
| 2 | Adversarijalni prompt-injection skup (izveden kao 15 parova) | visoka / pola dana |
| 3 | Varijansa ×3 na poduzorku | visoka / cena API poziva |
| 4 | Poređenje dva modela (mali vs veliki) na istom skupu | visoka / samo cena poziva |
| 5 | Streamlit UI | srednja (demonstracija na odbrani) / 1–2 dana |
| 6 | Drugi LLM provajder (npr. lokalni model) | srednja / 1 dan + rizik |
| 7 | Embedding-based catalog matching kao alternativa fuzzy | niska / dodaje zavisnost |
| 8 | Ablation po komponentama sistema C (bez alata, bez pravila…) | visoka ali skupa / 1–2 dana |

### NE RADI SE

Kubernetes · mikroservisi · message broker · baza podataka · cloud · autentifikacija ·
kompleksan frontend · više autonomnih agenata · RAG/vektorska baza · fine-tuning ·
async orkestracija · plugin sistem za domene.

---

## 3. Roadmap

Procene su u radnim danima za jednu osobu sa delimičnim angažovanjem. Svaka faza ima
**izlazni kriterijum** — bez njega se ne prelazi na sledeću.

| Faza | Sadržaj | Dana | Izlazni kriterijum |
|------|---------|------|--------------------|
| **1–3** ✅ | Specifikacija, arhitektura, plan UML-a | — | Dokumenti 01–04 usvojeni; odgovoreno na O1–O4 |
| **0** ✅ | Priprema okruženja: conda okruženje `master-rad` (Python 3.12.13), `pyproject.toml`, `git init`, `.gitignore`, `.env.example`, README | 0.5 | ✅ `pytest` prolazi (2/2); repo inicijalizovan; LangGraph 1.2.10, Pydantic 2.13.4, OpenAI SDK 2.53.0 |
| **4** ✅ | Pydantic modeli · `DomainConfig` + loader + validacija · **kompletna YAML konfiguracija primarnog domena** · rule engine · validator · testovi | 3 | ✅ 70/70 testova prolazi; konfiguracija se učitava i validira; test domenske nezavisnosti aktivan |
| **5a** ✅ | Referentni podaci (katalog 211 stavki, zalihe 203, oprema 25) · generički mehanizam alata · testovi | 1.5 | ✅ `scripts/generate_reference_data.py` reproduktivan sa seed-om; 93/93 testa prolazi |
| **5b** ✅ | Generator specifikacija (koraci 1, 2, 4) · LLM realizacija teksta (korak 3) · 300 primera · ručna verifikacija poduzorka | 3 | ✅ `data/synthetic/procurement_v1.0.0.jsonl` + manifest; raspodela oznaka odgovara planu iz 03 |
| **6** ✅ | System A (rule-based baseline) + alati + confidence za A | 2 | ✅ A obrađuje ceo skup i vraća validan `ProcessingResult`; koristi isti deterministički sloj kao C |
| **7** ✅ | `LLMProvider` + OpenAI implementacija + `MockProvider` · dinamička šema · extraction prompt v1 · System B | 3 | ✅ B obrađuje skup; retry i greške pokriveni testovima sa mock-om |
| **8** ✅ | Čvorovi (`nodes.py`) · LangGraph graf · alati u toku · HITL gate · System C | 4–5 | ✅ 8 čvorova; graf se renderuje u Mermaid (`docs/uml/activity-sistem-c.mmd`); `SimpleRunner` daje isti rezultat |
| **9** ✅ | Evaluation framework: runner, metrike, CI, testovi značajnosti, izveštaj | 3 | ✅ metrike, bootstrap CI, McNemar, risk–coverage; preračun bez poziva modela |
| **10** ✅ | Zamrzavanje, glavni eksperiment, varijansa, drugi domen | 2 | ✅ dva prolaza kroz test skup (varijansa ≤ 0.025), dva domena |
| **11** ✅ | Tehno-ekonomska analiza + mikro-eksperiment ručne obrade + sensitivity | 2 | ✅ 38.2 s izmereno, ušteda 85%, prelomna tačka 5.7 s |
| **12** ✅ | Figure · UML · README · dokumentacija rezultata | 4–5 | ✅ 10 figura iz rezultata, 4 UML dijagrama, [docs/05](05-rezultati.md) |
| **13** ✅ | *(opciono)* Streamlit | 1–2 | ✅ `app.py` — oba domena, sva tri sistema, obrazloženje odluke; 6 testova |

**Opciona lista je završena:** adversarijalni skup (15 parova), poređenje dva modela, ablacija determinističkog sloja i Streamlit prikaz. Rezultati svega toga su u [docs/05](05-rezultati.md).

**Ukupno obavezno:** ~28–31 radni dan. Sa opcionim stavkama 1–4: ~33–36.

### Kritični put i rizici

| Rizik | Verovatnoća | Ublažavanje |
|-------|-------------|-------------|
| Faza 5 se otegne (dataset je uvek duži nego što se planira) | visoka | Prvo napraviti 50 primera i pustiti ih kroz System A da se validira format, pa tek onda 300 |
| Prompt engineering iteracije bez kraja | visoka | Tvrdo pravilo: podešavanje samo na dev skupu, max 5 iteracija, evidentirano |
| LangGraph API problemi | srednja | `SimpleRunner` kao rezerva od prvog dana Faze 8 |
| Trošak API-ja | niska | Procena: ~2 800 poziva ≈ 3.8M ulaznih + 0.9M izlaznih tokena. Sa `gpt-5-mini` ≈ **$2.8**, sa `gpt-5-nano` ≈ **$0.6** (cene od 2026-08-11). Sa rezervom za greške i ponovna pokretanja: budžet **$10**, sa tvrdim limitom potrošnje na nalogu. |
| Nedostatak vremena za Fazu 12 | srednja | Dokumentacija se piše paralelno, ne na kraju; ovi dokumenti su početak |

---

## 4. Pravila koja važe tokom celog razvoja

1. **Ne menjati arhitekturu bez pisanog obrazloženja.** Izmena ide kroz: problem → posledice
   → predlog → šta sve treba ažurirati (kod, konfiguracija, dataset, UML, dokumentacija,
   evaluacija). Zaseban changelog odluka nije vođen — obrazloženja su završila u
   docstring-ovima modula i u porukama commit-a, a te dve lokacije su bliže kodu
   nego zaseban fajl koji bi zaostajao. Odstupanje se navodi da pravilo ne bi
   izgledalo sprovedeno na način na koji nije.
2. **Nikad ne izmišljati rezultate.** Nijedan broj u radu ne sme postojati pre nego što ga
   proizvede izvršen kod. Negativan rezultat se prijavljuje i analizira.
3. **Ne menjati ground truth zbog lošeg rezultata.** Ako se nađe greška u oznaci, ispravlja
   se, dokumentuje u changelog-u dataset-a, i **svi** sistemi se pokreću ponovo.
4. **Domenske pojmove držati van `src/`.** Test to proverava automatski.
5. **Svaka nova zavisnost mora imati zapisano opravdanje** u README-u.
