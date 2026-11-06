# AI Request Manager backend — Faza 3

Backend 0.4.0 za obradu poslovnih mejlova, uz postojeće reqproc jezgro master rada.
Tržišna validacija i stvarni pilot još nisu završeni. Svi nacrti čekaju odobrenje;
ovo izdanje ne šalje mejlove.

## Funkcije

- PostgreSQL i SQLite, četiri Alembic migracije i kontrola verzije šeme.
- Firme, korisnici, uloge admin/operator/viewer, Argon2id lozinke, opozive sesije
  i API ključevi, evidencija prijava i administrativnih radnji.
- Prijem zahteva, trajni red poslova, poseban radnik, lease/heartbeat, ograničeni retry,
  oporavak posle pada i odbijanje starog rezultata.
- Verzionisana konfiguracija po firmi; svaki posao čuva snapshot pravila.
- business_email.yaml sa pet kategorija, bez demonstracionih inventara.
- AI nacrti na srpskom i engleskom, dnevne rezervacije poziva/budžeta i token evidencija.
- Microsoft Graph read-only prijem sa delta kursorom i deduplikacijom.
- Poslovni aplikacioni režim i lični Outlook delegated režim; Windows DPAPI štiti keš.
- Health/readiness, metrike, proba rezervne kopije/obnove, Docker Compose i CI konfiguracija.

## Lokalno pokretanje na ovom Windows projektu

Iz source/master-rad-full/backend, u Python 3.12 projektnom okruženju:

~~~powershell
python -m pip install -c constraints.txt -r requirements-dev.txt
python -m scripts.local_postgres init
python -m uvicorn arm_api.main:create_app --factory --env-file .env --host 127.0.0.1 --port 8000
~~~

U drugom terminalu, sa istim direktorijumom i okruženjem:

~~~powershell
python -m arm_api.worker --env-file .env
~~~

Init koristi instalirane PostgreSQL 18 binarne fajlove, projektnu instancu
127.0.0.1:55433 i bazu ai_request_manager. Ne menja ranije instalirani Windows servis.
Postojeće lozinke i konfiguracija se ne resetuju pri ponavljanju.

Podešavanja i početni API ključ su u ignorisanom .env. Početna generisana prijava je
u .local-postgres/admin-logins.json, a PostgreSQL administratorske tajne posebno
u .local-postgres/admin.env. Otvori ih lokalno; ne šalji tajne u chat ili Git.

Dokumentacija: http://127.0.0.1:8000/docs. Koristi jedan način prijave:
X-API-Key ili bearer token dobijen sa POST /v1/auth/login. Oba istovremeno se odbijaju.
ARM_CREDENTIALS_JSON služi samo eksplicitnom bootstrap-u; nije runtime rezervni put
za autentifikaciju ili reaktivaciju opozvanog ključa.

Instanca i radnik nisu postavljeni za automatsko pokretanje posle restarta Windows-a:

~~~powershell
python -m scripts.local_postgres status
python -m scripts.local_postgres stop
python -m scripts.local_postgres start
~~~

Druga firma može se otvoriti eksplicitno kroz scripts.provision_organization.
Početna prijava se čuva u ignorisanom onboarding fajlu. Obični administrator firme
ne može kroz HTTP da kreira druge firme.

## Pristup i tok

| Uloga | Mogućnosti |
|---|---|
| viewer | Pregled svojih zahteva, audita i poslova |
| operator | Pregled, prijem, pokretanje, izmena i odobrenje |
| admin | Sve navedeno, korisnici, uloge, konfiguracija, kvote i bezbednosna evidencija |

Lozinke su Argon2id otisci; nasumične sesije i API ključevi čuvaju se samo kao hash.
Deaktiviranje korisnika opoziva njegove sesije i ključeve. Ponovna aktivacija ih ne
vraća. Uloge se proveravaju pri svakom zahtevu; poslednji administrator je zaštićen.
Postoji osnovno ograničenje neuspešnih prijava; produkcija zahteva i spoljašnji
rate limit i HTTPS. Ne postoje javna registracija, email reset lozinke ili MFA.

1. POST /v1/requests: external_id, subject, text. Isti ponovljeni unos vraća isti zahtev,
   a različit sadržaj pod istim identifikatorom daje 409.
2. POST /v1/requests/{id}/process vraća 202 i trajno upisuje posao.
3. GET /v1/requests/{id} i /job: queued → processing → awaiting_review ili retry_wait/failed.
4. POST /v1/requests/{id}/review: decision revise/approve, draft i trenutni expected_version.
5. GET /v1/requests/{id}/audit: radnja, operater/radnik i verzija.

Sve radnje primenjuju obim proverene firme. Nema HTTP operacije slanja mejlova.

## Konfiguracija i AI

GET /v1/configuration/template vraća poslovni predložak. GET /v1/configuration vraća
trenutnu verziju. Admin menja profil sa PUT /v1/configuration uz expected_version,
document, reply_language sr/en, reply_signature, draft_mode template/ai i dnevne limite.

Konfiguracioni API ne prihvata proizvoljne fajlove, referentne alate ili regularne
izraze. Prompt putanje određuje servis. Posao čuva neizmenjiv snapshot, a domenska
verzija uključuje digest radi razdvajanja schema keša. Stvarni podaci i pravila firme
zahtevaju zasebno pilot podešavanje.

