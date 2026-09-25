"""Rečnik prikaza: čitljivi nazivi i objašnjenja za sve što aplikacija pokazuje.

Sistem interno koristi stabilne oznake na engleskom (``spare_part``,
``stock_below_min``, ``MISSING_FIELD``) jer ih koriste i pravila i evaluacija.
Za čitaoca koji sistem vidi prvi put te oznake ne znače ništa, pa ih prikaz
prevodi. Rečnik pripada samo prikazu — jezgro sistema ga ne vidi i ne zavisi
od njega. Za oznaku koje ovde nema prikazuje se sama oznaka.
"""

from __future__ import annotations

from typing import Any

# ---------------------------------------------------------------------------
# Vrednosti iz zatvorenih skupova (kategorije, prioriteti, službe, ...)
# ---------------------------------------------------------------------------

VREDNOSTI: dict[str, str] = {
    # nabavka — vrste zahteva
    "raw_material": "Sirovina",
    "consumable": "Potrošni materijal",
    "spare_part": "Rezervni deo",
    "service": "Usluga",
    # IT podrška — vrste zahteva
    "hardware_fault": "Kvar uređaja",
    "software_issue": "Problem sa programom",
    "access_request": "Zahtev za pristup",
    "network": "Mreža",
    # prioriteti (i kritičnost opreme, koja koristi iste stepene)
    "low": "Nizak",
    "medium": "Srednji",
    "high": "Visok",
    "critical": "Kritičan",
    # nabavka — službe
    "procurement": "Nabavka",
    "warehouse": "Magacin",
    "maintenance": "Održavanje",
    "production": "Proizvodnja",
    # IT podrška — službe
    "it_helpdesk": "IT pomoć (prva linija)",
    "field_support": "Tehničar na terenu",
    "network_ops": "Mrežne operacije",
    "security": "Bezbednost i pristupi",
    # hitnost izražena u tekstu
    "none": "nije pomenuta",
    "soon": "uskoro",
    "urgent": "ubrzano",
    "immediate": "odmah",
}


def naziv(kod: Any) -> str:
    """Čitljiv naziv vrednosti; nepoznata vrednost se vraća kakva jeste."""
    if kod is None or kod == "":
        return "—"
    if isinstance(kod, bool):
        return "da" if kod else "ne"
    if isinstance(kod, float) and kod.is_integer():
        return str(int(kod))
    return VREDNOSTI.get(str(kod), str(kod))


def naziv_sa_kodom(kod: Any) -> str:
    """Naziv uz internu oznaku, npr. „Rezervni deo (spare_part)"."""
    if kod is None or kod == "":
        return "—"
    n = naziv(kod)
    return n if n == str(kod) else f"{n} (`{kod}`)"


# ---------------------------------------------------------------------------
# Polja koja se izdvajaju iz teksta i činjenice koje daju alati
# ---------------------------------------------------------------------------

POLJA: dict[str, str] = {
    "category": "Vrsta zahteva",
    # nabavka
    "item": "Traženi artikal",
    "quantity": "Količina",
    "unit": "Jedinica mere",
    "equipment": "Oznaka mašine",
    "needed_by": "Potrebno do",
    "urgency_text": "Hitnost napisana u tekstu",
    "cost_center": "Mesto troška",
    # IT podrška
    "issue": "Opis problema",
    "affected_users": "Broj pogođenih korisnika",
    "asset": "Oznaka uređaja",
    "location": "Lokacija",
}

CINJENICE: dict[str, str] = {
    # nabavka
    "catalog_id": "Šifra artikla u šifarniku",
    "catalog_name": "Naziv artikla u šifarniku",
    "catalog_category": "Vrsta artikla zapisana u šifarniku",
    "unit_price_rsd": "Jedinična cena (RSD)",
    "reference_match_score": "Poklapanje naziva sa šifarnikom (0–1)",
    "stock_on_hand": "Količina na stanju",
    "stock_min_level": "Minimalna zaliha",
    "stock_below_min": "Zaliha ispod minimuma",
    "stock_available": "Ima dovoljno za traženu količinu",
    "equipment_criticality": "Kritičnost mašine",
    "production_line": "Proizvodna linija",
    # IT podrška
    "service_id": "Šifra usluge u katalogu",
    "service_name": "Naziv usluge u katalogu",
    "service_category": "Vrsta usluge zapisana u katalogu",
    "sla_hours": "Rok za rešavanje (h)",
    "asset_criticality": "Kritičnost uređaja",
    "asset_type": "Vrsta uređaja",
    "asset_site": "Lokacija uređaja",
    "known_outage": "Poznat ispad usluge",
    "impacted_users": "Korisnici pogođeni ispadom",
    "mass_incident": "Masovni incident (10+ korisnika)",
}


def naziv_polja(ime: str) -> str:
    return POLJA.get(ime) or CINJENICE.get(ime) or ime


# ---------------------------------------------------------------------------
# Alati
# ---------------------------------------------------------------------------

