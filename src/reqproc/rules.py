"""Mehanizam pravila — mali interpretator `when -> then` uslova.

Namerno je ograničen: samo logičko I nad ravnim ključevima, sa jednakošću,
pripadnošću listi i pet poređenja. Nema OR, nema ugnežđenih izraza, nema
`eval`. Obrazloženje te odluke je u docs/02, sekcija 7.1 — puni jezik izraza
bio bi zanimljiv, ali bi udvostručio površinu za testiranje bez koristi za rad.

Pobeđuje prvo pravilo koje se poklopi. Sva ostala se ipak evaluiraju, da bi se
prijavio konflikt: ako se poklopilo više pravila sa različitim ishodom, to je
znak domenske dvosmislenosti i zahtev ide čoveku umesto da se tiho odluči.
"""

from __future__ import annotations

from typing import Any

from .config import Rule, RuleSet, obuhvata
from .models import Decision


def uporedi_operatorom(operator: str, granica: Any, stvarna: Any) -> bool:
    """Primenjuje jedan operator poređenja: `stvarna OP granica`.

    Za numeričke operatore obe vrednosti moraju biti brojevi; u suprotnom nema
    poklapanja (radije nego da se podigne izuzetak usred obrade zahteva).

    Javna je zato što isto poređenje koriste i izvedene činjenice u alatima —
    semantika poređenja mora biti jedna te ista na oba mesta.
    """
    if operator == "ne":
        return stvarna != granica

    if isinstance(stvarna, bool) or not isinstance(stvarna, (int, float)):
        return False
    if isinstance(granica, bool) or not isinstance(granica, (int, float)):
        return False

    match operator:
        case "gte":
            return stvarna >= granica
        case "lte":
            return stvarna <= granica
        case "gt":
            return stvarna > granica
        case "lt":
            return stvarna < granica
    return False


def uslov_je_ispunjen(ocekivano: Any, stvarna: Any) -> bool:
    """Proverava jedan uslov iz `when` bloka.

    Oblici očekivane vrednosti:
      * rečnik  -> jedan operator, npr. ``{"gte": 5}``
      * lista   -> pripadnost, npr. ``["a", "b"]``
      * skalar  -> jednakost

    Logičke vrednosti se porede strogo: ``True`` se ne poklapa sa ``1``.
    Bez toga bi se broj 1 iz tabele slučajno poklopio sa uslovom ``true``.
    """
    if stvarna is None:
        return ocekivano is None

    if isinstance(ocekivano, dict):
        if len(ocekivano) != 1:
            return False
        (operator, granica), = ocekivano.items()
        return uporedi_operatorom(operator, granica, stvarna)

    if isinstance(ocekivano, list):
        return any(uslov_je_ispunjen(o, stvarna) for o in ocekivano)

    if isinstance(ocekivano, bool) or isinstance(stvarna, bool):
        return isinstance(ocekivano, bool) and isinstance(stvarna, bool) and ocekivano == stvarna

    return ocekivano == stvarna


def pravilo_se_poklapa(when: dict[str, Any], facts: dict[str, Any]) -> bool:
    """Svi uslovi moraju biti ispunjeni. Nepoznata činjenica znači nepoklapanje."""
    for kljuc, ocekivano in when.items():
        if kljuc not in facts:
            return False
        if not uslov_je_ispunjen(ocekivano, facts[kljuc]):
            return False
    return True


def _je_skalar(vrednost: Any) -> bool:
    return not isinstance(vrednost, (dict, list))


def iskljucuju_se(a: Rule, b: Rule) -> bool:
    """Da li se dva pravila nikada ne mogu poklopiti istovremeno.

    Dovoljan uslov: postoji zajednički ključ na kome oba traže različitu tačnu
    vrednost. Takav par se ne može naći u sukobu, pa ga ni statička provera
    politike ne treba da prijavljuje.
    """
    for kljuc, va in a.when.items():
        vb = b.when.get(kljuc, _NEMA_KLJUCA)
        if vb is _NEMA_KLJUCA:
            continue
        if _je_skalar(va) and _je_skalar(vb) and va != vb:
            return True
    return False


_NEMA_KLJUCA = object()


def se_ukrstaju(a: Rule, b: Rule) -> bool:
    """Uslovi se ukrštaju: nijedno pravilo nije specijalizacija drugog.

    Kod takvog para ishod zavisi isključivo od redosleda u listi, što je
    stvarna dvosmislenost politike, a ne namerna hijerarhija.
    """
    return not obuhvata(a, b) and not obuhvata(b, a)


def evaluate(ruleset: RuleSet, facts: dict[str, Any]) -> Decision:
    """Primenjuje skup pravila na skup činjenica.

    Pobeđuje prvo poklapanje. Ostala poklapanja se beleže, a ona koja daju
    drugačiji ishod i pritom se sa pobednikom ukrštaju prijavljuju se kao
    konflikt.
    """
    poklopljena = [r for r in ruleset.rules if pravilo_se_poklapa(r.when, facts)]

    if not poklopljena:
        return Decision(
            value=ruleset.default,
            source="default",
            matched_rule_id=None,
            rationale="Nijedno pravilo se nije poklopilo; primenjena podrazumevana vrednost.",
        )

    pobednik = poklopljena[0]
    ostala = poklopljena[1:]
    u_konfliktu = [r.id for r in ostala if r.then != pobednik.then and se_ukrstaju(pobednik, r)]

    obrazlozenje = f"Poklopilo se pravilo {pobednik.id}."
    if u_konfliktu:
        obrazlozenje += (
            f" Sa njim se ukrštaju pravila drugačijeg ishoda: {', '.join(u_konfliktu)}."
        )

    return Decision(
        value=pobednik.then,
        source="rule",
        matched_rule_id=pobednik.id,
        also_matched=[r.id for r in ostala],
        conflicting_rules=u_konfliktu,
        rationale=obrazlozenje,
    )
