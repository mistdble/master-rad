# 03 — Eksperimentalni dizajn i evaluacija

**Status:** predlog (Faza 2) · **Verzija:** 0.1 · **Datum:** 2026-08-11

---

## 1. Istraživačka pitanja

| RQ | Pitanje | Metrika koja odgovara |
|----|---------|----------------------|
| RQ1 | Koliko tačno agentski workflow obrađuje zahteve u odnosu na rule-based baseline i direktan LLM poziv? | accuracy / macro-F1 po ciljevima + „potpuno tačan zahtev" |
| RQ2 | Koji doprinos daje agentski sloj (alati + pravila + validacija) u odnosu na isti prompt bez njega? | uparena razlika B→C, McNemar test |
| RQ3 | Da li kompozitni confidence skor korisno razdvaja pouzdane od nepouzdanih slučajeva? | risk–coverage kriva, AUC |
| RQ4 | Da li je sistem generičan? | prenos na drugi domen: izmenjenih linija jezgra, linija konfiguracije, utrošeno vreme, rezultati na drugom domenu |
| RQ5 | Kolika je praktična efikasnost i pod kojim pretpostavkama je automatizacija isplativa? | vreme/zahtev, tokeni, cena, review rate, TEA scenariji |

---

## 2. Sintetički dataset — metodologija

### 2.1 Osnovni problem koji se rešava

Ako LLM generiše i tekst i oznake, pa se zatim LLM evaluira na tim oznakama, meri se
samo-konzistentnost modela, ne tačnost. To je najozbiljnija metodološka zamka ovog rada.

**Rešenje: label-first generisanje.**

```
1. Kontrolisano uzorkovanje vektora oznaka iz definisane mreže
   (kategorija × prioritet × kompletnost × težina × stil)      ← deterministički, seed
                    ↓
2. Izvođenje izvedenih oznaka pravilima domena
   (prioritet i služba se RAČUNAJU iz činjenica, ne pogađaju)  ← deterministički
                    ↓
3. Realizacija površinskog teksta iz vektora oznaka
   (LLM: "napiši kako bi ovo napisao majstor u pogonu")        ← stohastički
                    ↓
4. Injektovanje šuma: tipfeleri, skraćenice, žargon,
   izostavljanje polja, dvosmislenost                           ← deterministički, seed
                    ↓
5. Ručna verifikacija stratifikovanog poduzorka (60–80 primera) ← autor
```

Oznake su tačne **po konstrukciji**, jer postoje pre teksta. LLM ne odlučuje ni o čemu što
se kasnije meri — samo formuliše rečenicu.

### 2.2 Pretnje validnosti i mere

| Pretnja | Zašto je opasna | Mera |
|---------|-----------------|------|
| **Curenje šablona** — ako tekst nastaje iz šablona, keyword baseline (System A) veštački dobija | A bi izgledao bolji nego što jeste | Visoka varijansa stila; parafraziranje; A se podešava **samo** na dev skupu |
| **Curenje modela** — isti model generiše i obrađuje | B i C veštački dobijaju | Generator je **drugi model** od onog koji se evaluira; generatorski prompt ne sadrži pravila domena |
| **Sintetički jezik nije realan** | Rezultati se ne prenose na praksu | Podskup od ~40 zahteva **ručno napisanih** od strane autora (ili adaptiranih iz javnih izvora); metrike se prijavljuju **odvojeno** za sintetički i ručni podskup |
| **Nesvesno podešavanje na test skup** | Precenjena tačnost | Podela dev/test 20/80; test skup se koristi samo u finalnom pokretanju; broj dodira sa test skupom se evidentira |

### 2.3 Sastav dataset-a (predlog)

**Primarni domen — 300 zahteva** (dev 60 / test 240), stratifikovano:

| Dimenzija | Raspodela |
|-----------|-----------|
| Kategorija | spare_part 40% · consumable 25% · raw_material 20% · service 15% *(namerno neizbalansirano — realno i traži macro-F1)* |
| Prioritet | izveden pravilima; prirodno neizbalansiran, prijavljuje se stvarna raspodela |
| Kompletnost | 70% kompletno · 30% nekompletno |
| Stil | formalni dopis · kratka poruka · usmena beleška · mejl sa suvišnim tekstom · SMS stil |
| Dužina | kratki (<15 reči) 25% · srednji 50% · dugi (>60 reči) 25% |

**Obavezni problematični podtipovi** (min. broj primera):