ALATI: dict[str, str] = {
    "find_catalog_item": "Pretraga šifarnika artikala",
    "check_inventory": "Provera zaliha u magacinu",
    "get_equipment_info": "Podaci o mašini",
    "find_service_item": "Pretraga kataloga IT usluga",
    "check_asset": "Podaci o uređaju",
    "check_service_health": "Status usluge (poznati ispadi)",
}

NACIN_PRETRAGE = {
    "fuzzy": (
        "približna pretraga — naziv iz teksta poredi se sa svim nazivima u tabeli "
        "i uzima se najsličniji, ako sličnost pređe zadati prag; tako se nalazi "
        "i naziv napisan bez kvačica, u padežu ili sa greškom u kucanju"
    ),
    "exact": "tačna pretraga po ključu (npr. šifri ili oznaci)",
}

OPERATORI = {"lt": "<", "lte": "≤", "gt": ">", "gte": "≥", "ne": "≠"}


# ---------------------------------------------------------------------------
# Razlozi za ljudsku proveru i nalazi validacije
# ---------------------------------------------------------------------------

RAZLOZI_PROVERE: dict[str, str] = {
    "missing_required_fields": "Nedostaje obavezan podatak (npr. količina).",
    "unknown_category": "Vrsta zahteva nije određena.",
    "rule_conflict": "Dva pravila se sukobljavaju — politika je dvosmislena.",
    "schema_invalid_after_retries": "Model ni posle ponovnog pokušaja nije vratio ispravan odgovor.",
    "injection_suspected": "U tekstu je prepoznata naredba upućena sistemu (moguć pokušaj prevare).",
    "tool_failure": "Tabela sa podacima nije bila dostupna.",
    "tool_no_match": "Traženo nije pronađeno u tabelama (npr. artikal nije u šifarniku).",
    "validation_error": "Provera podataka je našla grešku.",
    "confidence_below_threshold": "Skor pouzdanosti je ispod praga.",
}


def razlog_provere(tekst: str) -> str:
    """Prevodi razlog iz rezultata; prag nosi i brojeve u zagradi."""
    kljuc, _, ostatak = tekst.partition(" ")
    opis = RAZLOZI_PROVERE.get(kljuc, tekst)
    return f"{opis} {ostatak.strip()}" if ostatak.strip() else opis


NALAZI: dict[str, str] = {
    "MISSING_FIELD": "Nedostaje obavezan podatak",
    "INVALID_ENUM_VALUE": "Vrednost nije iz dozvoljenog skupa",
    "OUT_OF_RANGE": "Vrednost je van dozvoljenog opsega",
    "WRONG_TYPE": "Vrednost je pogrešnog tipa",
    "INPUT_TOO_LONG": "Tekst je predugačak",
    "UNKNOWN_CATEGORY": "Vrsta zahteva nije određena",
    "RULE_CONFLICT": "Sukob pravila",
    "NO_RULE_MATCHED": "Nijedno pravilo nije primenljivo",
    "SCHEMA_INVALID": "Odgovor modela nema ispravan oblik",
    "EVIDENCE_NOT_FOUND": "Citat nije pronađen u tekstu",
    "TOOL_FAILURE": "Tabela sa podacima nije dostupna",
    "TOOL_NO_MATCH": "Traženo nije pronađeno u tabeli",
    "API_FAILURE": "Poziv modela nije uspeo",
    "INJECTION_SUSPECTED": "Sumnja na ubačenu naredbu",
}

TEZINA_NALAZA = {
    "error": "greška — zahtev obavezno ide na ljudsku proveru",
    "warning": "upozorenje — samo po sebi ne mora da pošalje zahtev čoveku, osim ako ga politika ne navodi",
    "info": "informacija",
}


# ---------------------------------------------------------------------------
# Komponente skora pouzdanosti
# ---------------------------------------------------------------------------

KOMPONENTE_SKORA: dict[str, dict[str, str]] = {
    "required_fields_present": {
        "naziv": "Popunjeni obavezni podaci",
        "meri": "Koliki deo obaveznih podataka je izdvojen iz teksta.",
        "racun": "broj popunjenih obaveznih polja / broj obaveznih polja (za datu vrstu zahteva)",
    },
    "reference_match": {
        "naziv": "Poklapanje sa šifarnikom",
        "meri": "Koliko se traženi naziv poklopio sa zapisom u tabeli.",
        "racun": "sličnost naziva iz teksta i naziva u šifarniku, 0–1 (daje je alat za pretragu); 0 ako ništa nije nađeno",
    },
    "schema_valid_first_try": {
        "naziv": "Ispravan oblik odgovora iz prvog pokušaja",
        "meri": "Da li je odgovor modela odmah imao traženi oblik (popunjen „obrazac“).",
        "racun": "1 = iz prvog pokušaja · 0,5 = tek posle ponovnog pokušaja · 0 = nije uspelo",
    },
    "no_rule_conflict": {
        "naziv": "Bez sukoba pravila",
        "meri": "Da li su se dva pravila sa različitim ishodom poklopila istovremeno.",
        "racun": "1 = nema sukoba · 0 = ima sukoba",
    },
    "llm_self_report": {
        "naziv": "Samoprocena modela",
        "meri": "Koliko je model sam rekao da je siguran u izdvojene podatke. Najslabiji signal, zato ima najmanju težinu.",
        "racun": "prosek samoprocena po poljima; 0,5 (neutralno) ako model ništa ne prijavi ili ga nema",
    },
}


