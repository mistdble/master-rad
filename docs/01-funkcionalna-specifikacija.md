# 01 — Funkcionalna specifikacija

**Status:** predlog (Faza 1) · **Verzija:** 0.1 · **Datum:** 2026-08-11

> Ovaj dokument definiše ŠTA sistem radi. Arhitektura (KAKO) je u
> [02-arhitektura.md](02-arhitektura.md), evaluacija u [03-eksperimentalni-dizajn.md](03-eksperimentalni-dizajn.md),
> plan rada u [04-roadmap.md](04-roadmap.md).

---

## 1. Predmet i cilj

Sistem prima **slobodno napisan tekstualni zahtev** i proizvodi **strukturirani, validirani,
objašnjiv rezultat obrade** koji se može proslediti nadležnoj službi ili čoveku na proveru.

Jezgro sistema je domenski nezavisno. Sve što je specifično za konkretnu vrstu zahteva
(kategorije, prioriteti, polja, pravila, službe) nalazi se u **YAML konfiguraciji**, ne u kodu.

Demonstracioni domen: **nabavka materijala, potrošnog materijala i rezervnih delova u
industrijskom sistemu**.

### 1.1 Naučni doprinos (šta se zapravo dokazuje)

Rad ima tri proverljive tvrdnje. Svaka mora biti podržana merenjem, ne opisom:

| # | Tvrdnja | Kako se dokazuje |
|---|---------|------------------|
| T1 | Agentski workflow sa determinističkim slojem daje bolji i pouzdaniji rezultat od direktnog LLM poziva i od rule-based baseline-a | Poređenje A/B/C na istom test skupu, uparени testovi značajnosti |
| T2 | Sistem je generičan — promena domena ne zahteva izmenu jezgra | Drugi domen implementiran **isključivo** kroz konfiguraciju; meri se broj izmenjenih linija jezgra (cilj: 0) |
| T3 | Automatizacija je tehno-ekonomski opravdana pod jasno navedenim pretpostavkama | Merena efikasnost + analiza scenarija sa sensitivity analizom |

**Napomena o T2:** ovo je najranjivija tvrdnja rada. Ako se demonstrira samo jedan domen,
generičnost ostaje neproverena tvrdnja. Zato je drugi (minimalni) domen preporučen kao
obavezan deo, a ne kao opcija. Detalji: [04-roadmap.md](04-roadmap.md), sekcija MUST/OPTIONAL.

---

## 2. Šta sistem radi (in scope)

| ID | Funkcionalnost |
|----|----------------|
| F1 | Prijem slobodnog teksta zahteva (CLI, batch fajl, opciono Streamlit) |
| F2 | Ekstrakcija strukturiranih polja definisanih u domenskoj konfiguraciji, sa citatom-dokazom iz teksta |
| F3 | Klasifikacija zahteva u jednu od dozvoljenih kategorija domena |
| F4 | Provera kompletnosti (obavezna i uslovno obavezna polja) |
| F5 | Obogaćivanje podataka pozivom lokalnih alata (katalog, zalihe, kritičnost opreme) |
| F6 | Deterministička primena domenskih pravila prioriteta |
| F7 | Deterministička primena pravila rutiranja na nadležnu službu |
| F8 | Predlog sledeće akcije (šablon iz konfiguracije, opciono LLM formulacija) |
| F9 | Generisanje zahteva za dopunu kada nedostaju podaci (lista polja + formulisana poruka) |
| F10 | Izračunavanje **objašnjivog** confidence skora i odluka o ljudskoj proveri |
| F11 | Detekcija i kontrolisano rukovanje greškama: nevalidan structured output, nepoznata kategorija, konflikt pravila, otkaz API-ja, timeout, sumnja na prompt injection |
| F12 | Strukturirano logovanje svakog koraka (JSONL) za evaluaciju i debugging |
| F13 | Batch obrada dataset-a i izračunavanje metrika za sva tri sistema |
| F14 | Učitavanje i **validacija** domenske konfiguracije pri startu |

