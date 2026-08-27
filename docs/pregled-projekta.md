# Pregled projekta — kratke beleške

> Lične beleške za brz pregled projekta, nisu deo teksta rada. Sav sadržaj je
> preuzet iz `docs/01`–`docs/05` i `results/` — ništa ovde nije novo u odnosu
> na ono što već stoji u dokumentaciji rada.

---

## Tema

Projektovanje i evaluacija generičkog sistema za automatizovanu obradu
tekstualnih zahteva primenom velikih jezičkih modela i agentske arhitekture,
sa primenom u industrijskom okruženju.

Sistem prima slobodno napisan tekstualni zahtev i vraća strukturiran,
validiran, objašnjiv rezultat obrade: vrsta zahteva, prioritet, nadležna
služba, sledeća akcija, i da li slučaj ide na ljudsku proveru.

Demonstracioni domen: nabavka materijala i rezervnih delova u industrijskom
sistemu. Drugi domen (IT podrška) služi kao dokaz generičnosti.

Status: v1.9.2, sve planirane faze (obavezne i opcione) završene, 226 testova.

---

## Arhitektura — dva sloja

- **Jezgro** (`src/reqproc/`, Python, ~4700 linija) — modeli, rule engine,
  validator, LLM interfejs, orkestrator. Ne menja se po domenu.
- **Konfiguracija** (`config/domains/*.yaml`) — kategorije, prioriteti,
  polja, pravila, službe, alati. Ovde živi sve što je specifično za domen.

Test (`test_domain_independence.py`) proverava da jezgro ne sadrži domenske
pojmove — mehanička provera, ne samo namera.

## Tri sistema koja se porede

| | A — rule-based | B — direktan LLM | C — agentski |
|---|---|---|---|
| Jezički model | ne | da (1 poziv) | da (1.02 poziva) |
| Alati nad referentnim podacima | da | ne | da |
| Deterministička pravila | da | ne | da |

Dizajn je dvofaktorski: A→C izoluje doprinos razumevanja teksta (isti
deterministički sloj), B→C izoluje doprinos determinističkog sloja (isti
prompt za izdvajanje). Sistem A koristi iste alate i pravila kao C — nije
slab baseline.

## Orkestracija

Sistem C je LangGraph graf od 8 čvorova, svaki čista funkcija. Dijagram toka
se generiše iz koda. Postoji `SimpleRunner` kao rezerva bez LangGraph
zavisnosti.

## Dataset — label-first metodologija

Oznake (kategorija, prioritet, kompletnost) se biraju pre teksta i izvode
pravilima domena; tek onda LLM formuliše rečenicu. Time se izbegava merenje
samo-konzistentnosti modela umesto tačnosti. Generator teksta je drugi model
od onog koji se evaluira.

Sastav: primarni domen 300 (dev 60 / test 240), drugi domen 80, adversarijalni
skup 15 parova.

---

## Glavni rezultat (test skup, n=240)

| | A | B | C |
|---|---|---|---|
| Kategorija | 0.988 | 0.887 | 1.000 |
| Prioritet | 0.787 | 0.283 | 0.933 |
| Služba | 0.804 | 0.346 | 0.971 |
| Izdvajanje (micro) | 0.731 | 0.884 | 0.853 |
| Tačna odluka | 0.654 | 0.133 | 0.908 |

95% CI (bootstrap) se ne preklapaju; McNemar značajan za sva tri para
(p < 0.01).

Sistemi B i C izdvajaju podatke podjednako dobro (B čak neznatno bolji), ali
se razilaze na poslovnim odlukama — pošto dele isti prompt, razlika je
pripisiva determinističkom sloju.

## Ablacija

Razlika između Sistema B i punog sistema (+0.775) razlaže se na:

- pristup činjenicama iz sistema — 58% (+0.450)
- deterministička primena pravila — 42% (+0.325)

## Generičnost — drugi domen

IT podrška (80 zahteva), uveden nad zamrznutim sistemom:

- 0 izmenjenih linija u sloju obrade zahteva
- 247 linija YAML konfiguracije
- tačna odluka 0.787 (bez ijednog podešavanja)

Prenos je otkrio i ispravio skrivenu pretpostavku u sloju merenja (ukucana
imena polja `item`/`catalog_id`) — posle ispravke rezultati primarnog domena
nepromenjeni.

## Otpornost na ubačena uputstva

15 parova (čist + napadnut zahtev, isti tačan odgovor): A 0/15, B 7/15, C
1/15 promenjenih ishoda. Arhitektura štiti (pravila umesto modela odlučuju o
prioritetu i rutiranju), ne detektor.

## Tehno-ekonomska analiza

Vreme ručne obrade 38.2 s (izmereno, 25 zahteva). Ušteda 85% pri sva tri
scenarija (100/1000/10000 zahteva mesečno). Prelomna tačka 5.7 s. Trošak
razvoja nije uključen.

---

## Ograničenja rada

1. Sintetički skup — jezik nije uzorak stvarne prepiske; ručni podskup
   planiran, nije urađen.
2. Prioritet i služba su definisani pravilima — tačnost prioriteta kod C
   meri kvalitet izdvajanja propagiran kroz pravila.
3. Jedan izvođač, 25 zahteva, u merenju ručne obrade.
4. Jedan LLM model u glavnom eksperimentu.
5. Drugi domen nije podešavan — 0.787 je donja granica.
6. Trošak razvoja nije u ekonomskoj analizi.

---

## Otvoreno za razgovor

- Termin odbrane.
- Da li nešto od sledećeg treba dodati pre odbrane: zaštita izdvajanja od
  teksta koji razbija entitet (jedina rupa iz adversarijalnog skupa), ručno
  pisan podskup dataseta, merenje ručne obrade sa više izvođača.
