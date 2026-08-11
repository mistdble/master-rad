"""Lažni provajder za testove.

Postoji da bi ceo tok obrade — uključujući ponovne pokušaje i degradaciju u
ljudsku proveru — mogao da se testira deterministički i bez trošenja novca.
Bez njega bi jedini način da se proveri agentski workflow bio pravi API poziv,
što je sporo, skupo i svaki put daje malo drugačiji rezultat.

Podržava tri načina rada:

* redom zadati odgovori (`responses`) — svaki poziv uzima sledeći po redu,
* funkcija (`handler`) koja odlučuje šta vratiti na osnovu ulaza,
* zadate greške, čime se testira ponašanje pri otkazu modela.
"""

from __future__ import annotations

from typing import Any, Callable

from pydantic import BaseModel

from .base import LLMResponse


class MockProvider:
    """Provajder koji vraća unapred pripremljene odgovore."""

    name = "mock"

    def __init__(
        self,
        responses: list[Any] | None = None,
        *,
        handler: Callable[[str, type[BaseModel] | None], Any] | None = None,
        model: str = "mock-1",
    ) -> None:
        self.model = model
        self._responses = list(responses or [])
        self._handler = handler
        self.calls: list[dict[str, Any]] = []

    # -- unutrašnje ---------------------------------------------------------

    def _sledeci(self, user: str, schema: type[BaseModel] | None) -> Any:
        if self._handler is not None:
            return self._handler(user, schema)
        if not self._responses:
            raise AssertionError("MockProvider je ostao bez pripremljenih odgovora")
        return self._responses.pop(0)

    def _odgovor(self, vrednost: Any, *, strukturiran: bool) -> LLMResponse:
        """Pretvara pripremljenu vrednost u odgovor.

        Izuzetak među pripremljenim vrednostima znači simuliran otkaz modela.
        """
        if isinstance(vrednost, Exception):
            return LLMResponse(
                provider=self.name, model=self.model, error=str(vrednost), first_try_valid=False
            )

        return LLMResponse(
            parsed=vrednost if strukturiran else None,
            text=None if strukturiran else str(vrednost),
            provider=self.name,
            model=self.model,
            tokens_in=100,
            tokens_out=50,
            duration_ms=1.0,
        )

    # -- interfejs ----------------------------------------------------------

    def complete_structured(
        self,
        *,
        instructions: str,
        user: str,
        schema: type[BaseModel],
        cache_key: str | None = None,
    ) -> LLMResponse:
        self.calls.append({"kind": "structured", "instructions": instructions, "user": user})
        return self._odgovor(self._sledeci(user, schema), strukturiran=True)

    def complete_text(self, *, instructions: str, user: str) -> LLMResponse:
        self.calls.append({"kind": "text", "instructions": instructions, "user": user})
        return self._odgovor(self._sledeci(user, None), strukturiran=False)