## 3. Šta sistem NE radi (out of scope)

| Isključeno | Obrazloženje |
|------------|--------------|
| Integracija sa realnim ERP/SAP sistemom | Nema pristupa; simulira se mock alatima nad sintetičkim CSV-om |
| Realno naručivanje, slanje mejlova, kreiranje porudžbenica | Sistem daje **predlog**, ne izvršava poslovnu transakciju |
| Autentifikacija, autorizacija, korisnički nalozi | Nije predmet rada |
| Baza podataka, message broker, mikroservisi, kontejnerizacija | Neopravdana kompleksnost za prototip |
| Fine-tuning ili treniranje modela | Rad se bavi primenom postojećih LLM-ova (zero/few-shot) |
| RAG / vektorska baza | Katalog ima ~100–200 stavki; fuzzy string matching je dovoljan i objašnjiv |
| Više autonomnih agenata koji pregovaraju | Eksplicitno isključeno zahtevima; koristi se kontrolisani workflow |
| Produkciona web aplikacija | UI je opcioni demonstrator (Streamlit), ne cilj rada |
| Obrada priloga, slika, PDF-ova | Ulaz je isključivo tekst |

---

## 4. Ulaz i izlaz

### 4.1 Ulaz

```
RequestInput:
  request_id : str        # deterministički generisan (hash teksta + izvor) ili iz dataset-a
  text       : str        # slobodan tekst, 1–4000 karaktera
  language   : str|None   # 'sr' | 'en'; ako je None, uzima se iz konfiguracije domena
  received_at: datetime
  source     : str        # 'manual' | 'dataset' | 'ui'
  metadata   : dict       # slobodna polja (npr. pošiljalac) — ne koristi se u odlučivanju
```

Ograničenja: tekst duži od `max_input_chars` (konfigurabilno, podrazumevano 4000) se odbija
sa `ValidationIssue(INPUT_TOO_LONG)`, ne skraćuje se tiho.

### 4.2 Izlaz

Svi sistemi (A, B, C) vraćaju **isti tip** `ProcessingResult`. To je centralna arhitektonska
odluka: bez zajedničkog izlaznog ugovora poređenje tri sistema nije validno.

Primer serijalizovanog izlaza za demonstracioni domen:

```json
{
  "request_id": "req_0142",
  "system": "agentic",
  "domain": "industrial_procurement",
  "domain_version": "1.0.0",

  "extraction": {
    "fields": {
      "item": "ležaj SKF 6205",
      "quantity": 6,
      "unit": "kom",
      "equipment": "P-101",
      "urgency_text": "urgent",
      "needed_by": null
    },
    "evidence": {
      "item": "6 SKF 6205 ležajeva",
      "equipment": "za pumpu P-101",
      "urgency_text": "što pre"
    }
  },

  "enrichment": {
    "catalog_id": "BRG-6205-SKF",
    "catalog_match_score": 0.94,
    "stock_on_hand": 1,
    "stock_min_level": 4,
    "equipment_criticality": "critical"
  },

  "classification": { "category": "spare_part", "source": "llm", "rationale": "..." },
  "priority":       { "priority": "critical", "source": "rule", "matched_rule_id": "PR-01" },
  "routing":        { "department": "procurement", "source": "rule", "matched_rule_id": "RT-03" },

  "validation": {
    "is_complete": true,
    "missing_fields": [],
    "issues": []
  },

  "next_action": "Pokrenuti hitnu nabavku 6 kom BRG-6205-SKF; zaliha (1) je ispod minimuma (4).",
  "clarification_request": null,

  "confidence": {
    "score": 0.88,
    "components": { "required_fields_present": 1.0, "catalog_match": 0.94,
                    "schema_valid_first_try": 1.0, "no_rule_conflict": 1.0,
                    "llm_self_report": 0.8 }
  },
  "requires_human_review": false,
  "review_reasons": [],

  "trace": {
    "model": "…", "prompt_version": "extraction_v1",
    "steps": [{ "node": "extract", "ms": 1840 }, …],
    "tool_calls": [{ "tool": "check_inventory", "ok": true, "ms": 2 }],
    "tokens": { "input": 812, "output": 190 },
    "retries": 0, "errors": []
  }
}
```

