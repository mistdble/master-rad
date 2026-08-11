"""Dinamičko sastavljanje Pydantic šeme za strukturirani izlaz.

Polja koja model treba da izdvoji dolaze iz domenske konfiguracije, pa se šema
ne može napisati unapred — morala bi da nabroji polja jednog domena i time
veže jezgro za njega. Zato se gradi u vreme izvršavanja iz `DomainConfig`.

Ovo je jedina „napredna" konstrukcija u projektu i ima jasno opravdanje:
alternativa (slobodan JSON pa ručna provera) izgubila bi strogu validaciju koju
provajder radi na svojoj strani, i vratila bi nas na parsiranje teksta.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, create_model

from ..config import DomainConfig, FieldSpec
from ..models import Extraction
from .base import FieldEvidence

# Tipovi iz konfiguracije prevedeni u Python tipove.
# Datum ostaje tekst: model pouzdanije vraća ISO niz nego pravi datumski tip,
# a pretvaranje i proveru radi validator.
OSNOVNI_TIPOVI: dict[str, Any] = {
    "string": str,
    "number": float,
    "integer": int,
    "date": str,
    "boolean": bool,
}


def _tip_polja(spec: FieldSpec) -> Any:
    if spec.type == "enum":
        return Literal[tuple(spec.values or [])]
    return OSNOVNI_TIPOVI[spec.type]


def _opis(spec: FieldSpec) -> str:
    opis = spec.description.strip() or f"Vrednost polja {spec.name}."
    return opis + " Ako podatak nije naveden u zahtevu, vrati null."


# Šeme se pamte po domenu i verziji. Pydantic modeli nisu heširajući, pa se
# ne može koristiti obično keširanje po argumentu.
_KES: dict[tuple[str, str], type[BaseModel]] = {}


def build_extraction_model(config: DomainConfig) -> type[BaseModel]:
    """Gradi šemu za izdvajanje podataka iz jednog domena.

    Sva polja su obavezna i dopuštaju `null`. Tako provajder može da koristi
    strogi režim strukturiranog izlaza, a odsustvo podatka ostaje eksplicitno
    umesto da polje jednostavno nedostaje.
    """
    kljuc = (config.domain, config.version)
    if kljuc in _KES:
        return _KES[kljuc]

    polja: dict[str, Any] = {}

    for spec in config.fields:
        polja[spec.name] = (
            _tip_polja(spec) | None,
            Field(description=_opis(spec)),
        )

    polja["category"] = (
        Literal[tuple(config.enums.categories)] | None,
        Field(description=(
            "Vrsta zahteva. Obavezno jedna od ponuđenih vrednosti. "
            "Ako se ne može odrediti, vrati null."
        )),
    )
    polja["evidence"] = (
        list[FieldEvidence],
        Field(description=(
            "Za svako polje koje si popunio navedi doslovan isečak iz zahteva "
            "iz kog si vrednost pročitao i koliko si siguran."
        )),
    )

    model = create_model(f"Extraction_{config.domain}", **polja)
    _KES[kljuc] = model
    return model


def build_classification_model(config: DomainConfig) -> type[BaseModel]:
    """Uska šema samo za ponovno svrstavanje u kategoriju.

    Koristi se kada prvi poziv vrati kategoriju van dozvoljenog skupa. Drugi
    poziv je fokusiran i jeftin — ne ponavlja izdvajanje, nego samo bira iz
    liste, uz mogućnost da prizna da nijedna ne odgovara.
    """
    kljuc = (config.domain, config.version + "+classify")
    if kljuc in _KES:
        return _KES[kljuc]

    model = create_model(
        f"Classification_{config.domain}",
        category=(
            Literal[tuple(config.enums.categories)] | None,
            Field(description="Jedna od ponuđenih kategorija, ili null ako nijedna ne odgovara."),
        ),
        rationale=(str, Field(description="Jedna rečenica obrazloženja.")),
    )
    _KES[kljuc] = model
    return model


def build_policy_model(config: DomainConfig) -> type[BaseModel]:
    """Uska šema samo za poslovnu odluku, bez ponovnog izdvajanja podataka.

    Koristi se u ablaciji u kojoj model odlučuje **pošto je već dobio činjenice
    iz informacionog sistema**. Bez te varijante ne bi se moglo razlikovati
    „modelu nedostaju pravila" od „modelu nedostaju podaci".
    """
    kljuc = (config.domain, config.version + "+policy")
    if kljuc in _KES:
        return _KES[kljuc]

    model = create_model(
        f"Policy_{config.domain}",
        priority=(
            Literal[tuple(config.enums.priorities)],
            Field(description="Poslovni prioritet, na osnovu svih raspoloživih činjenica."),
        ),
        department=(
            Literal[tuple(config.enums.departments)],
            Field(description="Služba kojoj zahtev treba proslediti."),
        ),
        next_action=(str, Field(description="Jedna rečenica: šta je sledeći korak.")),
        rationale=(str, Field(description="Kratko obrazloženje odluke.")),
    )
    _KES[kljuc] = model
    return model


def build_decision_model(config: DomainConfig) -> type[BaseModel]:
    """Šema za sistem koji **sve** odluke prepušta modelu (Sistem B).

    Proširuje šemu izdvajanja poljima koja u agentskom sistemu izračunavaju
    deterministička pravila. Upravo ta razlika je predmet poređenja: da li je
    bolje da poslovnu odluku donese model ili kod.
    """
    kljuc = (config.domain, config.version + "+decision")
    if kljuc in _KES:
        return _KES[kljuc]

    osnovna = build_extraction_model(config)
    model = create_model(
        f"Decision_{config.domain}",
        __base__=osnovna,
        priority=(
            Literal[tuple(config.enums.priorities)],
            Field(description=(
                "Poslovni prioritet zahteva. Nije isto što i hitnost izražena u "
                "tekstu — proceni koliko je zahtev zaista važan za pogon."
            )),
        ),
        department=(
            Literal[tuple(config.enums.departments)],
            Field(description="Služba kojoj zahtev treba proslediti."),
        ),
        next_action=(
            str,
            Field(description="Jedna rečenica: šta je sledeći korak u obradi."),
        ),
    )
    _KES[kljuc] = model
    return model


def to_extraction(config: DomainConfig, parsed: BaseModel) -> Extraction:
    """Prevodi odgovor modela u interni oblik izdvojenih podataka."""
    podaci = parsed.model_dump()
    dokazi_sirovi = podaci.get("evidence") or []

    poznata = set(config.field_names)
    return Extraction(
        fields={k: v for k, v in podaci.items() if k in poznata and v is not None},
        evidence={d["field"]: d["quote"] for d in dokazi_sirovi if d["field"] in poznata},
        self_confidence={
            d["field"]: d["confidence"] for d in dokazi_sirovi if d["field"] in poznata
        },
    )


def category_of(parsed: BaseModel) -> str | None:
    return getattr(parsed, "category", None)
