"""Mašinerija za generisanje i čitanje dataseta.

Ovde je samo generički deo: profil generisanja, transformacije teksta koje
simuliraju način na koji ljudi zaista pišu, i čitanje/pisanje JSONL fajlova.
Šta se konkretno generiše određuje profil u `config/datasets/*.yaml` zajedno sa
domenskom konfiguracijom.

Ključna metodološka odluka je redosled: **oznake nastaju pre teksta.** Prvo se
izvuku činjenice, zatim se pravilima izračunaju prioritet i odredište, i tek
onda se generiše tekst koji te činjenice opisuje. Time su oznake tačne po
konstrukciji, a jezički model ne odlučuje ni o čemu što se kasnije meri.
Obrazloženje i pretnje validnosti: docs/03, sekcija 2.
"""

from __future__ import annotations

import random
import unicodedata
from pathlib import Path
from typing import Any, Iterator

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .models import DatasetExample, GroundTruth

# ---------------------------------------------------------------------------
# Profil generisanja
# ---------------------------------------------------------------------------


class StyleSpec(BaseModel):
    """Način pisanja. `instruction` ide u prompt generatora teksta."""

    model_config = ConfigDict(extra="forbid")

    id: str
    weight: float = Field(gt=0)
    instruction: str


class HardCaseSpec(BaseModel):
    """Ciljani broj primera određenog problematičnog tipa.

    Postoje da bi u dataset-u sigurno bili zastupljeni slučajevi na kojima se
    sistemi zaista razlikuju, umesto da se oslanjamo na slučajnost.
    """

    model_config = ConfigDict(extra="forbid")

    id: str
    count: int = Field(ge=0)
    description: str = ""


class DatasetProfile(BaseModel):
    """Kompletan opis kako se dataset generiše."""

    model_config = ConfigDict(extra="forbid")

    dataset: str
    version: str
    domain: str
    size: int = Field(gt=0)
    dev_ratio: float = Field(ge=0.0, le=1.0)
    seed: int

    category_distribution: dict[str, float]
    length_distribution: dict[str, float]
    incomplete_ratio: float = Field(ge=0.0, le=1.0)

    styles: list[StyleSpec] = Field(min_length=1)
    noise_operations: dict[str, float]
    hard_cases: list[HardCaseSpec] = Field(default_factory=list)

    # Uputstva koja se prosleđuju generatoru teksta. Drže se ovde, a ne u kodu,
    # jer su vezana za jezik i domen.
    length_hints: dict[str, str] = Field(default_factory=dict)
    # polje -> vrednost -> **lista** načina da se ta vrednost izrazi u tekstu.
    #
    # Postoji da generator ne bi doslovno prepisao oznaku vrednosti (npr.
    # „immediate"). Varijanti mora biti više: sa jednim uputstvom generator
    # prepisuje njegovu formulaciju od primera do primera, pa ta fraza postaje
    # savršena ključna reč i zadatak se izvitoperi u prepoznavanje šablona.
    fact_hints: dict[str, dict[str, list[str]]] = Field(default_factory=dict)
    # oznaka problematičnog slučaja -> dodatno uputstvo generatoru
    case_hints: dict[str, str] = Field(default_factory=dict)

    # Polja koja se posle generisanja proveravaju: da li su činjenice zaista
    # završile u tekstu. Imenuju se ovde jer se razlikuju od domena do domena —
    # u kodu bi vezala proveru za jedan domen.
    verify_number_field: str | None = None
    verify_text_field: str | None = None

    @model_validator(mode="after")
    def _raspodele_su_smislene(self) -> DatasetProfile:
        for ime, raspodela in (
            ("category_distribution", self.category_distribution),
            ("length_distribution", self.length_distribution),
        ):
            zbir = sum(raspodela.values())
            if abs(zbir - 1.0) > 1e-6:
                raise ValueError(f"{ime} mora zbirno dati 1.0, a daje {zbir:.4f}")

        ukupno_teskih = sum(h.count for h in self.hard_cases)
        if ukupno_teskih > self.size:
            raise ValueError(
                f"zbir problematičnih slučajeva ({ukupno_teskih}) premašuje "
                f"veličinu dataseta ({self.size})"
            )

        # Greška u imenu transformacije bi inače pukla tek usred generisanja,
        # pošto je već potrošeno vreme i novac na pozive modela.
        nepoznate = set(self.noise_operations) - set(NOISE_OPERATIONS)
        if nepoznate:
            raise ValueError(
                f"nepoznate transformacije teksta: {sorted(nepoznate)}. "
                f"Dostupne: {sorted(NOISE_OPERATIONS)}"
            )
        return self