**Napomena:** ovo je predlog strukture. Konačna verzija se fiksira u Fazi 4 i posle toga se
menja samo uz istovremeno ažuriranje dataset-a, evaluacije, UML-a i dokumentacije (pravilo §28).

---

## 5. Domenski model (generički pojmovi jezgra)

Jezgro poznaje **samo** ove pojmove. Nijedan ne sme sadržati reč „nabavka", „ležaj" ili
bilo koji drugi domenski pojam:

| Pojam | Značenje u jezgru |
|-------|-------------------|
| **Request** | Tekstualni ulaz + metapodaci |
| **Field** | Imenovani podatak koji se ekstrahuje; tip, obaveznost, uslovna obaveznost |
| **Category** | Element konačnog skupa definisanog u konfiguraciji |
| **Priority** | Element **uređenog** konačnog skupa (redosled nosi značenje težine) |
| **Department** | Odredište rutiranja |
| **Rule** | `(uslov) → (vrednost)` sa identifikatorom; koristi se za prioritet, rutiranje i eskalaciju |
| **Tool** | Deterministička funkcija nad referentnim podacima; ima ime, šemu argumenata i rezultat |
| **Validation Issue** | Kodirani nalaz sa težinom (`info`/`warning`/`error`) |
| **Confidence** | Kompozitni skor sa razloženim komponentama |
| **Review Decision** | Da li i zašto slučaj ide čoveku |
| **Trace** | Zapis izvršenja: model, verzije, vremena, tokeni, alati, greške |

---

## 6. Confidence i human-in-the-loop

Zahtev §14 traži da confidence ne bude proizvoljan. Predlog: **kompozitni deterministički
skor**, čije su komponente i težine deklarisane u domenskoj konfiguraciji.

```
score = Σ wᵢ · cᵢ ,   Σ wᵢ = 1
```

| Komponenta | Kako se dobija | Zašto |
|------------|----------------|-------|
| `required_fields_present` | udeo obaveznih polja sa ne-null vrednošću | direktno merljivo, bez LLM-a |
| `reference_match` | normalizovan rapidfuzz skor stavke prema referentnim podacima | meri da li je artikal prepoznatljiv |
| `schema_valid_first_try` | 1 ako je structured output prošao iz prvog pokušaja, 0.5 posle retry-ja | signal nestabilnosti modela |
| `no_rule_conflict` | 0 ako je više pravila dalo različit ishod | signal domenske dvosmislenosti |
| `llm_self_report` | model prijavljuje sopstvenu sigurnost po polju | **eksplicitno označeno kao najslabija komponenta**, najmanja težina |

Odluka: `requires_human_review = (score < τ) OR (bilo koji hard trigger)`.

Hard trigger-i (nezavisni od skora): nedostaje obavezno polje · nepoznata kategorija ·
konflikt pravila · neuspela shema posle svih retry-ja · otkaz alata ·
sumnja na prompt injection · vrednost iznad praga definisanog u konfiguraciji.

**Skor se ne uzima zdravo za gotovo — on se validira eksperimentalno** risk–coverage
krivom (vidi [03-eksperimentalni-dizajn.md](03-eksperimentalni-dizajn.md), sekcija 6). Ako
tačnost automatski obrađenih zahteva ne raste sa porastom praga τ, skor nema vrednost i to
se pošteno prijavljuje kao negativan rezultat.

*Alternativa koja se razmatra:* `logprobs` iz OpenAI API-ja za token kategorije daje pravu
verovatnoću modela. Zadržava se kao opciona dodatna komponenta, ali ne kao primarna — nije
dostupna kod svih provajdera i ne pokriva ekstrakciju polja.

