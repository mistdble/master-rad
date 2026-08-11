"""Implementacija `LLMProvider` nad OpenAI API-jem.

Jedini modul u projektu koji sme da uvozi SDK provajdera; postoji test koji to
proverava. Sve što je specifično za ovog provajdera — oblik poziva, brojanje
tokena, ponovni pokušaji — ostaje ovde.

Otkaz se nikada ne propagira kao izuzetak. Vraća se `LLMResponse` sa
popunjenim `error`, pa obrada nastavlja i slučaj završava na ljudskoj proveri,
umesto da ceo prolaz kroz dataset padne zbog jednog zahteva.
"""

from __future__ import annotations

import os
import time

from openai import APIError, APITimeoutError, OpenAI, RateLimitError
from pydantic import BaseModel

from .base import LLMResponse

# Razlikuje „nije zadato" od „izricito iskljuceno". Bez toga se prosledjivanje
# None ne bi razlikovalo od izostavljanja argumenta, pa se podesavanje iz
# okruzenja ne bi moglo poništiti — a modeli bez rezonovanja ga odbijaju.
NEODREDJENO = object()


class OpenAIProvider:
    """Poziva OpenAI Responses API sa strukturiranim izlazom."""

    name = "openai"

    def __init__(
        self,
        model: str | None = None,
        *,
        api_key: str | None = None,
        timeout_s: float | None = None,
        max_retries: int | None = None,
        temperature: float | None = None,
        reasoning_effort: str | None | object = NEODREDJENO,
    ) -> None:
        kljuc = api_key or os.getenv("OPENAI_API_KEY")
        if not kljuc:
            raise RuntimeError(
                "Nedostaje OPENAI_API_KEY. Kopirati .env.example u .env i upisati ključ."
            )

        self.model = model or os.getenv("REQPROC_MODEL", "gpt-5-mini")
        self.timeout_s = timeout_s if timeout_s is not None else float(os.getenv("REQPROC_TIMEOUT_S", "60"))
        self.max_retries = max_retries if max_retries is not None else int(os.getenv("REQPROC_MAX_RETRIES", "2"))
        self.temperature = temperature

        # Modeli sa rezonovanjem ne prihvataju `temperature`. Podrazumevano se
        # i ne šalje; ako je pozivalac izričito zada, a model je odbije,
        # parametar se trajno izostavlja umesto da svaki poziv puca.
        self._salji_temperaturu = temperature is not None

        # Napor rezonovanja bitno utiče i na cenu i na trajanje: izdvajanje
        # podataka iz kratkog teksta ne zahteva dugo razmišljanje, a rezoning
        # tokeni se naplaćuju kao izlazni. Izmereno na ovom zadatku: sa
        # podrazumevanim naporom oko 1600 izlaznih tokena po zahtevu, sa
        # minimalnim znatno manje.
        #
        # Izricito prosledjeno None znaci „ne slati parametar" i nadjacava
        # podesavanje iz okruzenja — potrebno za modele koji ne rezonuju.
        if reasoning_effort is NEODREDJENO:
            self.reasoning_effort = os.getenv("REQPROC_REASONING_EFFORT") or None
        else:
            self.reasoning_effort = reasoning_effort  # type: ignore[assignment]

        self._client = OpenAI(api_key=kljuc, timeout=self.timeout_s, max_retries=0)

    # -- pomoćno ------------------------------------------------------------

    def _argumenti(self, instructions: str, user: str, cache_key: str | None) -> dict:
        argumenti: dict = {
            "model": self.model,
            "instructions": instructions,
            "input": user,
        }
        if self._salji_temperaturu:
            argumenti["temperature"] = self.temperature
        if self.reasoning_effort:
            argumenti["reasoning"] = {"effort": self.reasoning_effort}
        if cache_key:
            # Uputstvo je isto za sve zahteve jednog domena; keširanje ulaza
            # znatno smanjuje trošak pri prolasku kroz ceo dataset.
            argumenti["prompt_cache_key"] = cache_key
        return argumenti

    @staticmethod
    def _tokeni(odgovor) -> tuple[int, int, int]:
        """Vraca (ulazni, izlazni, kesirani ulazni).

        Kesirani deo se naplacuje znatno jeftinije. Izmereno na ovom zadatku:
        posle prvog poziva oko 96 odsto ulaza dolazi iz kesa, pa bi bez ovog
        podatka trosak bio prijavljen dvostruko veci nego sto jeste.
        """
        upotreba = getattr(odgovor, "usage", None)
        if upotreba is None:
            return 0, 0, 0
        detalji = getattr(upotreba, "input_tokens_details", None)
        return (
            int(getattr(upotreba, "input_tokens", 0) or 0),
            int(getattr(upotreba, "output_tokens", 0) or 0),
            int(getattr(detalji, "cached_tokens", 0) or 0),
        )

    def _nepodrzana_temperatura(self, greska: Exception) -> bool:
        poruka = str(greska).lower()
        return "temperature" in poruka and ("unsupported" in poruka or "not supported" in poruka)

    # -- interfejs ----------------------------------------------------------

    def complete_structured(
        self,
        *,
        instructions: str,
        user: str,
        schema: type[BaseModel],
        cache_key: str | None = None,
    ) -> LLMResponse:
        pocetak = time.perf_counter()
        poruka = user
        poslednja_greska: str | None = None
        ukupno_ulaz = ukupno_izlaz = ukupno_kes = 0

        pokusaj = 0
        while pokusaj <= self.max_retries:
            pokusaj += 1
            try:
                odgovor = self._client.responses.parse(
                    **self._argumenti(instructions, poruka, cache_key),
                    text_format=schema,
                )
            except Exception as e:  # noqa: BLE001 - namerno široko, otkaz se ne propagira
                if self._salji_temperaturu and self._nepodrzana_temperatura(e):
                    # Uklanjanje parametra koji model ne podržava nije neuspeo
                    # pokušaj modela, pa se ne broji kao takav. U suprotnom bi
                    # skor pouzdanosti bio snižen zbog nečega što nema veze
                    # sa kvalitetom odgovora.
                    self._salji_temperaturu = False
                    pokusaj -= 1
                    continue
                poslednja_greska = f"{type(e).__name__}: {e}"
                if isinstance(e, (APITimeoutError, RateLimitError, APIError)):
                    time.sleep(min(2 ** (pokusaj - 1), 8))
                    continue
                break

            ulaz, izlaz, kes = self._tokeni(odgovor)
            ukupno_ulaz += ulaz
            ukupno_izlaz += izlaz
            ukupno_kes += kes

            razrada = getattr(odgovor, "output_parsed", None)
            if razrada is not None:
                return LLMResponse(
                    parsed=razrada,
                    provider=self.name,
                    model=self.model,
                    tokens_in=ukupno_ulaz,
                    tokens_out=ukupno_izlaz,
                    tokens_cached=ukupno_kes,
                    duration_ms=(time.perf_counter() - pocetak) * 1000,
                    attempts=pokusaj,
                    first_try_valid=pokusaj == 1,
                )

            # Model je odbio ili vratio nešto što ne odgovara šemi. Sledeći
            # pokušaj dobija izričitu napomenu umesto da se ponovi isti upit.
            poslednja_greska = "Odgovor ne odgovara traženoj strukturi."
            poruka = (
                f"{user}\n\nPrethodni odgovor nije bio u traženom obliku. "
                f"Vrati isključivo popunjenu strukturu, bez dodatnog teksta."
            )

        return LLMResponse(
            provider=self.name,
            model=self.model,
            tokens_in=ukupno_ulaz,
            tokens_out=ukupno_izlaz,
            tokens_cached=ukupno_kes,
            duration_ms=(time.perf_counter() - pocetak) * 1000,
            attempts=max(1, pokusaj),
            first_try_valid=False,
            error=poslednja_greska or "Nepoznat otkaz.",
        )

    def complete_text(self, *, instructions: str, user: str) -> LLMResponse:
        pocetak = time.perf_counter()
        try:
            odgovor = self._client.responses.create(**self._argumenti(instructions, user, None))
        except Exception as e:  # noqa: BLE001
            return LLMResponse(
                provider=self.name,
                model=self.model,
                duration_ms=(time.perf_counter() - pocetak) * 1000,
                first_try_valid=False,
                error=f"{type(e).__name__}: {e}",
            )

        ulaz, izlaz, kes = self._tokeni(odgovor)
        return LLMResponse(
            text=getattr(odgovor, "output_text", None),
            provider=self.name,
            model=self.model,
            tokens_in=ulaz,
            tokens_out=izlaz,
            tokens_cached=kes,
            duration_ms=(time.perf_counter() - pocetak) * 1000,
        )