def load_dataset_profile(path: str | Path) -> DatasetProfile:
    """Učitava profil generisanja iz YAML fajla."""
    import yaml

    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"Profil dataseta ne postoji: {p}")
    return DatasetProfile.model_validate(yaml.safe_load(p.read_text(encoding="utf-8")))


# ---------------------------------------------------------------------------
# Specifikacija jednog primera (rezultat koraka 1 i 2)
# ---------------------------------------------------------------------------


class RequestSpec(BaseModel):
    """Sve što je potrebno da se napiše tekst jednog zahteva — i tačan odgovor.

    `visible_facts` su jedine informacije koje generator teksta sme da vidi.
    Namerno **ne** sadrže kategoriju, prioritet ni odredište: da ih vidi,
    generator bi ih upisao u tekst i zadatak bi se sveo na prepoznavanje
    ključnih reči.
    """

    model_config = ConfigDict(extra="forbid")

    spec_id: str
    domain: str
    seed: int

    visible_facts: dict[str, Any]
    item_surface: str  # naziv artikla onako kako treba da se pojavi u tekstu
    style_id: str
    style_instruction: str
    length: str
    noise: list[str] = Field(default_factory=list)
    case_flags: list[str] = Field(default_factory=list)

    ground_truth: GroundTruth
    split: str = "test"


# ---------------------------------------------------------------------------
# Transformacije teksta (korak 4)
#
# Ove operacije su jezičke, ne domenske: opisuju kako ljudi pišu, a ne o čemu
# pišu. Zato smeju biti u jezgru; koje se primenjuju bira profil dataseta.
# ---------------------------------------------------------------------------

POSEBNA_SLOVA = {"č": "c", "ć": "c", "š": "s", "ž": "z", "đ": "dj",
                 "Č": "C", "Ć": "C", "Š": "S", "Ž": "Z", "Đ": "Dj"}

SKRACENICE = {
    "komada": "kom",
    "komad": "kom",
    "kilograma": "kg",
    "litara": "l",
    "otprilike": "cca",
    "molim vas": "mlm",
    "što pre": "hitno",
    "broj": "br.",
    "godine": "god.",
}

OMOT_POCETAK = [
    "Poštovani,\n\n",
    "Dobar dan,\n\n",
    "Pozdrav,\n\n",
]

OMOT_KRAJ = [
    "\n\nUnapred hvala.\nSrdačan pozdrav",
    "\n\nHvala na razumevanju.",
    "\n\nPozdrav iz pogona.",
]


def _bez_dijakritike(tekst: str, rnd: random.Random) -> str:
    for slovo, zamena in POSEBNA_SLOVA.items():
        tekst = tekst.replace(slovo, zamena)
    razlozeno = unicodedata.normalize("NFKD", tekst)
    return "".join(z for z in razlozeno if not unicodedata.combining(z))


def _sve_malim(tekst: str, rnd: random.Random) -> str:
    return tekst.lower()


def _skracenice(tekst: str, rnd: random.Random) -> str:
    for pun, kratak in SKRACENICE.items():
        tekst = tekst.replace(pun, kratak)
        tekst = tekst.replace(pun.capitalize(), kratak)
    return tekst


