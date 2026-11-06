# Povezivanje test Outlook naloga

Lični Outlook nalog može da proveri prijem, razvrstavanje, dopunu i nacrte. Poslovne
dozvole i zajednička sandučeta proveravaju se posebno u Microsoft 365 pilotu.
Konektor ovog izdanja samo čita poruke; ne šalje, ne briše i ne označava ih kao pročitane.

## Lični Outlook nalog — trenutni test

Potreban je nalog koji si napravio i **registracija naše aplikacije** kod Microsofta.
Sama adresa i lozinka nisu dovoljne za pristup Graph API-ju.

1. U [Microsoft Entra centru](https://entra.microsoft.com/) otvori **App registrations → New registration**.
2. Naziv: **AI Request Manager Test**. Izaberi tip koji dozvoljava **Personal Microsoft accounts**
   (ili organizacione i lične naloge ako isti app želiš kasnije za obe vrste).
3. U **Authentication → Advanced settings** uključi **Allow public client flows**.
4. U **API permissions → Microsoft Graph → Delegated permissions** dodaj **Mail.Read**.
   Za ovaj test ne treba Mail.Send ni Mail.ReadWrite. Prijava se izvršava kod Microsofta,
   a MSAL vodi obnovu sesije; aplikacija ne traži lozinku naloga.
5. Kopiraj **Application (client) ID** iz pregleda aplikacije. To je identifikator
   aplikacije; nije adresa sandučeta, Object ID ili lozinka. Ne pravi client secret za ovaj režim.

Registracija zahteva Entra tenant i odgovarajuće pravo. Ako centar ne dozvoli
registraciju, potrebno je prvo omogućiti pristup Entra/Azure okruženju ili koristiti
organizaciju koja može da registruje aplikaciju. Ne podrazumevamo da novi Outlook
nalog automatski ima taj pristup. [Zvanični preduslovi](https://learn.microsoft.com/en-us/graph/auth-register-app-v2).

U lokalni, ignorisani `backend/.env` dodaj:

```dotenv
ARM_MS_AUTH_MODE=delegated
ARM_MS_ORGANIZATION_ID=demo
ARM_MS_CLIENT_ID=identifikator-registrovane-aplikacije
```

Postojeće podatke baze i pristupne ključeve sačuvaj. Lozinka Outlook naloga ne ide u ovaj fajl ili chat.
`demo` je lokalna firma projekta, a ne Microsoft tenant ID.

Iz `backend`, sa projektnim Python okruženjem:

```powershell
python -m scripts.login_outlook begin
```

Komanda vraća Microsoft adresu za prijavu i kratki korisnički kod. Otvori prikazanu
Microsoft adresu, unesi kod i prijavi se **test nalogom**, pa pokreni:

```powershell
python -m scripts.login_outlook complete
python -m scripts.poll_microsoft365 --once
```

Ne objavljuj tokene, privatni device_code ili keš prijave. Keš se čuva pod
`.local-postgres` i na Windows-u je zaštićen DPAPI-jem za trenutnog Windows korisnika.
Izabrani nalog vezuje se eksplicitno; konektor neće preći na drugi nalog iz keša.
Za ovaj lični režim podržan je Windows; Linux/Docker keš lične prijave još nije
konfigurisan. Poslovni režim u nastavku ne koristi ovaj korisnički keš.

Prvo pokretanje čita nove poruke od trenutka početka; prethodni inbox se ne uvozi
automatski. Nakon prvog pokretanja pošalji sebi sintetičku test poruku kroz Outlook,
pa ponovi `--once`. Za stalni prijem izostavi `--once`, a za obradu pokreni i radnika.
Ovaj postupak nije još izvršen nad stvarnim nalogom dok nema Client ID-a i prijave.

## Poslovni Microsoft 365 pilot

Poslovni servis podržava aplikacioni client-credentials režim: `ARM_MS_AUTH_MODE=application`.
Potreban je Exchange Online mailbox, registrovana aplikacija, administratorski
odobren Mail.Read pristup i ograničenje pristupa na dogovoreno test sanduče.
Preporučuje se precizno ograničenje kroz Exchange Application RBAC; široka Entra
dozvola i RBAC zajedno mogu proširiti efektivni pristup, pa administrator treba da
proveri konačni obim. [Microsoft uputstvo](https://learn.microsoft.com/en-us/exchange/permissions-exo/application-rbac).

Podešavanja: `ARM_MS_ORGANIZATION_ID`, `ARM_MS_MAILBOX`, `ARM_MS_TENANT_ID`,
`ARM_MS_CLIENT_ID`, `ARM_MS_CLIENT_SECRET` u lokalnom okruženju/menadžeru tajni.
Client secret se ne upisuje u Git. Za produkciju razmotriti sertifikat umesto dugotrajnog secret-a.
Ove poslovne dozvole nisu potvrđene testiranjem ličnog Outlook naloga.

Delta kursori se čuvaju atomarno sa primljenim zahtevima i redom poslova. API
429 poštuje Retry-After; istek kursora 410 zahteva pregled i eksplicitni oporavak,
bez automatskog preskakanja istorije. Prilozi se samo označavaju, ne izvršavaju niti
obrađuju. Preduga poruka ide u ručni pregled originala.

Izvori: [MSAL prijava](https://learn.microsoft.com/en-us/entra/msal/python/getting-started/acquiring-tokens),
[delta poruke](https://learn.microsoft.com/en-us/graph/delta-query-messages),
[šifrovan MSAL keš](https://github.com/AzureAD/microsoft-authentication-extensions-for-python).