ARM_PROCESSOR=rule_based je podrazumevan, bez modelskog troška. Za AI eksplicitno
podesi ARM_PROCESSOR=openai i OPENAI_API_KEY u okruženju radnika, te draft_mode=ai
u profilu firme. Master .env je drugi fajl i ne učitava se automatski.
Budžetski adapter trenutno prihvata gpt-5-mini i njegov registrovani snapshot;
novi model zahteva pregled cena i limita, bez automatske zamene.

Pre svakog poziva proveravaju se lease, aktivna firma, dnevni broj poziva i budžet.
Rezervacija je 0,02 USD po pozivu, bez refundacije pri neizvesnom prekidu. Podrazumevano
50 poziva i 1 USD rezervacija po UTC danu i firmi. /v1/usage daje tokene i procenu.
Ulaz adaptera je ograničen na 60.000 bajtova, izlaz na 1.200 tokena, Responses store=false.
Rezervacija nije stvarno naplaćen iznos niti ugovorna garancija ukupnog računa.
Provider-side limiti i produkcioni alarmi ostaju operativni korak.

Nacrt ne znači rešenu prijavu, izdato pravo ili potvrđen poslovni nalog.
Dva sintetička live primera ne potvrđuju kvalitet na stvarnim podacima kupaca.

## Oporavak i nadzor

Podrazumevano: 3 pokušaja po ručnom krugu, lease 60 s, rok prihvatanja 180 s,
retry 5 pa 10 s. Podesivo kroz ARM_JOB_MAX_ATTEMPTS, ARM_JOB_LEASE_SECONDS,
ARM_JOB_TIMEOUT_SECONDS i ARM_JOB_RETRY_SECONDS.

PostgreSQL koristi FOR UPDATE SKIP LOCKED; token i verzija štite objavu rezultata.
Rok ne ubija blokiranu Python funkciju; za takav slučaj potreban je drugi radnik
ili restart/nadzor procesa. Pad posle modelskog odgovora, a pre upisa, može ponoviti
naplaćeni poziv. Oporavak nije garancija jednog modelskog poziva ili budućeg slanja.

Bez aktivnog radnika posao ostaje sačuvan u redu. /health proverava bazu, /ready
traži skoriji heartbeat radnika. /v1/metrics i /v1/usage su pregledi konkretne firme.

## Outlook

Videti [OUTLOOK-POVEZIVANJE.md](OUTLOOK-POVEZIVANJE.md).
Stvarni pristup nije potvrđen dok nisu dostupni registracija aplikacije, Client ID
i uspešna Microsoft prijava. Lični nalog ne potvrđuje poslovna zajednička sandučeta.

Konektor čita nove poruke; poruka, posao i delta kursor potvrđuju se u istoj transakciji.
HTML postaje tekst, prilozi se ne izvršavaju. Preduga/nepotpuna poruka ostaje za ručni
pregled originala, bez tihog slanja odsečenog teksta modelu.

## Docker

~~~powershell
python -m scripts.prepare_compose_secrets
docker compose up --build -d api worker
~~~

Compose ima PostgreSQL 18, migrator, početni bootstrap, API i radnika. Koristi drugi
volume i tri DB naloga: administrator, migrator i runtime. Runtime nema vlasništvo
nad šemom ni DDL prava; ovo se proverava zasebnom CI probom. API je samo na localhost-u.
Tajne su montirane iz ignorisanih fajlova, bez uključivanja u image ili Git.
Docker API ključ je u .local-postgres/compose/bootstrap-credentials.json; ovo je drugo
okruženje od Windows baze na 55433. OpenAI secret je prazan, a režim rule_based.
Lični delegated keš nije podržan u ovom Linux image-u.

Docker nije pronađen na lokalnom Windows PATH-u. Stvarni build i rad treba potvrditi
CI rezultatom, ne postojanjem fajlova. Docker compose down zaustavlja okruženje;
uklanjanje volumena briše njegove podatke.

## Migracije, kopije i testovi

Migracije do 0004_commercial su eksplicitne; API pri startu ne izvršava DDL.
Init lokalne instance već primenjuje migracije. Stara SQLite šema bez Alembic verzije
ne preuzima se automatski.

Scripts.verify_backup pravi dump projektne public šeme, obnavlja ga u novu bazu
i poredi otisak svih redova. Kopija ostaje u .local-postgres/backups; privremena baza
se uklanja. Ovo nije zakazan backup niti politika udaljenog čuvanja.

~~~powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
python -m pytest -q
python -c "from dotenv import load_dotenv; load_dotenv('.env', override=True); import pytest; raise SystemExit(pytest.main(['-q','--database=postgres']))"
~~~

PostgreSQL testovi koriste izdvojene nasumične šeme. Scripts.verify_live_ai je
zasebna plaćena proba sa najviše šest poziva, samo sintetički mejlovi. Dijagnostika
verify_local_postgres gasi/pokreće samo projektnu instancu; koristiti razvojno okruženje.

Dokazi i aktuelan status su u izveštaju Faze 3. Ostaju stvarna Outlook prijava,
poslovne dozvole, realni pilot, operativna pravila čuvanja, dashboard Faze 4 i
potvrda spremnosti za produkciju.
