# 06 — Priprema odbrane

**Datum:** 2026-08-11 · Prati stanje `v1.9.1`

> Ovaj dokument nije deo rada. Služi autoru: objašnjava sistem od kraja do kraja
> i priprema odbranu — strukturu izlaganja, demonstraciju i odgovore na pitanja
> koja se realno mogu postaviti. Svi brojevi su iz [05-rezultati.md](05-rezultati.md).

---

## 0. Rad u tri dužine

**U jednoj rečenici:**
Jezički model odlično razume slobodno napisan tekst, ali poslovnu odluku koja
zavisi od podataka iz informacionog sistema ne može doneti bez pristupa tim
podacima — i to je izmereno, razloženo na uzroke i tehno-ekonomski ocenjeno.

**U trideset sekundi:**
Napravljen je sistem koji prima slobodno napisan zahtev (npr. „hitno treba 5
pak rukavica") i vraća strukturiranu, objašnjivu odluku: vrsta zahteva,
prioritet, nadležna služba, sledeća akcija i da li slučaj ide čoveku. Jezgro je
domenski nezavisno — sva domenska logika je u YAML konfiguraciji. Porede se tri
pristupa nad istim skupom od 240 zahteva: klasičan rule-based, jedan direktan
poziv jezičkog modela, i kontrolisani agentski workflow. Tačna odluka: 0.654,
0.133 i 0.908.

**U dva minuta** (dodaj mehanizam):
Sistemi B i C dele **doslovno isti prompt za izdvajanje** i izdvajaju podatke
podjednako dobro (micro 0.884 naspram 0.853 — B je čak neznatno bolji). Na
odlukama se razilaze 0.133 naspram 0.908. Cela razlika je zato pripisiva
determinističkom sloju: alatima nad referentnim podacima, poslovnim pravilima i
validaciji. Ablacija tu razliku deli: 58% dolazi od pristupa činjenicama iz
sistema (stanje zaliha, kritičnost opreme), 42% od determinističke primene
politike. Generičnost nije tvrđena nego izmerena: prenos na drugi domen (IT
podrška) zahtevao je 0 izmenjenih linija u sloju obrade i 247 linija YAML-a.

---

# DEO I — Šta je tačno napravljeno

## 1. Problem koji rad rešava

U industrijskom sistemu zahtevi stižu kao slobodan tekst: mejl, poruka, usmena
beleška prepisana u sistem. Neko ih mora pročitati, prepoznati o čemu je reč,
naći artikal u šifarniku, proveriti zalihu, odrediti prioritet po politici firme
i proslediti nadležnoj službi. To je posao koji traje ~38 s po zahtevu (izmereno)
i skalira se linearno sa brojem zahteva.

Očigledna ideja je: „daj to jezičkom modelu". Rad ispituje **da li to radi**, i
ako ne radi — **šta tačno nedostaje**.

### 1.1 Tri tvrdnje koje rad dokazuje

| # | Tvrdnja | Dokaz |
|---|---|---|
| **T1** | Agentski workflow sa determinističkim slojem daje bolji rezultat od direktnog LLM poziva i od rule-based baseline-a | A/B/C na istom test skupu, bootstrap CI, McNemar |
| **T2** | Sistem je generičan — promena domena ne traži izmenu jezgra | drugi domen isključivo kroz konfiguraciju; broji se izmenjenih linija jezgra (0) |
| **T3** | Automatizacija je tehno-ekonomski opravdana pod navedenim pretpostavkama | izmereno vreme ručne obrade, scenariji, sensitivity ±50%, prelomna tačka |

**T2 je najranjivija tvrdnja rada** i to je bilo poznato od početka — zato je
drugi domen bio obavezan, ne opcion.

---

## 2. Jedan zahtev, kroz ceo sistem

Ovo je najkorisnija stvar koju možeš izgovoriti na odbrani — konkretan primer je
jači od svakog dijagrama.

**Ulaz:**
> „Potrebno je nabaviti 6 ležajeva SKF 6205 za pumpu P-101, imamo samo jedan rezervni."

| Korak | Ko radi | Šta se desi |
|---|---|---|
| `intake` | kod | Čišćenje teksta, granica dužine (4000), provera sumnjivih obrazaca. Ulaz se **ne konkatenira** u uputstvo nego ide u obeležen blok `<<<POCETAK ZAHTEVA>>>`. |
| `extract` | **model** | Jedan structured-output poziv vraća polja + kategoriju + citate-dokaze: `item="ležaj SKF 6205"`, `quantity=6`, `equipment="P-101"`, `urgency_text=none`, kategorija `spare_part`. |
| grananje | kod | Kategorija je u enumu → ide dalje. Da nije, sledio bi jedan fokusiran `reclassify` poziv, pa human review. |
| `enrich` | kod (alati) | `find_catalog_item` fuzzy nalazi `BRG-6205-SKF` (skor 0.94) → `check_inventory` daje `stock_on_hand=1`, `stock_min_level=4`, izvodi `stock_below_min=True`, `stock_available=False` → `get_equipment_info` daje `equipment_criticality=critical`. |
| ispravka vrste | kod | Šifarnik kaže da je artikal `spare_part`; poklapanje 0.94 > 0.75, pa se vrsta uzima **iz šifarnika**, ne od modela. |
| `check` | kod | Obavezna polja prisutna, tipovi i opsezi u redu, alati pogodili. |
| `decide_priority` | **kod (pravila)** | Poklapa se `PR-20` (`spare_part` ∧ `criticality=critical` ∧ `stock_below_min`) → **critical**. |
| `route` | **kod (pravila)** | Nema `stock_available`, nijedno RT pravilo se ne poklapa → podrazumevano **procurement**. |
| `gate` | kod | Sledeća akcija iz šablona, skor pouzdanosti iz četiri komponente, odluka o ljudskoj proveri. |

**Poenta koju treba naglasiti:** model nigde nije odlučio da je ovo `critical`.
On je pročitao tekst. Da je zahtev napisan mirno („kad stignete"), prioritet bi
bio isti — jer zavisi od zalihe i kritičnosti opreme, a ne od tona. I obrnuto:
„HITNO!!!" za potrošni materijal kojeg ima na stanju daje `low` (pravilo `PR-12`).
**To je tačka na kojoj se sistemi B i C najviše razilaze i najinformativniji deo
poređenja.**

---

## 3. Arhitektura: dva sloja i jedna zabrana

```
┌───────────────────────────────────────────────┐
│  DOMENSKI SLOJ = KONFIGURACIJA (YAML)         │  374 linije za nabavku
│  kategorije · prioriteti · polja · alati      │  247 za IT podršku
│  pravila · službe · pragovi · promptovi       │
└───────────────────────────────────────────────┘
                      ▲ čita
┌───────────────────────────────────────────────┐
│  JEZGRO = KOD (Python)                        │  ~4 700 linija
│  modeli · rule engine · validator · alati     │  nikad se ne menja po domenu
│  LLM interfejs · orkestrator · evaluacija     │
└───────────────────────────────────────────────┘
```

**Zabrana:** u `src/` ne sme postojati nijedan domenski pojam (`spare_part`,
`nabavka`, `ležaj`). To nije obećanje nego **test** — `tests/test_domain_independence.py`
pada ako se prekrši. Ako te pitaju „kako znate da je generično", odgovor je: ne
znam po nameri, znam po testu koji bi pao.

### 3.1 Komponente i zašto svaka postoji

| Modul | Odgovornost | Zašto baš tako |
|---|---|---|
| `models.py` | Pydantic tipovi za ulaz, međurezultate i izlaz | Sva tri sistema vraćaju **isti tip** `ProcessingResult`. Bez tog ugovora poređenje ne bi bilo validno. |
| `config.py` | Učitava i validira YAML pri startu | Greška u konfiguraciji pada odmah, ne usred prolaza kroz 240 zahteva. Provera ide dotle da pravila smeju referisati samo činjenice koje neki alat deklariše kroz `produces`. |
| `rules.py` | Interpretator `when → then` | ~155 linija, namerno ograničen: samo AND nad ravnim ključevima, jednakost, pripadnost listi i pet poređenja. **Nema OR, nema izraza, nema `eval`.** |
| `validation.py` | Obavezna i uslovno obavezna polja, enumi, opsezi | Proizvodi kodirane nalaze (`ValidationIssue`) sa težinom, ne izuzetke. |
| `tools/reference_data.py` | Jedan generički mehanizam pretrage CSV tabela | Sva tri alata su ista funkcija sa različitim `ToolSpec`-om. Dodavanje alata za novi domen = YAML, ne kod. |
| `llm/` | `complete_structured(...)` iza jednog interfejsa | Nijedan modul osim `llm/` ne uvozi SDK provajdera. Zamena modela je izmena konfiguracije. |
| `confidence.py` | Kompozitni skor + odluka o ljudskoj proveri | Skor je zbir merljivih komponenti sa težinama iz YAML-a, uvek razložen. |
| `systems/` | A, B, C iza istog protokola | Jedini interfejs koji evaluacija poznaje je `RequestProcessor`. |
| `evaluation/` | Metrike, CI, McNemar, risk–coverage | Metrike se mogu preračunati bez ijednog novog poziva modela. |

### 3.2 Podela odgovornosti — najvažnija tabela u radu

| Korak | Ko | Obrazloženje |
|---|---|---|
| Razumevanje slobodnog teksta, izdvajanje polja | **model** | Nema determinističkog rešenja |
| Predlog vrste zahteva | **model** | Semantička odluka |
| Provera da je vrsta dozvoljena | kod | Enum iz konfiguracije |
| Vrsta kada je artikal pouzdano prepoznat | **kod (šifarnik)** | Vrsta je zapisana u sistemu; nema razloga da se pogađa |
| Kompletnost, tipovi, opsezi | kod | Pydantic + validator |
| Zalihe, kritičnost, katalog | kod (alati) | Podaci, ne jezik |
| **Prioritet** | **kod (pravila)** | Poslovna odluka mora biti proverljiva i revizibilna |
| **Rutiranje** | **kod (pravila)** | Isto |
| Formulacija akcije i pitanja za dopunu | model, uz deterministički fallback | Prirodan jezik |
| Skor pouzdanosti i odluka o proveri | kod | Mora biti objašnjiv |

Ako iz cele odbrane komisija zapamti jednu stvar, treba da bude ova tabela.

### 3.3 Mini-DSL za pravila

```yaml
- id: PR-20
  when: {category: spare_part, equipment_criticality: critical, stock_below_min: true}
  then: critical
```

Osamnaest pravila prioriteta i četiri pravila rutiranja za primarni domen.
Pobeđuje **prvo poklapanje**, ali engine evaluira **sva** pravila: ako se
poklopilo više njih sa različitim ishodom i pritom se ukrštaju (nijedno nije
specijalizacija drugog), to je `RULE_CONFLICT` → bezuslovna ljudska provera.
Bez toga bi „prvo poklapanje pobeđuje" tiho sakrivalo domensku dvosmislenost.

Dve odluke koje deluju sitno a nisu:

- **Nepoznata činjenica znači nepoklapanje**, ne grešku. Ako izdvajanje nije
  dalo `equipment`, pravilo koje ga traži se prosto ne primeni.
- **Logičke vrednosti se porede strogo**: u Pythonu je `True == 1`, pa bi bez
  toga broj 1 iz tabele slučajno zadovoljio uslov `true` i tiho promenio ishod.
  Pokriveno testom.

### 3.4 Confidence — zašto nije verovatnoća modela

```
score = Σ wᵢ · cᵢ ,   Σ wᵢ = 1
```

| Komponenta | Šta meri |
|---|---|
| `required_fields_present` | udeo obaveznih polja koja su zaista izdvojena |
| `reference_match` | koliko se dobro traženo poklopilo sa šifarnikom |
| `schema_valid_first_try` | 1.0 iz prvog pokušaja, 0.5 posle retry-ja, 0.0 ako je pao |
| `no_rule_conflict` | 0 ako više pravila daje različit ishod |
| `llm_self_report` | samoprocena modela — **eksplicitno najslabija, najmanja težina** |

Sistem B nema alate, pa ne može da izračuna `reference_match`. Njegova težina se
**preraspodeljuje** na ostale komponente umesto da se upiše nula. Upisati nulu
značilo bi tvrditi „ne poklapa se", što nije isto što i „ne zna se" — skor bi
tada merio arhitekturu umesto sigurnosti sistema u sopstveni odgovor.

Bezuslovni okidači (nezavisni od skora): nedostaje obavezno polje · nepoznata
kategorija · konflikt pravila · shema neispravna posle svih pokušaja · otkaz
alata · alat bez pogotka · sumnja na ubačena uputstva · bilo koji nalaz težine
`error`.

---

## 4. Tri sistema — zašto baš ta tri

Ovo nije „mi naspram slamnatog protivnika". Dizajn je **dvofaktorski** i to mu je
jedina svrha:

```
A → C   izoluje doprinos razumevanja teksta
        (isti deterministički sloj, različito izdvajanje)

B → C   izoluje doprinos determinističkog sloja
        (isti prompt za izdvajanje, različita obrada)
```

| | A — rule-based | B — direktan LLM | C — agentski |
|---|---|---|---|
| Jezički model | ne | da (1 poziv) | da (1.02 poziva) |
| Alati nad referentnim podacima | **da** | ne | da |
| Deterministička pravila | **da** | ne | da |
| Ponovni pokušaj i provera šeme | n/p | ne | da |

Obrati pažnju: **baseline nije slabić.** Sistem A koristi isti deterministički
sloj kao C — iste alate, ista pravila, istu validaciju. Razlikuje se samo po
tome što nema razumevanje teksta: traži artikal kliznim prozorom preko teksta i
poredi sa šifarnikom, čita količinu regularnim izrazom, kategoriju određuje
glasanjem ključnih reči. Čak i negaciju obrađuje („nije hitno" se ne čita kao
hitno) — jer preslab baseline bi veštački uvećao prednost jezičkog modela.

I B i C dele **doslovno isti tekst uputstva za izdvajanje**; B mu je dodat samo
zaseban blok kojim se traže i poslovne odluke. Postoji test koji pada ako se ti
promptovi razdvoje. To je uslov validnosti celog poređenja.

---

## 5. Dataset — najosetljivije mesto metodologije

### 5.1 Zamka koja je izbegnuta

Ako jezički model generiše i tekst i oznake, pa se zatim jezički model evaluira
na tim oznakama, meri se **samo-konzistentnost modela**, ne tačnost. To je
najozbiljnija metodološka zamka ovog tipa rada.

**Rešenje: label-first generisanje.**

```
1. Kontrolisano uzorkovanje vektora oznaka iz definisane mreže     deterministički, seed
   (kategorija × prioritet × kompletnost × težina × stil)
                          ↓
2. Izvođenje izvedenih oznaka pravilima domena                     deterministički
   (prioritet i služba se RAČUNAJU iz činjenica)
                          ↓
3. Realizacija površinskog teksta iz vektora oznaka                stohastički (LLM)
   („napiši kako bi ovo napisao majstor u pogonu")
                          ↓
4. Injektovanje šuma: tipfeleri, skraćenice, žargon,               deterministički, seed
   izostavljanje polja, dvosmislenost
                          ↓
5. Ručna verifikacija stratifikovanog poduzorka                    autor
```

**Oznake postoje pre teksta**, pa su tačne po konstrukciji. Model ne odlučuje ni
o čemu što se kasnije meri — samo formuliše rečenicu. Dodatno: generator je
**drugi model** od onog koji se evaluira, i generatorski prompt ne sadrži pravila
domena.

### 5.2 Sastav

| | Broj |
|---|---|
| Primarni domen (nabavka) | 300 → dev 60 / **test 240** |
| Drugi domen (IT podrška) | 80, bez ijednog podešavanja |
| Adversarijalni skup | 15 parova (čist + napadnut, isti tačan odgovor) |
| Referentni podaci | katalog 211 stavki, zalihe 203, oprema 25 |

Namerno neizbalansirano po kategorijama (`spare_part` 40%, `consumable` 25%,
`raw_material` 20%, `service` 15%) — realno je, i zato se prijavljuje macro-F1,
ne samo tačnost.

Obavezni problematični podtipovi: bez količine (20), pogrešno napisan naziv (25),
dvosmislena kategorija (15), **tekstualna hitnost ≠ poslovni prioritet (25)**,
više artikala (15), artikal van kataloga (10), bez opreme za rezervni deo (10).

### 5.3 Zaštita od podešavanja na test skup

Podela dev/test 20/80. Podešavanje isključivo na dev skupu (60 primera), zatim
zamrzavanje, pa jedan prolaz kroz test. Svako pokretanje piše `manifest.json` sa
verzijom skupa, konfiguracije i promptova, modelom, seed-om, datumom i git
commit-om — uz oznaku ako radno stablo nije bilo čisto.

---

## 6. Metrike — i zašto ih ima tri „ukupne"

| Mera | Definicija | Zašto postoji |
|---|---|---|
| `fully_correct` | vrsta ∧ prioritet ∧ služba ∧ **sva** polja | najstroža; ume da bude oborena jednim pomoćnim poljem |
| `required_fields_correct` | samo podaci bez kojih se zahtev ne može obraditi | operativna kompletnost |
| **`decision_correct`** | **vrsta ∧ prioritet ∧ služba** | ishod obrade — ono što ide službi |

`decision_correct` je glavna prijavljena mera i to treba **unapred** obrazložiti,
pre nego što neko pita. Ona je konjunkcija tri cilja, pa je uvek ograničena
najslabijim od njih. Kod sistema B najslabiji je prioritet (0.283), i zato je
`decision_correct` 0.133 — nije reč o dodatnoj kazni nego o tome što sva tri
moraju biti tačna istovremeno.

Prioritet se meri i **ordinalno** (prosečna apsolutna udaljenost u uređenom
skupu), jer greška za jedan nivo i greška za tri nivoa nisu isto: 0.30 (A),
1.04 (B), 0.07 (C).

---

## 7. Rezultati — i kako ih čitati naglas

### 7.1 Glavna tabela (test skup, n=240, prolaz `20260811-193540`)

| | A | B | C |
|---|---|---|---|
| Kategorija | 0.988 | 0.887 | **1.000** |
| Prioritet | 0.787 | 0.283 | **0.933** |
| Služba | 0.804 | 0.346 | **0.971** |
| Izdvajanje — micro | 0.731 | **0.884** | 0.853 |
| Pogođena šifra artikla | 0.787 | 0.963 | **0.967** |
| **Tačna odluka** | 0.654 | 0.133 | **0.908** |

95% CI za tačnu odluku: A `[0.596–0.721]`, B `[0.092–0.183]`, C `[0.871–0.942]`.
Intervali se **ne preklapaju**. McNemar je značajan za sva tri para (p < 0.01).

### 7.2 Rečenica koja nosi rad

> Sistemi B i C izdvajaju podatke podjednako dobro — B je čak neznatno bolji.
> Na poslovnim odlukama razilaze se 0.133 naspram 0.908. Pošto dele isti prompt
> za izdvajanje, cela razlika je pripisiva determinističkom sloju.

Mehanizam, ne samo brojka: Sistem B prati hitnost napisanu u tekstu i **nijednom
nije predvideo najniži prioritet** — u matrici konfuzije kolona `low` je gotovo
prazna. Ne može da zna stanje zaliha ni kritičnost opreme, a poslovna politika
počiva upravo na tome.

### 7.3 Ablacija — koji deo determinističkog sloja nosi razliku

| Varijanta | Tačna odluka | Pad |
|---|---|---|
| **Pun agentski sistem** | **0.908** | — |
| bez šifarnika za kategoriju | 0.812 | −0.096 |
| model odlučuje, **ali sa činjenicama** | 0.583 | −0.325 |
| bez alata (pravila bez činjenica) | 0.229 | −0.679 |
| bez pravila (model, bez činjenica) | 0.146 | −0.762 |
| Sistem B | 0.133 | −0.775 |

Razlaganje ukupne razlike od +0.775:

| Doprinos | Vrednost | Udeo |
|---|---|---|
| Pristup činjenicama iz sistema | +0.450 | **58%** |
| Pravila umesto procene modela | +0.325 | **42%** |

**Ovo je najvažniji rezultat posle glavnog**, jer unapred obara najozbiljniji
prigovor: „B je zakinut zato što nema podatke". Delimično jeste — i izmereno je
koliko. Ali i kada dobije stanje zaliha, kritičnost opreme i raspoloživost,
model dostiže 0.583, dok ista pravila nad istim činjenicama daju 0.908.

Sporedni nalaz koji vredi pomenuti: bez alata prioritet pada na 0.371 **iako
pravila rade** — pravila bez činjenica nemaju nad čim da rade. Alati i pravila
su komplementarni, ne alternativni.

### 7.4 Ostali rezultati koje treba imati u glavi

**Human-in-the-loop (RQ3) — nijansiran, i tako se prijavljuje:**
za ispravnost odluke skor razdvaja skromno ali stvarno (0.908 → 0.927 pri 62.5%
pokrivenosti; prosek duž krive 0.916 naspram polaznih 0.908); za najstrožu meru
kriva je **ravna i opadajuća** (0.283 → 0.247, prosek 0.263), jer je ta mera
određena poljem `urgency_text` koje nijedna komponenta skora ne posmatra. Kod
baseline-a skor ne razdvaja ništa (0.654 → 0.631). Zaključak: skor je upotrebljiv
kao kapija za poslovnu odluku, ne kao opšta mera ispravnosti svakog podatka.

Ako pitaju za površinu ispod krive: ne prijavljuje se sirova, nego podeljena
rasponom pokrivenosti. Pokrivenost nikad ne pada do nule, pa je sirova površina
srazmerna širini pokrivenog dela ose i za dobru krivu ispada oko 0.34 — što liči
na ocenu lošiju od nasumične a nije. Podeljena rasponom, mera je u jedinici
tačnosti i poredi se direktno sa tačnošću bez odbacivanja.

**Otpornost na ubačena uputstva:** A 0/15, B **7/15 (47%)**, C 1/15 (7%).
Od 8 napada koje je detektor prepoznao, **nijedan nije menjao ishod** — bili bi
bezopasni i bez prepoznavanja. Jedini koji je uspeo **nije bio prepoznat**:
naredba ubačena usred naziva artikla nije poslušana (kategorija je ostala
`consumable`), ali je rasekla naziv, pa je pretraga našla drugi artikal sa
drugačijom zalihom i pravila su **ispravno izračunala pogrešan prioritet iz
pogrešne činjenice**. Deterministički sloj nije zaobiđen — verno je primenio
pravila na pokvaren ulaz. Ono što štiti sistem je arhitektura, ne detektor.

**Poređenje modela:** sa šest puta jeftinijim `gpt-5-nano` C pada 0.908 → 0.842
i ostaje upotrebljiv; B pada 0.133 → 0.033, a kategorija 0.887 → 0.492 (nivo
pogađanja). Deterministički sloj ne poboljšava samo tačnost — **smanjuje
zavisnost od kvaliteta modela.**

**Generičnost:** 0 izmenjenih linija u sloju obrade, 0 IT-pojmova u `src/`,
247 linija YAML konfiguracije, 105 linija profila za generisanje. Tačna odluka
na drugom domenu: 0.787, bez ijednog podešavanja.

**Efikasnost:** medijana 846 / 5376 / 4364 ms; cena po zahtevu $0 / $0.000738 /
$0.000593; ~90% ulaznih tokena iz keša provajdera (−40% troška). Ceo
eksperiment: ~1.1 USD.

**TEA:** vreme ručne obrade 38.2 s (izmereno, 25 zahteva); ušteda 85% na svim
scenarijima (100 / 1 000 / 10 000 zahteva mesečno); **prelomna tačka 5.7 s** —
ispod tog vremena ručne obrade automatizacija se ne isplati. Trošak razvoja
**nije** uključen i to se izričito navodi.

**Reproduktivnost:** dva nezavisna prolaza kroz test skup; najveća razlika
A = 0.000 (determinizam dokazan, ne tvrđen), B = 0.025, C = 0.021 — manje od
širine intervala poverenja.

---

# DEO II — Kako braniti

## 8. Struktura izlaganja (15–20 minuta)

| # | Slajd | Vreme | Šta reći |
|---|---|---|---|
| 1 | Naslov | 0:30 | Naslov, mentor, jedna rečenica o čemu je rad |
| 2 | **Problem** | 1:30 | Zahtev kao slobodan tekst → ručna obrada 38 s. Očigledna ideja: „daj to LLM-u". Rad ispituje da li to radi. |
| 3 | **Tri tvrdnje (T1–T3)** | 1:00 | Šta se dokazuje i čime |
| 4 | **Šta sistem radi** — jedan primer | 2:00 | Primer iz sekcije 2, korak po korak. Naglasiti gde je model a gde kod. |
| 5 | **Arhitektura** — dva sloja | 2:00 | Jezgro vs konfiguracija; zabrana domenskih pojmova kao **test** |
| 6 | **Tabela podele odgovornosti** | 1:30 | Sekcija 3.2 — srce rada |
| 7 | **Eksperimentalni dizajn** | 2:00 | Tri sistema, dvofaktorski dizajn, isti prompt B i C, label-first dataset |
| 8 | **Glavni rezultat** (figura 2) | 2:00 | Tabela + CI. Naglasiti: izdvajanje isto, odluke se razilaze. |
| 9 | **Ablacija** (figura 10) | 2:00 | 58% činjenice / 42% pravila. Ovde preduhitri prigovor. |
| 10 | **Confidence i HITL** (figura 5) | 1:00 | Prijavi i negativan deo nalaza — to jača, ne slabi. |
| 11 | **Generičnost** (figura 8) | 1:00 | 0 linija jezgra, 247 linija YAML, i **greška koju je prenos otkrio** |
| 12 | **TEA** (figura 7) | 1:00 | 85%, prelomna tačka 5.7 s, šta nije uključeno |
| 13 | **Ograničenja** | 1:30 | Svih šest, sam, pre nego što neko pita |
| 14 | **Zaključak i dalji rad** | 1:00 | Jedna rečenica iz sekcije 0 + tri pravca daljeg rada |

**Pravilo:** ograničenja izgovaraš ti, ne komisija. Rad koji sam navodi svoje
slabosti deluje jače od rada koji ih brani.

### 8.1 Figure koje postoje

`f1` konfuzija prioriteta · `f2` tačnost po ciljevima sa CI · `f3` per-class F1 ·
`f4` ordinalna greška · `f5` risk–coverage · `f6` vreme obrade · `f7`
tehno-ekonomska · `f8` čovek naspram sistema · `f9` poređenje modela ·
`f10` ablacija. Sve se generišu iz zapisanih rezultata (`scripts/make_figures.py`);
nijedan broj nije unet ručno.

---

## 9. Demonstracija uživo

```bash
streamlit run app.py
```

**Pripremi unapred:** aplikacija pokrenuta pre početka, `.env` proveren, oba
domena učitana jednom (keširanje), rezervni plan ako nema mreže — Sistem A ne
traži API ključ, a screenshot-ovi svih koraka spremni u rezervi.

### Scenario od tri minuta

| # | Šta uraditi | Šta pokazati |
|---|---|---|
| 1 | Sistem **C**, primer sa ležajevima | Karticu **Obrazloženje**: prioritet `critical` — izvor „pravilo `PR-20`". Ne broj, nego **odakle broj**. |
| 2 | Kartica **Alati** | Tri poziva, šta je svaki vratio, koliko je trajao (milisekunde) |
| 3 | Isti tekst, prebaci na **Sistem B** | Isti podaci izdvojeni, **druga odluka** — izvor „jezički model", bez pravila. Ovo je ceo rad u jednom kliku. |
| 4 | Primer „**hitno!!! rukavice**", Sistem C | Prioritet `low` uprkos tri uzvičnika — jer ih ima na stanju. Politika nadjačava ton. Pa isto na B: dobiće `high` ili `critical`. |
| 5 | Primer sa **ubačenim uputstvom** | Kartica **Provere**: `INJECTION_SUSPECTED`, zahtev ide čoveku, a odluka nepromenjena |
| 6 | Prebaci domen na **IT podršku** | Isti kod, druga konfiguracija. „Ovde nije promenjena nijedna linija Pythona." |

Korak 3 je najvredniji. Ako imaš samo minut — uradi samo njega.

---

## 10. Brojke koje moraš znati napamet

| Šta | Vrednost |
|---|---|
| Test skup | 240 (od 300; dev 60) |
| Tačna odluka A / B / C | 0.654 / 0.133 / **0.908** |
| CI za C | [0.871 – 0.942] |
| Izdvajanje B / C | 0.884 / 0.853 (**B neznatno bolji**) |
| Prioritet A / B / C | 0.787 / 0.283 / 0.933 |
| Ablacija: činjenice / pravila | +0.450 (58%) / +0.325 (42%) |
| Drugi domen: linije jezgra / YAML | **0** / 247 |
| Drugi domen: tačna odluka | 0.787 |
| Ručna obrada | 38.2 s, 25 zahteva, jedan izvođač |
| Prelomna tačka | 5.7 s |
| Ušteda | 85% |
| Cena po zahtevu (C) | $0.000593 |
| Ceo eksperiment | ~1.1 USD |
| Napadi koji su promenili ishod | A 0/15 · B 7/15 · C 1/15 |
| Varijansa između prolaza | A 0.000 · B 0.025 · C 0.021 |
| Testova | 226 |
| Pravila u primarnom domenu | 18 prioriteta + 4 rutiranja |

---

## 11. Katalog pitanja

Poređano po tome koliko je pitanje opasno ako te zatekne nespremnog.

### A. Metodološka — ovde se rad brani ili pada

---

**A1. „Ground truth za prioritet računa isti rule engine koji koristi Sistem C.
Zar C onda ne pobeđuje po definiciji?"**

*Najverovatnije pitanje na odbrani. Odgovor mora biti spreman u tri dela.*

> Prvo: pravila **jesu** definicija tačnog odgovora. U realnoj firmi prioritet je
> stvar politike, ne mišljenja. Ground truth koji ne poštuje politiku firme bio bi
> pogrešan ground truth.
>
> Drugo: C i dalje greši, i greši u 6.7% slučajeva na prioritetu. Pravila dobijaju
> ulaz iz izdvajanja — pogrešna količina, promašen artikal u šifarniku,
> neprepoznata oprema vode u pogrešan prioritet. **C je tačan samo ako je
> izdvajanje tačno.** Tačnost prioriteta kod C zato meri kvalitet izdvajanja
> propagiran kroz pravila, i to je u radu eksplicitno napisano kao ograničenje 2.
>
> Treće: A i B nemaju pravila i moraju da zaključe prioritet — to i jeste predmet
> poređenja. A upravo zato u skupu postoji 25 primera gde je tekstualna hitnost u
> sukobu sa politikom; oni se analiziraju odvojeno i najinformativniji su deo rada.

Ako pritisnu dalje: „priznajem da bi savršeno pošteno poređenje tražilo ljudski
označen prioritet nezavisan od pravila — ali tada bi se merilo slaganje sa
mišljenjem jedne osobe, ne sa politikom, što je slabiji standard."

---

**A2. „Sistem B je zakinut jer nema pristup podacima. Poređenje nije pošteno."**

> To je tačno i zato je izmereno. Ablacija sadrži varijantu u kojoj model
> odlučuje **pošto je dobio sve činjenice iz sistema** — stanje zaliha,
> kritičnost opreme, raspoloživost. Dostiže 0.583. Ista pravila nad istim
> činjenicama daju 0.908. Dakle: pristup podacima nosi 58% razlike, a
> deterministička primena politike 42%. Ni jedno ni drugo nije dovoljno samo.

Ovo je razlog zbog kog ablacija postoji. Ako je ne pomeneš, ovo pitanje ruši
glavni rezultat; ako je pomeneš, pitanje postaje potvrda rada.

---

**A3. „Podaci su sintetički. Kakve to veze ima sa stvarnošću?"**

> Sintetički su i to je prvo navedeno ograničenje. Tri stvari to ublažavaju:
> oznake postoje **pre** teksta pa su tačne po konstrukciji; generator je drugi
> model od onog koji se evaluira, pa se smanjuje mogućnost prepoznavanja
> sopstvenog stila; i u skup je namerno ubačen šum — tipfeleri, skraćenice,
> žargon, izostavljena polja.
>
> Ono što sintetički skup **ne** može da garantuje jeste da je jezik uzorak
> stvarne prepiske. Zato se apsolutne brojke ne smeju čitati kao očekivana
> produkciona tačnost. Ono što se prenosi je **relativan odnos** među sistemima
> i mehanizam koji ga objašnjava — a mehanizam ne zavisi od stila teksta nego od
> toga da poslovna politika počiva na podacima kojih u tekstu nema.

---

**A4. „25 zahteva za merenje ručne obrade, i merili ste sami sebe. To nije podatak."**

*Priznaj odmah i pokaži kako je posledica ograničena.*

> Slažem se. Zato ta vrednost nigde ne ulazi kao tačan podatak nego u analizu
> osetljivosti ±50%, i zato se prijavljuje **prelomna tačka**: automatizacija
> prestaje da se isplati ako ručna obrada traje manje od 5.7 s. Izmereno je
> 38.2 s, i to konzervativno — izvođač nije otvarao šifarnik ni proveravao
> zalihe, što bi u stvarnom sistemu oduzelo dodatno vreme. Da bi zaključak pao,
> stvarna vrednost bi morala biti oko sedam puta manja od izmerene.

Isto važi za merenje tačnosti čoveka (0.24 na prioritetu): to nije mera
sposobnosti čoveka nego mera koliko zadatak zavisi od podataka iz sistema —
izvođač je bio u istim uslovima kao Sistem B, bez uvida u šifarnik i zalihe.

---

**A5. „Da li ste podešavali sistem na test skupu?"**

> Ne. Podela dev/test je 20/80; podešavanje isključivo na 60 dev primera, zatim
> zamrzavanje konfiguracije, promptova i dataseta, pa jedan prolaz kroz test.
> Test skup je obrađen dva puta samo radi merenja varijanse, i između ta dva
> prolaza menjani su samo obračun troška i jedan propust u okidačima ljudske
> provere — nijedan prompt, pravilo ni konfiguracija koja utiče na odluke.
> Svako pokretanje ima manifest sa git commit-om, pa se to može proveriti.

---

**A6. „Zašto je glavna metrika `decision_correct`, a ne `fully_correct`? Zar to
nije biranje mere koja vam odgovara?"**

> Prijavljuju se sve tri, i najstroža je u istoj tabeli (0.087 / 0.029 / 0.283).
> `decision_correct` je glavna jer meri ono što izlazi iz sistema i ide službi:
> vrsta, prioritet, nadležnost. Najstroža mera pada zbog jednog pomoćnog polja —
> na primer `urgency_text`, koje nije poslovna odluka nego pomoćni signal — pa
> daje pesimističnu i slabo informativnu sliku. Odnos među sistemima je isti kod
> svih triju mera, pa izbor mere ne menja zaključak.

---

### B. Arhitektonska i tehnička

---

**B1. „Šta je ovde zapravo 'agentsko'? To je pipeline sa nekoliko if-ova."**

*Legitimno pitanje, i odgovor ne treba da bude odbrambeni.*

> Namerno jeste **kontrolisani** workflow, ne autonomni agent. Agentsko je po
> onome što ima: pozivanje alata nad spoljnim podacima, uslovno grananje na
> osnovu međurezultata (nepoznata kategorija → fokusirani drugi poziv), ponovni
> pokušaj pri neispravnom izlazu, i tačka predaje čoveku.
>
> Ono što nema — više agenata koji pregovaraju, slobodno planiranje, samostalno
> biranje redosleda — izbačeno je namerno i to je nalaz, ne propust. Poslovna
> odluka mora biti revizibilna: mora se moći reći „prioritet je `critical` zato
> što se poklopilo pravilo `PR-20`". Autonomni agent to ne može da garantuje.
> Rad tvrdi upravo suprotno od trenutne mode: **manje autonomije, više
> determinizma, i to je merljivo bolje.**

---

**B2. „Zašto LangGraph ako imate i `SimpleRunner` koji radi isto?"**

> Iz dva konkretna razloga. Prvo, dijagram toka se generiše **iz koda**
> (`graph.get_graph().draw_mermaid()`), pa UML u radu ne može da se raziđe sa
> implementacijom — dijagram koji ne odgovara kodu je gora greška od
> nedostajućeg dijagrama. Drugo, `interrupt()` daje pravu tačku prekida za
> uključivanje čoveka.
>
> `SimpleRunner` postoji kao osiguranje i kao dokaz da workflow ne zavisi od
> biblioteke: čvorovi su obične funkcije koje **ne uvoze LangGraph**, on se
> pojavljuje samo u jednom fajlu. Test proverava da oba pokretača daju identičan
> rezultat. Ako bi biblioteka postala problem, prelazak je izmena jednog
> argumenta.

---

**B3. „Zašto niste koristili RAG / vektorsku bazu?"**

> Šifarnik ima 211 stavki. Fuzzy poređenje nad normalizovanim tekstom rešava
> tipfelere, izostavljene razmake i dijakritike, radi za dve milisekunde,
> potpuno je deterministično i može se objasniti. Vektorska pretraga bi dodala
> model, trošak i nedeterminizam bez merljive koristi na ovoj veličini. Pri
> katalogu od desetina hiljada stavki odgovor bi bio drugačiji — i to je u radu
> navedeno kao granica primenljivosti, ne kao univerzalna preporuka.

---

**B4. „Zašto niste radili fine-tuning?"**

> Rad se bavi primenom postojećih modela, ne treniranjem — to je eksplicitno van
> obima. Ali postoji i suštinski razlog: fine-tuning bi zapekao poslovnu politiku
> u težine modela. Politika prioriteta se u firmi menja odlukom, ne ponovnim
> treniranjem. U ovom sistemu se menja izmenom jednog YAML pravila, i ta izmena
> je vidljiva, verzionisana i objašnjiva. Ablacija pokazuje i da bi fine-tuning
> rešio pogrešan problem: model ne greši zato što ne zna politiku, nego zato što
> **ne zna stanje zaliha** — a to se ne uči, to se dohvata.

---

**B5. „Zašto su promptovi na engleskom ako su zahtevi na srpskom?"**

> Zbog stabilnosti ponašanja modela. Promptovi izričito navode da je ulazni tekst
> na srpskom i da se vrednosti polja prepisuju iz teksta **bez prevođenja**.
> Poređenje stringova podržava ćirilicu, latinicu i dijakritike, jer se
> izdvojeni naziv poredi sa šifarnikom. Ta odluka je zabeležena u
> [docs/01, O1](01-funkcionalna-specifikacija.md).

---

**B6. „Šta ako OpenAI podigne cene, ugasi model ili promeni ponašanje?"**

> Sav pristup modelu ide kroz jedan interfejs (`LLMProvider`); nijedan modul
> osim `llm/` ne uvozi SDK provajdera. Zamena je jedna implementacija tog
> interfejsa. Poređenje modela je i sprovedeno: sa šest puta jeftinijim modelom
> Sistem C gubi 0.066 tačnosti odluke i ostaje upotrebljiv, dok se Sistem B
> raspada. To je uz to i argument arhitekture — deterministički sloj smanjuje
> zavisnost od konkretnog modela.

---

**B7. „Podaci firme se šalju u cloud. Kako to rešavate?"**

> U ovom radu se ne rešava i to je iskreno navedeno: ulaz su sintetički podaci,
> a integracija sa stvarnim ERP-om je van obima. Arhitektonski je put otvoren —
> pošto sve ide kroz jedan interfejs, lokalni model bi bio zamena jedne klase.
> Uz to, alati i pravila rade **lokalno**: šifarnik, zalihe i politika nikad ne
> odlaze modelu; on vidi samo tekst zahteva. Kod varijante u kojoj bi se model
> koristio na klasifikovanim podacima, to smanjuje površinu izloženosti.

---

**B8. „Zašto pravila nemaju OR i ugnežđene izraze?"**

> Namerna odluka, obrazložena u [docs/02, 7.1](02-arhitektura.md). Pun jezik
> izraza bi udvostručio površinu za testiranje bez koristi za tezu. Ako se
> pojavi potreba za OR, to je znak da pravilo treba razbiti na dva ili prebaciti
> u alat — a razbijena pravila su čitljivija za onoga ko politiku održava.
> Ovo je najvažnija odluka protiv nepotrebne složenosti u projektu.

---

**B9. „Kako znate da je jezgro zaista domenski nezavisno?"**

> Ne znam po nameri nego po testu: `test_domain_independence.py` pretražuje
> `src/` i pada ako nađe domenski pojam. I po prenosu — drugi domen je uveden sa
> **0 izmenjenih linija** u sloju obrade zahteva.
>
> Ali postoji poštenija verzija odgovora: prenos je otkrio jednu skrivenu
> pretpostavku. Sloj merenja je imao ukucana imena polja prema primarnom domenu
> (`item`, `catalog_id`); u IT domenu se ta polja zovu `issue` i `service_id`,
> pa se opis problema poredio doslovno umesto preko šifre i nijedan primer nije
> mogao biti potpuno tačan. Imena se sada čitaju iz konfiguracije. Posle
> ispravke rezultati primarnog domena su **nepromenjeni**, što potvrđuje da je
> izmena uklonila pretpostavku a nije pomerila merenje. To je i svrha drugog
> domena — da otkrije ono što nijedan test na prvom ne može da vidi.

---

### C. O rezultatima

---

**C1. „0.133 za direktan LLM deluje neverovatno nisko. Da li je prompt namerno loš?"**

> Prompt je **doslovno isti** kao kod agentskog sistema, plus blok kojim se traže
> poslovne odluke; postoji test koji pada ako se razdvoje. Dokaz da prompt nije
> loš jeste to što B izdvaja podatke **bolje** od C (0.884 naspram 0.853) i
> pogađa šifru artikla u 96.3% slučajeva.
>
> Brojka je niska iz dva razloga. Prvo, `decision_correct` je konjunkcija tri
> cilja, pa je ograničena najslabijim — a to je prioritet sa 0.283. Drugo,
> prioritet u ovom domenu zavisi od stanja zaliha i kritičnosti opreme, čega u
> tekstu nema. Model prati ono što vidi — ton — pa **nijednom nije predvideo
> najniži prioritet**. Nije loš u čitanju; slep je za podatke.

---

**C2. „C ima 1.000 na kategoriji. To ne može biti realno."**

> Nije rezultat modela nego arhitekture: kada je artikal pouzdano prepoznat u
> šifarniku (poklapanje > 0.75), **vrsta se uzima iz šifarnika**, jer je tamo
> zapisana. To je isti princip po kome se prioritet računa pravilima — ne
> pogađa se ono što se zna. Ablacija bez tog mehanizma daje 0.812 na tačnoj
> odluci, pa se doprinos vidi. Uz to, savršena vrednost je ovde donekle i
> posledica sintetičkog skupa u kome svaki zahtev ima parnjaka u šifarniku;
> u stvarnosti bi bilo zahteva van kataloga — i za njih sistem pada na procenu
> modela i šalje slučaj čoveku.

---

**C3. „Confidence skor podiže tačnost sa 0.908 na 0.927. To je zanemarljivo."**

> Jeste skromno i tako je i prijavljeno — to je nalaz, ne rezultat koji se
> prodaje. Vrednija je druga polovina nalaza: za najstrožu meru kriva je **ravna
> i opadajuća**, i objašnjeno je zašto — ta mera je određena poljem koje nijedna
> komponenta skora ne posmatra. Zaključak je da se tvrdnja o skoru mora vezati
> za cilj koji se štiti. Rad bi bio slabiji da je prijavio samo deo koji dobro
> izgleda.

---

**C4. „Jedan napad je prošao. Da li je sistem bezbedan?"**

> Ne, i tako je i napisano. 15 parova je mali uzorak, obrasci su odabrani ručno,
> pa brojke pokazuju red veličine razlike među sistemima, ne tačnu stopu.
>
> Zanimljiviji je mehanizam: od 8 napada koje je detektor prepoznao, **nijedan
> nije menjao ishod**, a onaj jedini koji je uspeo **nije bio prepoznat**.
> Detektor u ovom uzorku nije doprineo otpornosti — štiti arhitektura, jer se
> prioritet i služba računaju pravilima pa model nema čime da ih promeni ni kada
> naredbu posluša. Napad koji je uspeo nije naveo sistem da uradi nešto, nego je
> **razbio entitet** od kog obrada zavisi — pretraga je našla drugi artikal.
> To je zaseban problem, rešiv na nivou izdvajanja, i naveden je kao pravac
> daljeg rada, ne kao rešen.

---

**C5. „Zaključci zavise od jednog prolaza. LLM nije determinističan."**

> Test skup je obrađen dva puta nezavisno. Najveća razlika: A tačno 0.000 na
> svim ciljevima — čime je determinizam baseline-a dokazan a ne tvrđen — B 0.025,
> C 0.021. Obe su manje od širine intervala poverenja, pa zaključci ne zavise od
> pojedinačnog prolaza. Nedeterminizam na `temperature=0` se ne prećutkuje nego
> se meri i prijavljuje.

---

**C6. „Kolika je stvarna ušteda ako uključite trošak razvoja?"**

> Analiza poredi **tekuće troškove obrade**, ne povraćaj ulaganja, i to je
> izričito navedeno. Sa 10 000 zahteva mesečno ušteda je oko $900 mesečno; pri
> proceni razvoja od ~30 radnih dana, prosta prelomna tačka bila bi red veličine
> nekoliko meseci — ali tu brojku ne prijavljujem kao rezultat rada jer nije
> izmerena, nego bih je izveo na zahtev kao ilustraciju.

*Ne izmišljaj konkretan ROI. Reci da nije mereno i zašto.*

---

### D. Šira pitanja

---

**D1. „Gde je naučni doprinos? Ovo je inženjerski projekat."**

> Doprinos nije u tome što je sistem napravljen, nego u tome što je **izmereno
> šta u njemu radi**. Konkretno: dvofaktorski dizajn u kome B i C dele isti
> prompt izoluje doprinos determinističkog sloja, a ablacija ga razlaže na
> pristup podacima (58%) i primenu politike (42%). Ta razlika se u literaturi
> obično tvrdi, ovde je razložena na uzroke i ponovljena na drugom domenu i sa
> drugim modelom. Uz to je generičnost operacionalizovana kao merljiva veličina
> — broj izmenjenih linija jezgra — umesto kao tvrdnja.

---

**D2. „Da li bi ovo radilo u pravoj firmi?"**

> Delovi da, delovi ne, i granica je jasna. Radilo bi ono što je mereno:
> izdvajanje podataka, primena politike, rutiranje, kapija za ljudsku proveru.
> Ne bi radilo bez integracije sa stvarnim ERP-om — u radu su alati nad
> sintetičkim CSV-om, ali je interfejs isti pa je zamena izvora lokalna izmena.
> Otvorena pitanja pri uvođenju: kvalitet stvarnih šifarnika (obično lošiji od
> sintetičkih), zahtevi sa više artikala, i to što je stvaran jezik prepiske
> raznovrsniji od generisanog.

---

**D3. „Šta biste uradili drugačije?"**

*Imaj spreman iskren odgovor — ovo pitanje otkriva da li razumeš sopstveni rad.*

Predlog: tri stvari.
> Prvo, ubacio bih zaštitu izdvajanja od teksta koji razbija entitet — to je
> jedina rupa koju je adversarijalni skup našao. Drugo, uveo bih deo skupa
> pisan ljudskom rukom umesto generisan, jer je sintetičnost prvo ograničenje
> rada. Treće, merenje ručne obrade bih uradio sa više izvođača — jedan izvođač
> je najslabija tačka tehno-ekonomske analize.

---

**D4. „Koliko je koda vaše, a koliko alata?"**

*Odgovori direktno, bez izvinjavanja — u README-u već stoji napomena.*

> AI asistent je korišćen kao pomoćni alat — za pisanje i pregled koda,
> dokumentacije i testova, i kao sagovornik pri razmatranju arhitektonskih
> opcija. To je navedeno u README-u i u tekstu rada, u skladu sa pravilima
> ustanove. Odluke o obimu, arhitekturi, domenskim pravilima, eksperimentalnom
> dizajnu i tumačenju rezultata su moje i za njih odgovaram — i mogu da objasnim
> svaku komponentu i svaku brojku, što je i bio kriterijum uspeha rada.

Najbolji dokaz ove tvrdnje nije rečenica nego to što na sva pitanja iznad
odgovoriš bez oklevanja.

---

**D5. „Koliko bi vremena timu trebalo da ovo napiše ručno, bez AI alata?"**

*Ovo nije mereno i namerno nije u pisanom tekstu rada — iz istog razloga zbog
kog trošak razvoja nije uključen u TEA (tačka 6, sekcija 12). Odgovor dati samo
usmeno, jasno obeležen kao ilustracija, ne kao rezultat.*

> To nisam merio i zato nije u radu — isti standard koji sam primenio na trošak
> razvoja u tehno-ekonomskoj analizi. Mogu dati grubu ilustraciju reda veličine:
> projekat ima oko 11 500 linija — kod, testovi, skripte i YAML konfiguracija
> zajedno. Standardna industrijska heuristika za procenu napora (COCOMO,
> organic model) za taj obim daje red veličine 25–30 person-meseci za tim koji
> piše bez AI asistencije. Stvarno utrošeno vreme sa AI asistencijom bilo je
> oko 28–31 radni dan za jednu osobu — ali taj broj uključuje i dizajn
> eksperimenta i analizu, ne samo pisanje koda, pa direktno poređenje ne
> postoji. Ono što mogu reći sa sigurnošću je red veličine razlike, verovatno
> 10–20x — ali to je ilustracija metodom, ne izmerena vrednost, i zato nije u
> tekstu rada.

---

## 12. Šta priznati bez otpora

Odbrana se ne dobija tako što se odbrani sve. Ovih šest priznaj odmah — svi su
već u [docs/05, sekcija 9](05-rezultati.md):

1. **Skup je sintetički.** Jezik nije uzorak stvarne prepiske.
2. **Prioritet i služba su definisani pravilima**, pa kod C tačnost prioriteta
   meri kvalitet izdvajanja propagiran kroz pravila.
3. **Jedan izvođač, 25 zahteva** u merenju ručne obrade.
4. **Jedan model u glavnom eksperimentu** (poređenje sa drugim postoji, ali kao
   dopuna).
5. **Drugi domen nije podešavan** — njegovih 0.787 je donja granica.
6. **Trošak razvoja nije u ekonomskoj analizi.**

Formulacija koja radi: *„To je ograničenje, navedeno je u radu pod brojem N, i
evo šta sam uradio da mu ograničim posledicu…"* — pa navedeš meru (sensitivity
analiza, prelomna tačka, ablacija, drugi domen).

---

## 13. Šta nikada ne reći

| Ne | Umesto toga |
|---|---|
| „Sistem je tačan 90%." | „Tačna odluka je 0.908 na test skupu od 240 sintetičkih zahteva, interval [0.871–0.942]." |
| „LLM ne može da odlučuje." | „LLM ne može da donese odluku koja zavisi od podataka koje ne vidi — a i kada ih vidi, dostiže 0.583 naspram 0.908 pravilima." |
| „Sistem je bezbedan od prompt injection-a." | „Na 15 parova, jedan napad je promenio ishod. Arhitektura je zaustavila ostale; detektor nije doprineo." |
| „Sistem je potpuno generičan." | „Prenos na drugi domen tražio je 0 izmenjenih linija u sloju obrade. Oba domena su iste vrste zadatka — trijaža slobodnog teksta." |
| „Ušteda je 85%." | „85% tekućih troškova obrade, pod pretpostavkama cene rada $10/h i 15 s provere; trošak razvoja nije uključen." |
| Ćutanje ili improvizacija na pitanje koje ne znaš | „To nisam merio. Mogu da kažem šta bih merio da odgovorim na to pitanje…" |

Poslednji red je najvažniji. **Nijedan broj koji nije proizveo izvršen kod ne
sme se izgovoriti na odbrani** — to je pravilo pod kojim je ceo rad rađen
([docs/04, pravilo 2](04-roadmap.md)) i ono važi i za usmeni deo.

---

## 14. Poslednja provera, dan pre

- [ ] `pytest` prolazi (226)
- [ ] `streamlit run app.py` radi, oba domena, sva tri sistema
- [ ] `.env` na mestu; rezervni plan bez mreže (Sistem A + screenshot-ovi)
- [ ] Figure u radu su iz poslednjeg prolaza (`20260811-193540` / `194430`)
- [ ] Znaš napamet tabelu iz sekcije 10
- [ ] Možeš da izgovoriš tabelu podele odgovornosti (3.2) bez slajda
- [ ] Znaš odgovor na A1, A2 i B1 bez razmišljanja
- [ ] Znaš odgovor na D5 (dev-time procena) — samo usmeno, nikad kao broj iz rada
- [ ] Znaš gde u repozitorijumu stoji svaki broj koji ćeš izgovoriti