---

## 7. Nefunkcionalni zahtevi

| ID | Zahtev | Kriterijum |
|----|--------|-----------|
| N1 | Reproduktivnost | Svako pokretanje upisuje manifest: verzija dataset-a, konfiguracije, prompta, model, parametri, seed, datum, git commit |
| N2 | Determinizam gde je moguć | Sistem A i sav deterministički sloj su 100% determinstični; LLM delovi rade na `temperature=0` uz eksplicitnu napomenu da to **ne garantuje** determinizam — meri se varijansa (N=3 na poduzorku) |
| N3 | Zamenljivost modela | Sav LLM pristup ide kroz jedan interfejs; nijedan modul osim `llm/*` ne uvozi SDK provajdera |
| N4 | Bezbednost tajni | Ključevi samo iz env varijabli; `.env` u `.gitignore`; `.env.example` u repou; logovi nikad ne sadrže ključeve |
| N5 | Otpornost | Retry sa ograničenjem (max 2) na nevalidan structured output i na mrežne greške; timeout po pozivu; svaki neuspeh degradira u human review, nikad u tihu grešku |
| N6 | Testabilnost | Deterministički moduli pokriveni unit testovima bez mreže; LLM testovi odvojeni marker-om i isključeni iz podrazumevanog pokretanja |
| N7 | Objašnjivost | Svaka odluka nosi izvor (`rule`/`llm`/`default`) i, gde postoji, `matched_rule_id` |
| N8 | Performanse | Nema tvrdog SLA; vreme obrade se **meri** i prijavljuje, ne optimizuje |

---

## 8. Kriterijumi uspeha rada

Rad se smatra uspešnim ako je ispunjeno sledeće — **bez obzira na to koji sistem pobedi**:

1. Sva tri sistema izvršena nad identičnim test skupom, rezultati zapisani i reproduktivni.
2. Metrike izračunate po svim ciljevima iz §11 zahteva, sa intervalima poverenja.
3. Drugi domen radi bez izmene jezgra (izmereno).
4. Human-review mehanizam je opisan, izračunljiv i **eksperimentalno ocenjen**.
5. Tehno-ekonomska analiza sa jasno označenim pretpostavkama i sensitivity analizom.
6. UML dijagrami odgovaraju stvarnom kodu.
7. Autor može da objasni svaku komponentu i svaku brojku.

Ne postoji prag tipa „tačnost mora biti >90%". Negativan ili neočekivan rezultat, ispravno
analiziran, je validan ishod master rada.

---

## 9. Donete odluke

| # | Pitanje | Odluka | Datum |
|---|---------|--------|-------|
| O1 | Jezik zahteva u dataset-u | **Srpski** za tekst zahteva; enum vrednosti i ključevi polja na engleskom (`spare_part`, `quantity`) | 2026-08-11 |
| O2 | LLM provajder i model | **OpenAI**; `gpt-5-mini` kao primarni, `gpt-5-nano` kao jeftinija varijanta za poređenje modela | 2026-08-11 |
| O3 | Drugi domen za dokaz generičnosti | **IT support / prijava kvara**, ~80 primera, isključivo kroz YAML. Potvrda odluke najkasnije na kraju Faze 9 | 2026-08-11 |
| O4 | Orkestracija sistema C | **LangGraph** sa čvorovima kao čistim funkcijama + `SimpleRunner` kao rezerva (vidi [02, sekcija 4](02-arhitektura.md)) | 2026-08-11 |

Posledica O1 za implementaciju: promptovi su na engleskom (stabilnije ponašanje modela), ali
eksplicitno navode da je ulazni tekst na srpskom i da vrednosti polja treba prepisati iz
teksta bez prevođenja. Normalizacija poređenja stringova mora podržati ćirilicu, latinicu i
dijakritike (č/ć/š/ž/đ), jer ekstrahovani naziv artikla poredimo sa katalogom.
