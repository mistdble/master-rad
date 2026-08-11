"""Cene modela i parametri tehno-ekonomske analize.

Sve brojke koje ulaze u novčane račune drže se u `config/economics.yaml`, ne u
kodu. Razlog nije samo urednost: svaka vrednost mora imati vidljiv izvor, jer
se u radu mora razlikovati izmereno od pretpostavljenog. Model to zahteva kroz
obavezno polje `source`.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

Izvor = Literal["official", "measured", "assumption"]


class ModelPrice(BaseModel):
    """Cena jednog modela, po milionu tokena."""

    model_config = ConfigDict(extra="forbid")

    input_per_1m: float = Field(ge=0)
    output_per_1m: float = Field(ge=0)
    cached_input_per_1m: float | None = None
    source: Izvor
    # Datum provere cene. Cenovnici se menjaju, pa brojka bez datuma nije
    # upotrebljiva u radu.
    checked_on: date

    def cost(self, tokens_in: int, tokens_out: int, tokens_cached: int = 0) -> float:
        """Trošak poziva, uz zaseban obračun keširanog dela ulaza.

        Keširani ulaz se naplaćuje oko deset puta jeftinije. Izmereno na ovom
        zadatku: posle prvog poziva oko 96% ulaza dolazi iz keša, pa bi bez tog
        obračuna prijavljeni trošak bio otprilike dvostruko veći od stvarnog.
        """
        kesirano = min(max(tokens_cached, 0), tokens_in)
        cena_kesa = self.cached_input_per_1m if self.cached_input_per_1m is not None else self.input_per_1m
        svez = tokens_in - kesirano
        return (
            svez * self.input_per_1m + kesirano * cena_kesa + tokens_out * self.output_per_1m
        ) / 1_000_000


class TeaParams(BaseModel):
    """Parametri tehno-ekonomske analize.

    Vrednosti su namerno opcione i podrazumevano prazne. Analiza koja ih traži
    mora pasti sa jasnom porukom umesto da računa sa izmišljenim brojevima.
    """

    model_config = ConfigDict(extra="forbid")

    manual_processing_seconds: float | None = None
    review_seconds: float | None = None
    labour_cost_per_hour: float | None = None
    infrastructure_per_month: float | None = None
    scenarios_requests_per_month: list[int] = Field(default_factory=list)
    sensitivity_range: float = 0.5

    def missing(self) -> list[str]:
        """Imena parametara koji još nisu popunjeni."""
        return [
            ime
            for ime in (
                "manual_processing_seconds",
                "review_seconds",
                "labour_cost_per_hour",
                "infrastructure_per_month",
            )
            if getattr(self, ime) is None
        ]


class Economics(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str
    currency: str
    models: dict[str, ModelPrice]
    tea: TeaParams = Field(default_factory=TeaParams)

    def price_for(self, model: str) -> ModelPrice | None:
        """Cena za dati model; pokušava i bez datumskog sufiksa u imenu."""
        if model in self.models:
            return self.models[model]
        for ime, cena in self.models.items():
            if model.startswith(ime):
                return cena
        return None

    def cost_of(
        self, model: str, tokens_in: int, tokens_out: int, tokens_cached: int = 0
    ) -> float:
        """Trošak poziva; nepoznat model daje nulu, ali se to vidi u manifestu."""
        cena = self.price_for(model)
        return cena.cost(tokens_in, tokens_out, tokens_cached) if cena else 0.0


def load_economics(path: str | Path) -> Economics:
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"Ekonomski parametri ne postoje: {p}")
    return Economics.model_validate(yaml.safe_load(p.read_text(encoding="utf-8")))