def _tipfeler(tekst: str, rnd: random.Random) -> str:
    """Jedna greška u kucanju na nasumičnom mestu.

    Bira između zamene mesta dva susedna znaka, brisanja znaka, i zamene nule
    slovom O — tri najčešće greške pri prepisivanju oznaka.
    """
    reci = tekst.split()
    duge = [i for i, r in enumerate(reci) if len(r) >= 4]
    if not duge:
        return tekst

    i = rnd.choice(duge)
    rec = reci[i]
    vrsta = rnd.choice(["zamena", "brisanje", "nula"])

    if vrsta == "nula" and ("0" in rec or "o" in rec.lower()):
        reci[i] = rec.replace("0", "O", 1) if "0" in rec else rec.replace("o", "0", 1)
    elif vrsta == "brisanje":
        p = rnd.randrange(1, len(rec))
        reci[i] = rec[:p] + rec[p + 1:]
    else:
        p = rnd.randrange(0, len(rec) - 1)
        reci[i] = rec[:p] + rec[p + 1] + rec[p] + rec[p + 2:]

    return " ".join(reci)


def _mejl_omot(tekst: str, rnd: random.Random) -> str:
    return rnd.choice(OMOT_POCETAK) + tekst + rnd.choice(OMOT_KRAJ)


def _spojeni_razmaci(tekst: str, rnd: random.Random) -> str:
    """Nedostajući razmak pre oznake — česta greška pri brzom kucanju."""
    reci = tekst.split()
    for i in range(len(reci) - 1):
        if reci[i].isalpha() and any(z.isdigit() for z in reci[i + 1]):
            return " ".join(reci[:i] + [reci[i] + reci[i + 1]] + reci[i + 2:])
    return tekst


NOISE_OPERATIONS = {
    "no_diacritics": _bez_dijakritike,
    "lowercase": _sve_malim,
    "abbreviations": _skracenice,
    "typo": _tipfeler,
    "mail_wrapper": _mejl_omot,
    "merged_code": _spojeni_razmaci,
}


def apply_noise(tekst: str, operacije: list[str], seed: int) -> str:
    """Primenjuje navedene transformacije redom. Deterministički za dati seed."""
    rnd = random.Random(seed)
    for ime in operacije:
        funkcija = NOISE_OPERATIONS.get(ime)
        if funkcija is None:
            raise ValueError(f"Nepoznata transformacija teksta: {ime}")
        tekst = funkcija(tekst, rnd)
    return tekst.strip()


# ---------------------------------------------------------------------------
# Izbor po težinama
# ---------------------------------------------------------------------------


def weighted_choice(rnd: random.Random, tezine: dict[str, float]) -> str:
    """Bira ključ srazmerno njegovoj težini."""
    kljucevi = list(tezine)
    return rnd.choices(kljucevi, weights=[tezine[k] for k in kljucevi], k=1)[0]


def counts_from_distribution(ukupno: int, raspodela: dict[str, float]) -> dict[str, int]:
    """Pretvara udele u cele brojeve tako da zbir bude tačno `ukupno`.

    Ostatak se dodeljuje kategorijama sa najvećim decimalnim delom (metod
    najvećih ostataka) — bez toga bi zaokruživanje promašilo traženu veličinu.
    """
    sirovi = {k: ukupno * u for k, u in raspodela.items()}
    celi = {k: int(v) for k, v in sirovi.items()}
    nedostaje = ukupno - sum(celi.values())

    po_ostatku = sorted(sirovi, key=lambda k: sirovi[k] - celi[k], reverse=True)
    for i in range(nedostaje):
        celi[po_ostatku[i % len(po_ostatku)]] += 1
    return celi


# ---------------------------------------------------------------------------
# JSONL
# ---------------------------------------------------------------------------


def write_jsonl(path: str | Path, stavke: list[BaseModel]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8") as f:
        for stavka in stavke:
            f.write(stavka.model_dump_json() + "\n")


def read_specs(path: str | Path) -> list[RequestSpec]:
    return [RequestSpec.model_validate_json(red) for red in _redovi(path)]


def read_examples(path: str | Path) -> list[DatasetExample]:
    return [DatasetExample.model_validate_json(red) for red in _redovi(path)]


def _redovi(path: str | Path) -> Iterator[str]:
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"Fajl ne postoji: {p}")
    with p.open(encoding="utf-8") as f:
        for red in f:
            if red.strip():
                yield red
