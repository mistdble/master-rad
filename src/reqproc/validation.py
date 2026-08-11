"""Deterministička provera izdvojenih podataka.

Ovaj modul je jedan od razloga zašto sistem ne veruje jezičkom modelu na reč.
Šta god model vrati, ovde se proverava prema domenskoj konfiguraciji:
da li kategorija postoji, da li su obavezna polja popunjena, da li su vrednosti
u dozvoljenom skupu i opsegu.

Rezultat je lista kodiranih nalaza (`ValidationIssue`), a ne izuzetak — obrada
se nastavlja, a nalazi utiču na confidence skor i na odluku o ljudskoj proveri.
"""

from __future__ import annotations

from typing import Any

from .config import DomainConfig, FieldSpec
from .models import IssueCode, ValidationIssue, ValidationResult


def _je_prazno(vrednost: Any) -> bool:
    """Nedostajuća vrednost: None, prazan tekst ili tekst od samih razmaka."""
    if vrednost is None:
        return True
    if isinstance(vrednost, str) and not vrednost.strip():
        return True
    return False


def _je_obavezno(spec: FieldSpec, category: str | None, fields: dict[str, Any]) -> bool:
    """Da li je polje obavezno u datom kontekstu.

    Pored bezuslovne obaveznosti postoji i uslovna: polje može biti obavezno
    samo za određene kategorije ili u zavisnosti od vrednosti drugog polja.
    """
    if spec.required:
        return True
    if not spec.required_when:
        return False

    for kljuc, vrednosti in spec.required_when.items():
        stvarna = category if kljuc == "category" else fields.get(kljuc)
        if stvarna is not None and stvarna in vrednosti:
            return True
    return False


def _kao_broj(vrednost: Any) -> float | None:
    """Pokušava da vrednost protumači kao broj. Vraća None ako ne uspe.

    Model ume da vrati količinu kao tekst ("6" ili "6 kom"), pa se blaga
    konverzija radi ovde umesto da se zahtev odbaci.
    """
    if isinstance(vrednost, bool):
        return None
    if isinstance(vrednost, (int, float)):
        return float(vrednost)
    if isinstance(vrednost, str):
        ocisceno = vrednost.strip().replace(",", ".")
        try:
            return float(ocisceno)
        except ValueError:
            return None
    return None


def _proveri_vrednost(spec: FieldSpec, vrednost: Any) -> list[ValidationIssue]:
    """Provera tipa, dozvoljenog skupa i opsega za jedno popunjeno polje."""
    nalazi: list[ValidationIssue] = []

    if spec.type == "enum":
        if spec.values and vrednost not in spec.values:
            nalazi.append(
                ValidationIssue(
                    code=IssueCode.INVALID_ENUM_VALUE,
                    severity="error",
                    field=spec.name,
                    message=(
                        f"Vrednost '{vrednost}' nije dozvoljena za polje '{spec.name}'. "
                        f"Dozvoljene: {spec.values}"
                    ),
                )
            )
        return nalazi

    if spec.type in ("number", "integer"):
        broj = _kao_broj(vrednost)
        if broj is None:
            nalazi.append(
                ValidationIssue(
                    code=IssueCode.WRONG_TYPE,
                    severity="error",
                    field=spec.name,
                    message=f"Polje '{spec.name}' treba da bude broj, a dobijeno je '{vrednost}'.",
                )
            )
            return nalazi

        if spec.type == "integer" and broj != int(broj):
            nalazi.append(
                ValidationIssue(
                    code=IssueCode.WRONG_TYPE,
                    severity="error",
                    field=spec.name,
                    message=f"Polje '{spec.name}' treba da bude ceo broj, a dobijeno je {broj}.",
                )
            )

        if spec.min is not None and broj < spec.min:
            nalazi.append(
                ValidationIssue(
                    code=IssueCode.OUT_OF_RANGE,
                    severity="error",
                    field=spec.name,
                    message=f"Polje '{spec.name}' = {broj} je ispod dozvoljenog minimuma {spec.min}.",
                )
            )
        if spec.max is not None and broj > spec.max:
            nalazi.append(
                ValidationIssue(
                    code=IssueCode.OUT_OF_RANGE,
                    severity="error",
                    field=spec.name,
                    message=f"Polje '{spec.name}' = {broj} je iznad dozvoljenog maksimuma {spec.max}.",
                )
            )

    return nalazi


def validate(
    config: DomainConfig,
    category: str | None,
    fields: dict[str, Any],
) -> ValidationResult:
    """Proverava kategoriju i izdvojena polja prema domenskoj konfiguraciji.

    Args:
        config: učitana domenska konfiguracija.
        category: kategorija koju je predložio klasifikator, ili None.
        fields: izdvojena polja (ime -> vrednost).

    Returns:
        `ValidationResult` sa listom nedostajućih polja i kodiranim nalazima.
        `is_complete` je True samo ako nijedno obavezno polje ne nedostaje.
    """
    nalazi: list[ValidationIssue] = []
    nedostaju: list[str] = []

    if category is None:
        nalazi.append(
            ValidationIssue(
                code=IssueCode.UNKNOWN_CATEGORY,
                severity="error",
                message="Kategorija nije određena.",
            )
        )
    elif category not in config.enums.categories:
        nalazi.append(
            ValidationIssue(
                code=IssueCode.UNKNOWN_CATEGORY,
                severity="error",
                message=(
                    f"Kategorija '{category}' nije definisana u domenu '{config.domain}'. "
                    f"Dozvoljene: {config.enums.categories}"
                ),
            )
        )

    for spec in config.fields:
        vrednost = fields.get(spec.name)

        if _je_prazno(vrednost):
            if _je_obavezno(spec, category, fields):
                nedostaju.append(spec.name)
                nalazi.append(
                    ValidationIssue(
                        code=IssueCode.MISSING_FIELD,
                        severity="error",
                        field=spec.name,
                        message=f"Nedostaje obavezan podatak: {spec.name}.",
                    )
                )
            continue

        nalazi.extend(_proveri_vrednost(spec, vrednost))

    return ValidationResult(
        is_complete=not nedostaju,
        missing_fields=nedostaju,
        issues=nalazi,
    )
