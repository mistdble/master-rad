"""Apstrakcija nad jezičkim modelom.

Ceo ostatak sistema zna samo za `LLMProvider`. Nijedan drugi modul ne sme da
uvozi SDK provajdera — postoji test koji to proverava. Zahvaljujući tome model
ili čitav provajder mogu biti zamenjeni bez ijedne izmene u logici obrade,
što je nefunkcionalni zahtev N3 iz docs/01.

Provajder nikada ne podiže izuzetak zbog neuspeha modela. Neuspeh se vraća kao
`LLMResponse` sa popunjenim `error`, pa obrada može da nastavi i da slučaj
degradira u ljudsku proveru umesto da padne.
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, Field


class LLMResponse(BaseModel):
    """Odgovor modela zajedno sa svim što je potrebno za trag izvršenja."""

    parsed: Any | None = None
    text: str | None = None

    provider: str = ""
    model: str = ""
    tokens_in: int = 0
    tokens_out: int = 0
    # Deo ulaznih tokena koji je procitan iz kesa provajdera. Naplacuje se
    # znatno jeftinije, pa bez ovog podatka trosak ispada dvostruko veci.
    tokens_cached: int = 0
    duration_ms: float = 0.0

    attempts: int = 1
    first_try_valid: bool = True
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None

    def cost_usd(
        self,
        cena_ulaz_po_milion: float,
        cena_izlaz_po_milion: float,
        cena_kesiranog_po_milion: float | None = None,
    ) -> float:
        kesirano = self.tokens_cached if cena_kesiranog_po_milion is not None else 0
        svez = self.tokens_in - kesirano
        return (
            svez * cena_ulaz_po_milion
            + kesirano * (cena_kesiranog_po_milion or 0.0)
            + self.tokens_out * cena_izlaz_po_milion
        ) / 1_000_000


@runtime_checkable
class LLMProvider(Protocol):
    """Minimalan interfejs: strukturiran izlaz i običan tekst."""

    name: str
    model: str

    def complete_structured(
        self,
        *,
        instructions: str,
        user: str,
        schema: type[BaseModel],
        cache_key: str | None = None,
    ) -> LLMResponse:
        """Traži odgovor koji zadovoljava zadatu Pydantic šemu."""
        ...

    def complete_text(self, *, instructions: str, user: str) -> LLMResponse:
        """Traži običan tekstualni odgovor."""
        ...


class FieldEvidence(BaseModel):
    """Dokaz za jednu izdvojenu vrednost.

    Traži se doslovan citat iz zahteva. Ako citat ne postoji u ulaznom tekstu,
    vrednost je verovatno izmišljena i skor pouzdanosti se snižava. Ovo je
    najjeftinija provera protiv halucinacija koju sistem ima.
    """

    field: str = Field(description="Ime polja na koje se dokaz odnosi.")
    quote: str = Field(description="Doslovan isečak iz zahteva iz kog je vrednost pročitana.")
    confidence: float = Field(
        ge=0.0, le=1.0, description="Koliko je model siguran u ovu vrednost, od 0 do 1."
    )