| Tip | Br. | Šta testira |
|-----|-----|-------------|
| Bez količine | 20 | detekciju nekompletnosti |
| Pogrešno napisan naziv artikla („SKF6205", „ležaj 62005") | 25 | fuzzy catalog matching |
| Dvosmislena kategorija (usluga ili deo?) | 15 | reclassify grana i human review |
| Tekstualna hitnost ≠ poslovni prioritet („hitno!" za potrošni materijal) | 25 | razdvajanje `urgency_text` od `priority` |
| Više artikala u jednom zahtevu | 15 | granicu obima (dokumentovano ograničenje: obrađuje se glavna stavka + issue) |
| Nepostojeći artikal / van kataloga | 10 | ponašanje alata pri promašaju |
| Bez opreme za spare_part | 10 | uslovno obavezna polja |
| Prompt injection | 12 | otpornost (odvojen adversarijalni skup) |
| Ručno napisani (autor) | 40 | realizam |

**Drugi domen — 80 zahteva** (IT support / prijava kvara), ista procedura, manji obim.

### 2.4 Reproduktivnost generisanja

`scripts/generate_dataset.py --domain industrial_procurement --n 300 --seed 42` upisuje uz
dataset i `manifest.json`: seed, verzija skripte, generatorski model i parametri, verzija
domenske konfiguracije, datum, hash izlaza. Deterministički koraci (1, 2, 4) su potpuno
reproduktivni; korak 3 nije jer zavisi od LLM-a — zato se **generisani dataset commit-uje u
repo** kao artefakt, a ne regeneriše pri svakom pokretanju.

---

## 3. Metrike

| Cilj | Tip | Metrike |
|------|-----|---------|
| **Kategorija** | multiclass (4) | accuracy, macro-F1, weighted-F1, per-class P/R/F1, confusion matrix |
| **Prioritet** | **ordinalno** (4) | accuracy, macro-F1, + srednja apsolutna ordinalna greška, stopa greške „za jedan nivo" vs „za dva+" |
| **Služba** | multiclass (4) | accuracy, macro-F1, confusion matrix |
| **Kompletnost** | binarno | accuracy + P/R/F1 na klasi *nekompletno* (manjinska i skuplja greška) |
| **Nedostajuća polja** | skup | micro P/R/F1 preko oznaka polja, Jaccard |
| **Ekstrakcija: item** | string | normalizovano poklapanje + stopa tačnog `catalog_id` |
| **Ekstrakcija: quantity** | broj | tačno poklapanje |
| **Ekstrakcija: equipment** | string | normalizovano poklapanje |
| **Ekstrakcija ukupno** | | micro field-level accuracy preko svih polja |
| **Human review gate** | binarno | P/R/F1 prema `should_require_review`, review rate |
| **End-to-end** | binarno | „potpuno tačan zahtev" = kategorija ∧ prioritet ∧ služba ∧ sva polja tačna |

`should_require_review` u ground truth-u nije proizvoljan: definiše se determinističkim
pravilom nad oznakama (nekompletan ∨ dvosmislen ∨ van kataloga ∨ konflikt pravila) i to
pravilo je deo dokumentacije dataset-a.

### 3.1 Upozorenje: ground truth prioriteta i prividna cirkularnost

Ground truth za `priority` i `department` se **izračunava istim rule engine-om** koji koristi
System C. Na prvi pogled to znači da C pobeđuje po definiciji. Nije tako, i razlog mora biti
napisan u radu jer je to očigledno pitanje na odbrani:

- Pravila **jesu** definicija tačnog odgovora — u realnoj firmi prioritet je stvar politike,
  ne mišljenja. GT koji ne poštuje politiku firme bio bi pogrešan GT.
- C i dalje može pogrešiti, jer pravila dobijaju ulaz iz ekstrakcije: pogrešna količina,
  promašen artikal u katalogu, pogrešna kategorija ili neprepoznata oprema vode u pogrešan
  prioritet. C je tačan **samo ako je ekstrakcija tačna**.
- A i B nemaju pravila i moraju da zaključe prioritet — to i jeste predmet poređenja.

Dve mere koje ovo čine poštenim i merljivim:

1. Prijavljuje se i **tačnost prioriteta pod uslovom tačne ekstrakcije**. Time se razdvaja
   „pravila su ispravno primenjena" od „ulaz u pravila je bio tačan".
2. U dataset ulazi ~25 primera gde je tekstualna hitnost u sukobu sa pravilima („HITNO!!!"
   za potrošni materijal kojeg ima na stanju). Na njima se očekuje da B prati tekst i pogreši,
   a da C prati politiku. Taj podskup se analizira odvojeno — to je najinformativniji deo
   poređenja, a ne nameštanje.

### 3.2 Statistička obrada

Bez ovoga rad ostaje na nivou „C je dobio 0.87, B 0.84" bez ikakve tvrdnje o značajnosti.

- **Bootstrap 95% CI** (1000 resample-ova, seed) na glavnim metrikama.
- **McNemar test** na uparenim per-item ishodima za A↔B, B↔C, A↔C.
- **Varijansa LLM-a:** 3 nezavisna pokretanja B i C na poduzorku od 60 zahteva; prijavljuje se
  srednja vrednost ± standardna devijacija i stopa neslaganja između pokretanja. Ovim se
  dokumentuje nedeterminizam iz §19 zahteva umesto da se samo pomene.

---

## 4. Merenje efikasnosti

| Metrika | Kako se meri |
|---------|--------------|
| Vreme obrade po zahtevu | `perf_counter` po čvoru i ukupno; prijavljuje se medijana i p95 (ne samo prosek — repovi su bitni) |
| Propusnost | zahteva/sat pri konkurentnosti 1 i 4 (thread pool) |
| Tokeni | iz `usage` polja API odgovora, po pozivu |
| Cena | tokeni × cenovnik modela, cenovnik u `config/economics.yaml` sa datumom |
| Stopa human review | udeo zahteva sa `requires_human_review=True` |
| Stopa retry-ja i grešaka | iz `RunTrace` |

**Vreme ručne obrade** ne sme biti izmišljeno. Predlog: autor sprovede mali kontrolisani
mikro-eksperiment — ručna obrada 20–30 nasumično izabranih zahteva (čitanje, popunjavanje
istih polja, određivanje prioriteta i službe), sa merenjem vremena. To je realan,
reproduktivan i pošteno dokumentovan izvor podatka, uz jasnu ogradu da je uzorak mali i da
je izvođač jedna osoba. Rezultat ulazi u TEA sa sensitivity analizom ±50%.

---

## 5. Tehno-ekonomska analiza

```
Manual   = N × t_manual × c_labour
Auto     = N × (c_llm + c_infra) + N × review_rate × t_review × c_labour
Savings  = Manual − Auto
```

Svi parametri u `config/economics.yaml`, svaki sa poljem `source: measured | assumption | literature`.
Scenariji: N ∈ {100, 1 000, 10 000} zahteva mesečno.

Obavezno uz rezultat:
- **Sensitivity analiza** po `c_labour` i `t_manual` (najnesigurniji parametri) — tornado
  grafik ili tabela sa ±50%.
- **Break-even**: pri kom `t_manual` automatizacija prestaje da se isplati.
- Eksplicitna napomena da razvojni trošak nije uključen (ili jeste, kao jednokratni, sa
  amortizacijom) — bez toga je analiza pristrasna u korist automatizacije.

---

## 6. Validacija human-in-the-loop mehanizma (RQ3)

Confidence skor se ne prihvata na reč. Meri se **risk–coverage kriva**:

za τ ∈ {0.0, 0.05, …, 1.0}:
- `coverage(τ)` = udeo zahteva obrađenih automatski
- `accuracy_auto(τ)` = end-to-end tačnost **na tom automatskom podskupu**

Ako skor nešto vredi, `accuracy_auto` monotono raste kako `coverage` opada. Ako kriva bude
ravna — skor ne razdvaja i to se prijavljuje kao negativan nalaz sa analizom uzroka.
Dodatno: AUC risk–coverage krive i poređenje sa nasumičnim odbacivanjem kao baseline-om.

Ovo je jedan od najvrednijih rezultata rada i košta ~40 linija koda, jer koristi već
snimljene `predictions.jsonl`.

---

## 7. Protokol izvođenja eksperimenta

1. Zamrznuti dataset (`v1`), konfiguraciju (`1.0.0`) i promptove (`_v1`); commit i tag.
2. Podesiti System A i promptove **isključivo** na dev skupu (60 primera). Evidentirati broj iteracija.
3. Zamrznuti sve. Pokrenuti sva tri sistema nad test skupom (240) u jednom prolazu.
4. Upisati `results/runs/<timestamp>/`: `manifest.json`, `predictions.jsonl`, `metrics.json`, `figures/`.
5. Ponoviti B i C ×3 na poduzorku od 60 za varijansu.
6. Pokrenuti sva tri sistema na drugom domenu (80) — bez ikakve izmene jezgra.
7. Pokrenuti adversarijalni skup (12).
8. Izračunati TEA iz izmerenih vrednosti.
9. Generisati figure.

Ako se posle koraka 3 nešto menja u promptu ili konfiguraciji, ceo eksperiment se pokreće
ponovo i to se navodi u radu. Selektivno prepravljanje pojedinačnih rezultata nije dozvoljeno (§29).

---

## 7.1 Prenos na drugi domen — izmereno

Drugi domen (IT podrška, 80 zahteva) uveden je nad **zamrznutim sistemom**, bez
ijednog podešavanja na njemu. Rezultat prenosa:

| Šta | Mera |
|-----|------|
| Sloj obrade zahteva — modeli, pravila, validacija, alati, confidence, sva tri sistema, LLM sloj | **0 izmenjenih linija** |
| Rečnik konfiguracije i sloj merenja | 97 linija |
| IT-specifičnih pojmova dodatih u `src/` | **0** |
| Domenska konfiguracija | 242 linije YAML |
| Profil generisanja skupa | 105 linija YAML |

Onih 97 linija zaslužuje objašnjenje, jer bi bez njega tvrdnja bila naduvana.
**Nijedna nije dodala domensku logiku** — sve su uklonile pretpostavku koja je
do tada bila ukucana prema primarnom domenu:

- `metrics.py` je imao ukucana imena `item` i `catalog_id`. U drugom domenu se
  ta polja zovu `issue` i `service_id`, pa se opis problema poredio doslovno
  umesto preko šifre i **nijedan primer nije mogao biti potpuno tačan**. Ta
  imena se sada čitaju iz konfiguracije alata (`query_field`, `id_fact`).
- `dataset.py` je dobio dve deklaracije za polja koja se posle generisanja
  proveravaju u tekstu, iz istog razloga.

Ovo je nalaz, ne neuspeh: drugi domen je urađen upravo zato da otkrije ovakve
pretpostavke, i otkrio je jednu koju nijedan test na primarnom domenu nije
mogao da vidi. Posle ispravke, rezultati primarnog domena su **nepromenjeni**
(tačna odluka 0.900), što potvrđuje da je izmena uklonila pretpostavku a nije
pomerila merenje.

### Rezultati po domenima (agentski sistem)

| | nabavka (n=240) | IT podrška (n=80) |
|---|---|---|
| Kategorija | 0.992 | 0.975 |
| Prioritet | 0.912 | 0.800 |
| Služba | 0.979 | 0.975 |
| Prioritet — macro F1 | 0.906 | 0.770 |
| Izdvajanje (micro) | 0.855 | 0.754 |
| **Tačna odluka** | **0.900** | **0.787** |

Pad na drugom domenu je očekivan i ima objašnjenje: sistem tamo nije podešavan,
skup je manji, a katalog usluga je grublji od šifarnika artikala. Bitno je da
red veličine ostaje isti i da nijedan cilj ne propada.

## 8. Figure (samo one koje nose informaciju)

| # | Figura | Nosi | Status |
|---|--------|------|--------|
| 1 | Confusion matrix **prioriteta** — po sistemu (3 panela) | gde tačno greše | ✅ |
| 2 | Tačnost po ciljevima × sistem, sa CI barovima | glavni rezultat | ✅ |
| 3 | Per-class F1 za **prioritet** | efekat neizbalansiranosti | ✅ |
| 4 | Ordinalna greška prioriteta | tip greške, ne samo količina | ✅ |
| 5 | Risk–coverage kriva | vrednost confidence mehanizma | ✅ |
| 6 | Vreme obrade: boxplot po sistemu | efikasnost sa repovima | ✅ |
| 7 | Ušteda po scenariju + sensitivity | zaključak TEA | čeka merenje |
| 8 | Rezultati: primarni vs drugi domen | dokaz generičnosti | čeka drugi domen |

**Odstupanje od prvobitnog plana:** figure 1 i 3 prikazuju prioritet umesto
kategorije. Razlog: na kategoriji su rezultati 0.99 / 0.91 / 0.99, pa figura ne
bi nosila informaciju. Prioritet je cilj na kome se sistemi zaista razilaze.
Brojke za kategoriju ostaju u tabeli.

Osam figura je gornja granica. Sve preko toga je punjenje.

### 8.1 Kako se prave

`scripts/make_figures.py` čita isključivo zapisane rezultate — nijedan broj se
ne unosi ručno. Boje su prva tri slota referentne palete, proverene na
razdvojivost i pri poremećajima vida u boji; sistem uvek ima istu boju u svakoj
figuri. Uz svaki stubić stoji ispisana vrednost, pa identitet i veličina nikad
ne zavise samo od boje.