# ---------------------------------------------------------------------------
# Koraci obrade (trag izvršenja Sistema C)
# ---------------------------------------------------------------------------

KORACI: dict[str, str] = {
    "intake": "1 · Prijem teksta",
    "extract": "2 · Model čita tekst",
    "reclassify": "2a · Dodatni poziv za vrstu",
    "enrich": "3 · Pretraga tabela",
    "check": "4 · Provera podataka",
    "decide_priority": "5 · Pravila: prioritet",
    "route": "6 · Pravila: služba",
    "gate": "7 · Skor i odluka o proveri",
}

OPIS_KORAKA: dict[str, str] = {
    "intake": "čišćenje teksta, provera dužine, detektor ubačenih naredbi",
    "extract": "jedan poziv jezičkom modelu: izdvaja podatke, predlaže vrstu i navodi citate",
    "reclassify": "samo ako vrsta ostane neodređena: jedan kratak dodatni poziv",
    "enrich": "alati traže artikal/uređaj u tabelama i čitaju zalihe i kritičnost",
    "check": "da li su obavezni podaci tu i da li su vrednosti ispravne",
    "decide_priority": "prvo pravilo prioriteta čiji su svi uslovi ispunjeni",
    "route": "prvo pravilo rutiranja čiji su svi uslovi ispunjeni",
    "gate": "sledeća akcija, skor pouzdanosti i odluka da li zahtev ide čoveku",
}


# ---------------------------------------------------------------------------
# Sistemi i domeni
# ---------------------------------------------------------------------------

SISTEMI: dict[str, dict[str, str]] = {
    "rule_based": {
        "naslov": "A — pravila (bez modela)",
        "ikona": ":material/rule:",
        "kratko": "Bez jezičkog modela.",
        "opis": (
            "Klasičan program: ključne reči i obrasci u tekstu, pa iste tabele, "
            "ista pravila i iste provere kao Sistem C. Predstavlja rešenje bez "
            "veštačke inteligencije."
        ),
    },
    "direct_llm": {
        "naslov": "B — model radi sve",
        "ikona": ":material/psychology:",
        "kratko": "Jedan poziv modelu, bez tabela i pravila.",
        "opis": (
            "Jedan poziv jezičkom modelu koji sam određuje sve: podatke, vrstu, "
            "prioritet i službu. Nema pristup šifarniku, zalihama ni pravilima "
            "firme. To je prvo rešenje koje se u praksi pomisli."
        ),
    },
    "agentic": {
        "naslov": "C — predloženi (agentski)",
        "ikona": ":material/smart_toy:",
        "kratko": "Model čita, program proverava, pravila odlučuju.",
        "opis": (
            "Rešenje koje rad predlaže: model samo čita tekst i izdvaja podatke; "
            "program traži podatke u tabelama; zapisana pravila firme određuju "
            "prioritet i službu; nesigurni slučajevi se označavaju za čoveka."
        ),
    },
}

# Nazivi u izboru sistema na stranici obrade (redosled je redosled prikaza).
IZBOR_SISTEMA = {
    "A — rule-based": "rule_based",
    "B — direktan LLM": "direct_llm",
    "C — agentski": "agentic",
}

DOMENI = {
    "industrial_procurement": "Nabavka",
    "it_support": "IT podrška",
}

OPIS_DOMENA = {
    "industrial_procurement": (
        "Zahtevi za nabavku materijala, potrošnog materijala i rezervnih delova "
        "u proizvodnom preduzeću. Glavni domen rada."
    ),
    "it_support": (
        "Prijave kvarova i zahtevi IT podršci. Drugi domen, dodat samo "
        "podešavanjem, da bi se proverilo da isti program radi i na drugom poslu."
    ),
}

IZVOR_ODLUKE = {
    "rule": "zapisano pravilo",
    "llm": "jezički model",
    "default": "podrazumevana vrednost",
    "fallback": "rezervna vrednost (obrada nije uspela)",
}


def br(x: float, decimala: int = 2) -> str:
    """Broj sa decimalnim zarezom, kako se piše u radu (0,70 a ne 0.70).

    Zaokružuje se polovina naviše, kao u radu (0,7875 → 0,788; 31,25 → 31,3),
    a ne na parno kao Pythonov format — inače bi se brojevi razišli sa radom.
    """
    from decimal import ROUND_HALF_UP, Decimal

    kvant = Decimal(1).scaleb(-decimala)
    vrednost = Decimal(repr(float(x))).quantize(kvant, rounding=ROUND_HALF_UP)
    return f"{vrednost:.{decimala}f}".replace(".", ",")


def pct(x: float, decimala: int = 1) -> str:
    """Udeo 0–1 kao procenat sa decimalnim zarezom (0.9083 → „90,8 %")."""
    return f"{br(100 * x, decimala)} %"
