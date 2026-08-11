"""Sistem A — rule-based baseline, bez jezičkog modela.

Referentna tačka za poređenje. Namerno je jednostavan: obrasci, ključne reči i
približna pretraga referentnih podataka. Sve što traži razumevanje slobodnog
teksta ovde nedostaje, i upravo je ta razlika predmet merenja.

Baseline koristi **isti deterministički sloj** kao agentski sistem (iste alate,
ista pravila, istu validaciju). Zahvaljujući tome razlika A prema C izoluje
kvalitet izdvajanja podataka, a razlika B prema C doprinos determinističkog
sloja. Vidi docs/02 sekcija 8.
"""

from __future__ import annotations

import re
import time
from typing import Any

from ..config import DomainConfig
from ..models import (
    Classification,
    Extraction,
    ProcessingResult,
    RequestInput,
    RunTrace,
)
from ..rules import evaluate
from ..tools.reference_data import best_match, normalizuj, run_tools
from ..validation import validate
from .base import finalize

# Broj sa opcionim decimalnim delom; zarez i tačka se tretiraju isto.
BROJ = re.compile(r"\b(\d+(?:[.,]\d+)?)\b")


class RuleBasedProcessor:
    """Obrada zahteva bez jezičkog modela."""

    name = "rule_based"

    # Najduži isečak teksta koji se poredi sa šifarnikom. Nazivi artikala su
    # kratki, pa duži prozori ne donose ništa a usporavaju obradu.
    MAX_PROZOR = 6

    def __init__(self, config: DomainConfig) -> None:
        self.config = config
        self._fuzzy_alat = next((t for t in config.tools if t.match == "fuzzy"), None)
        self._jedinica_po_reci = {
            rec: jedinica
            for jedinica, reci in config.baseline.unit_words.items()
            for rec in reci
        }

    # -- izdvajanje ---------------------------------------------------------

    def _obrasci(self, tekst: str) -> tuple[dict[str, Any], str]:
        """Primenjuje regularne izraze na izvorni tekst.

        Vraća i tekst bez pronađenih delova, da brojevi iz oznaka (npr. iz
        oznake mašine) ne bi kasnije bili pročitani kao tražena količina.
        """
        nadjeno: dict[str, Any] = {}
        ostatak = tekst
        for polje, obrazac in self.config.baseline.entity_patterns.items():
            poklapanje = re.search(obrazac, ostatak)
            if poklapanje:
                nadjeno[polje] = poklapanje.group(1)
                ostatak = ostatak[: poklapanje.start()] + " " + ostatak[poklapanje.end():]
        return nadjeno, ostatak

    def _kolicina_i_jedinica(self, tekst: str) -> dict[str, Any]:
        poklapanje = BROJ.search(tekst)
        if not poklapanje:
            return {}

        vrednost = float(poklapanje.group(1).replace(",", "."))
        rezultat: dict[str, Any] = {}
        if self.config.baseline.quantity_field:
            rezultat[self.config.baseline.quantity_field] = (
                int(vrednost) if vrednost == int(vrednost) else vrednost
            )

        posle = normalizuj(tekst[poklapanje.end():]).split()
        if posle and self.config.baseline.unit_field:
            jedinica = self._jedinica_po_reci.get(posle[0])
            if jedinica:
                rezultat[self.config.baseline.unit_field] = jedinica
        return rezultat

    def _sadrzi(self, normalizovan: str, rec: str) -> bool:
        """Da li se ključna reč javlja, a da nije poništena negacijom ispred nje.

        Bez provere negacije bi „nije hitno" bilo pročitano kao hitno. To je
        popravka koja baseline drži poštenim: preslab baseline bi veštački
        uvećao prednost jezičkog modela.
        """
        trazeno = normalizuj(rec)
        pozicija = normalizovan.find(trazeno)
        if pozicija < 0:
            return False

        pre = normalizovan[:pozicija].split()
        return not (pre and pre[-1] in self.config.baseline.negation_words)

    def _kljucne_reci(self, normalizovan: str) -> dict[str, Any]:
        nadjeno: dict[str, Any] = {}
        for polje, mapa in self.config.baseline.keyword_fields.items():
            for vrednost, reci in mapa.items():
                if any(self._sadrzi(normalizovan, rec) for rec in reci):
                    nadjeno[polje] = vrednost
                    break
        return nadjeno

    def _kategorija_po_recima(self, normalizovan: str) -> str | None:
        """Glasanje ključnih reči; pobeđuje kategorija sa najviše pogodaka."""
        rezultati = {
            kategorija: sum(1 for rec in reci if self._sadrzi(normalizovan, rec))
            for kategorija, reci in self.config.baseline.category_keywords.items()
        }
        najbolja = max(rezultati, key=rezultati.get, default=None)
        if najbolja is None or rezultati[najbolja] == 0:
            return None
        return najbolja

    def _artikal_iz_kataloga(self, tekst: str) -> tuple[str | None, str | None]:
        """Traži naziv artikla kliznim prozorom preko teksta zahteva.

        Bez razumevanja rečenice ne može se izdvojiti naziv artikla. Umesto toga
        se svaki isečak od nekoliko uzastopnih reči poredi sa šifarnikom i uzima
        najbolji pogodak.

        Poređenje celog teksta odjednom ne radi jer duge rečenice razblažuju
        skor; popustljiviji način poređenja pak poklapa bilo šta. Klizni prozor
        rešava oba problema i ostaje potpuno deterministički.
        """
        if self._fuzzy_alat is None:
            return None, None

        spec = self._fuzzy_alat.model_copy(
            update={"min_score": self.config.baseline.min_match_score}
        )
        tokeni = tekst.split()
        najbolji: dict | None = None
        najbolji_skor = 0.0
        najbolja_duzina = 0

        for duzina in range(2, self.MAX_PROZOR + 1):
            for i in range(max(0, len(tokeni) - duzina + 1)):
                red, skor = best_match(spec, self.config.base_dir, " ".join(tokeni[i: i + duzina]))
                if red is None:
                    continue
                # Pri jednakom skoru pobeđuje duži isečak: precizniji je opis.
                if skor > najbolji_skor or (skor == najbolji_skor and duzina > najbolja_duzina):
                    najbolji, najbolji_skor, najbolja_duzina = red, skor, duzina

        if najbolji is None:
            return None, None
        return najbolji.get("catalog_name"), najbolji.get("catalog_category")

    # -- obrada -------------------------------------------------------------

    def process(self, request: RequestInput) -> ProcessingResult:
        pocetak = time.perf_counter()
        normalizovan = normalizuj(request.text)

        polja, bez_oznaka = self._obrasci(request.text)
        polja.update(self._kolicina_i_jedinica(bez_oznaka))
        polja.update(self._kljucne_reci(normalizovan))

        naziv, kategorija_iz_kataloga = self._artikal_iz_kataloga(request.text)
        if naziv:
            polja[self._fuzzy_alat.query_field] = naziv

        kategorija = kategorija_iz_kataloga or self._kategorija_po_recima(normalizovan)

        obogacenje = run_tools(self.config, {**polja, "category": kategorija})
        cinjenice = {**polja, "category": kategorija, **obogacenje.data}

        rezultat = ProcessingResult(
            request_id=request.request_id,
            system=self.name,
            domain=self.config.domain,
            extraction=Extraction(fields=polja),
            enrichment=obogacenje,
            classification=Classification(
                category=kategorija,
                source="rule",
                rationale="Kategorija iz šifarnika ili glasanja ključnih reči.",
            ),
            priority=evaluate(self.config.priority_rules, cinjenice),
            routing=evaluate(self.config.routing_rules, cinjenice),
            validation=validate(self.config, kategorija, polja),
            trace=RunTrace(
                provider="none",
                model="rule_based",
                domain_version=self.config.version,
                total_ms=(time.perf_counter() - pocetak) * 1000,
            ),
        )

        finalize(self.config, rezultat)
        rezultat.trace.total_ms = (time.perf_counter() - pocetak) * 1000
        return rezultat
