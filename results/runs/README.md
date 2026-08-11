# Zapisi pokretanja

Svaki direktorijum je jedno pokretanje jednog sistema i sadrži tri fajla:

| Fajl | Sadržaj |
|---|---|
| `manifest.json` | verzija skupa, konfiguracije i promptova, model i parametri, seed, datum, git commit |
| `predictions.jsonl` | jedan red po zahtevu: tekst, tačan odgovor, predviđanje i ocena |
| `metrics.json` | agregirane metrike, intervali poverenja, risk–coverage krive, efikasnost |

Metrike se mogu preračunati bez ijednog poziva modela:

```bash
python scripts/recompute_metrics.py
```

## Šta je koje pokretanje

| Prefiks | Skup | Svrha |
|---|---|---|
| `20260811-170956` | nabavka, **dev** (60) | podešavanje pre zamrzavanja; jedina izmena bila je uvođenje politike klasifikacije |
| `20260811-171250` | nabavka, **test** (240) | prvi prolaz glavnog eksperimenta; koristi se kao ponavljanje pri merenju varijanse |
| `20260811-174358` | IT podrška (80) | prvi prolaz drugog domena, pre ispravke sloja merenja — zadržan kao trag |
| `20260811-193540` | nabavka, **test** (240) | **glavni prijavljeni rezultat** |
| `20260811-194430` | IT podrška (80) | **prijavljeni rezultat drugog domena** |

Prijavljuju se prolazi iz revidirane verzije koda (`193540` i `194430`). Raniji
prolazi se čuvaju jer nose merenje varijanse i trag razvoja; brisanje izvršenih
rezultata ne bi bilo u skladu sa zahtevom reproduktivnosti.

Razlika između dva prolaza kroz test skup opisana je u
[docs/05-rezultati.md](../../docs/05-rezultati.md), sekcija 8.
