"""Prikaz jednog rezultata obrade, uz objašnjenje svakog prikazanog podatka.

Uz svaki broj i svako polje stoji odgovor na tri pitanja:

* **šta prikazuje** — šta taj podatak znači za zahtev,
* **odakle dolazi** — iz teksta, iz tabele, iz pravila ili od modela,
* **kako je izračunat** — kada je u pitanju računanje (skor, pravilo, poređenje).

Iste funkcije koriste i obrada uživo i pregled sačuvanih rezultata iz test
skupa, pa se isti rezultat svuda objašnjava na isti način.
"""

from __future__ import annotations

from typing import Any

import pandas as pd
import streamlit as st

from reqproc.config import DomainConfig, Rule, RuleSet
from reqproc.models import Decision, ProcessingResult
from reqproc.rules import uslov_je_ispunjen

from . import recnik as R

# ---------------------------------------------------------------------------
# Pomoćno
# ---------------------------------------------------------------------------


def objasnjenje(
    sta: str,
    odakle: str,
    kako: str | None = None,
    *,
    oznaka: str = "Objašnjenje",
    key: str | None = None,
) -> None:
    """Dugme koje otvara kratko objašnjenje: šta, odakle, kako."""
    with st.popover(oznaka, icon=":material/help:", type="tertiary", key=key):
        st.markdown(f"**Šta prikazuje.** {sta}")
        st.markdown(f"**Odakle dolazi.** {odakle}")
        if kako:
            st.markdown(f"**Kako se računa.** {kako}")


def naslov_sa_objasnjenjem(naslov: str, sta: str, odakle: str, kako: str | None = None, *, key: str | None = None) -> None:
    """Naslov odeljka sa dugmetom za objašnjenje u istom redu."""
    with st.container(horizontal=True, vertical_alignment="center", gap="small"):
        st.markdown(f"**{naslov}**")
        objasnjenje(sta, odakle, kako, key=key)


def cinjenice(r: ProcessingResult) -> dict[str, Any]:
    """Sve što pravila vide — isto sastavljanje kao u sistemu (nodes._cinjenice)."""
    return {**r.extraction.fields, "category": r.classification.category, **r.enrichment.data}


def _uslov_tekst(ocekivano: Any) -> str:
    if isinstance(ocekivano, dict):
        op, granica = next(iter(ocekivano.items()))
        return f"{R.OPERATORI.get(op, op)} {R.naziv(granica)}"
    if isinstance(ocekivano, list):
        return "jedno od: " + ", ".join(R.naziv(v) for v in ocekivano)
    return f"= {R.naziv(ocekivano)}"


def _uslovi_pravila(pravilo: Rule) -> str:
    return " i ".join(f"{R.naziv_polja(k)} {_uslov_tekst(v)}" for k, v in pravilo.when.items())


def _pravilo(skup: RuleSet, rule_id: str | None) -> Rule | None:
    return next((p for p in skup.rules if p.id == rule_id), None)


def tabela_pravila(skup: RuleSet) -> pd.DataFrame:
    """Sva pravila jednog skupa, redom kojim se proveravaju."""
    redovi = [
        {
            "Pravilo": p.id,
            "Kada (svi uslovi moraju biti ispunjeni)": _uslovi_pravila(p),
            "Onda": R.naziv(p.then),
            "Napomena": " ".join(p.description.split()) if p.description else "",
        }
        for p in skup.rules
    ]
    redovi.append(
        {
            "Pravilo": "podrazumevano",
            "Kada (svi uslovi moraju biti ispunjeni)": "nijedno pravilo iznad nije primenljivo",
            "Onda": R.naziv(skup.default),
            "Napomena": "",
        }
    )
    return pd.DataFrame(redovi)


# ---------------------------------------------------------------------------
# Gornji deo: odluka
# ---------------------------------------------------------------------------


def _pomoc_za_odluku(naslov: str, odluka: Decision, sistem: str) -> str:
    izvor = R.IZVOR_ODLUKE.get(odluka.source, odluka.source)
    if odluka.source == "rule":
        return (
            f"**{naslov}** — odredilo ga je pravilo **{odluka.matched_rule_id}** iz "
            "podešavanja domena (YAML). Pravila se proveravaju redom i pobeđuje prvo "
            "čiji su svi uslovi ispunjeni. Detalji su na kartici *3 · Odluka*."
        )
    if odluka.source == "default":
        return (
            f"**{naslov}** — nijedno pravilo nije bilo primenljivo, pa je upotrebljena "
            "podrazumevana vrednost zapisana u podešavanju domena. Detalji su na kartici *3 · Odluka*."
        )
    if odluka.source == "llm":
        return (
            f"**{naslov}** — odredio ga je jezički model, bez pravila firme i bez podataka "
            "iz tabela. Tako radi Sistem B."
        )
    return f"**{naslov}** — izvor: {izvor}."


def _poreklo_vrste(r: ProcessingResult) -> str:
    if r.system == "rule_based":
        return "šifarnik ili ključne reči"
    if r.classification.source == "rule":
        return "šifarnik"
    return R.IZVOR_ODLUKE.get(r.classification.source, r.classification.source)


def prikazi_odluku(r: ProcessingResult, domen: DomainConfig, tacno: dict | None = None) -> None:
    """Četiri glavna podatka, status provere, sledeća akcija i zahtev za dopunu."""
    a, b, c, d = st.columns([3, 2, 2, 2])

    izvor_vrste = _poreklo_vrste(r)
    a.metric(
        "Vrsta zahteva",
        R.naziv(r.classification.category),
        icon=":material/category:",
        border=True,
        help=(
            f"**Vrsta zahteva** (`{r.classification.category}`) — u koju od "
            f"dozvoljenih vrsta zahtev spada. Izvor: {izvor_vrste}. "
            "Od vrste zavisi koja pravila i koji obavezni podaci važe."
        ),
    )
    b.metric(
        "Prioritet",
        R.naziv(r.priority.value),
        icon=":material/priority_high:",
        border=True,
        help=_pomoc_za_odluku("Prioritet", r.priority, r.system) + f" Interna oznaka: `{r.priority.value}`.",
    )
    c.metric(
        "Služba",
        R.naziv(r.routing.value),
        icon=":material/groups:",
        border=True,
        help=_pomoc_za_odluku("Služba kojoj zahtev ide", r.routing, r.system) + f" Interna oznaka: `{r.routing.value}`.",
    )
    prag = domen.review_policy.confidence_threshold
    d.metric(
        "Pouzdanost",
        R.br(r.confidence.score),
        icon=":material/verified:",
        border=True,
        help=(
            "**Skor pouzdanosti obrade**, od 0 do 1. Pokazuje koliko je obrada bila "
            "uredna i proverljiva (popunjeni podaci, poklapanje sa šifarnikom, ispravan "
            "odgovor modela, bez sukoba pravila, samoprocena modela). "
            f"Ispod praga {R.br(prag)} zahtev ide čoveku. **Nije** verovatnoća da je "
            "odluka tačna. Račun je na kartici *4 · Skor*."
        ),
    )

    if tacno is not None:
        _poredjenje_sa_tacnim(r, tacno)

    if r.requires_human_review:
        st.warning(
            "\n".join(f"- {R.razlog_provere(x)}" for x in r.review_reasons) or "Potrebna je provera.",
            icon=":material/gavel:",
            title="Označeno za ljudsku proveru",
        )
    else:
        st.success(
            "Nijedan okidač nije ispunjen i skor je iznad praga, pa se predlog može obraditi bez čoveka.",
            icon=":material/bolt:",
            title="Obrađuje se automatski",
        )
    objasnjenje(
        "Da li predlog može da se izvrši bez čoveka, ili zahtev mora da pregleda čovek — i zašto.",
        "Politika provere iz podešavanja domena (`review_policy`): spisak okidača i prag skora "
        f"({R.br(domen.review_policy.confidence_threshold)}).",
        "Zahtev ide čoveku ako je ispunjen bar jedan okidač ili je skor ispod praga. Okidači imaju "
        "prednost nad skorom: visok skor ne poništava npr. nedostajući podatak. Sistem slučaj ne "
        "ispravlja sam — samo ga označava i navodi sve razloge.",
        oznaka="Zašto ovakva odluka o proveri?",
        key=f"obj-provera-{r.system}-{id(r)}",
    )

    with st.container(border=True):
        with st.container(horizontal=True, vertical_alignment="center"):
            st.markdown(":material/arrow_forward: **Predlog sledeće akcije**")
            kljuc = r.routing.matched_rule_id or "default"
            objasnjenje(
                "Konkretan predlog šta treba uraditi. To je predlog, a ne izvršen nalog.",
                f"Šablon teksta iz podešavanja domena (`next_action_templates`), izabran po pravilu službe "
                f"koje je odlučilo — ovde `{kljuc}`.",
                "U šablon se upisuju izdvojeni podaci i podaci iz tabela. Znak „?“ znači da podatak "
                "koji šablon pominje nije poznat za ovaj zahtev.",
                key=f"obj-akcija-{r.system}-{id(r)}",
            )
        st.markdown(r.next_action or "—")

    if r.clarification_request:
        st.error(r.clarification_request, icon=":material/help:", title="Traži se dopuna od podnosioca")
        st.caption(
            "Tekst dopune se sastavlja iz opisa polja koja nedostaju (iz podešavanja domena), "
            "bez jezičkog modela — sistem ne izmišlja podatak koji nije napisan."
        )


def _poredjenje_sa_tacnim(r: ProcessingResult, tacno: dict) -> None:
    """Oznake tačno/netačno u odnosu na unapred poznat tačan odgovor iz test skupa."""
    stavke = [
        ("Vrsta", r.classification.category, tacno.get("category")),
        ("Prioritet", r.priority.value, tacno.get("priority")),
        ("Služba", r.routing.value, tacno.get("department")),
    ]
    with st.container(horizontal=True, gap="small"):
        for ime, dato, ocekivano in stavke:
            if dato == ocekivano:
                st.badge(f"{ime}: tačno", icon=":material/check:", color="green")
            else:
                st.badge(f"{ime}: netačno (tačno je {R.naziv(ocekivano)})", icon=":material/close:", color="red")


def prikazi_sazetak(r: ProcessingResult, domen: DomainConfig, tacno: dict | None = None) -> None:
    """Sažet prikaz za usku kolonu — poređenje tri sistema na prvi pogled."""
    prag = domen.review_policy.confidence_threshold
    st.metric(
        "Pouzdanost",
        R.br(r.confidence.score),
        icon=":material/verified:",
        border=True,
        help=(
            "Skor urednosti obrade, 0–1; ispod praga "
            f"{R.br(prag)} zahtev ide čoveku. Nije verovatnoća tačnosti. Račun je u detaljima, kartica *4 · Skor*."
        ),
    )
    redovi = [
        ("Vrsta", r.classification.category, r.classification.source, None, "category"),
        ("Prioritet", r.priority.value, r.priority.source, r.priority.matched_rule_id, "priority"),
        ("Služba", r.routing.value, r.routing.source, r.routing.matched_rule_id, "department"),
    ]
    for ime, vrednost, izvor, pravilo, kljuc in redovi:
        oznaka = ""
        if tacno is not None:
            oznaka = " :green[:material/check:]" if vrednost == tacno.get(kljuc) else " :red[:material/close:]"
        if kljuc == "category":
            poreklo = _poreklo_vrste(r)
        else:
            poreklo = f"pravilo {pravilo}" if pravilo else R.IZVOR_ODLUKE.get(izvor, izvor)
        st.markdown(f"**{ime}:** {R.naziv(vrednost)}{oznaka}  \n:gray[↳ {poreklo}]")

    if r.requires_human_review:
        st.warning(
            "\n".join(f"- {R.razlog_provere(x)}" for x in r.review_reasons) or "Potrebna je provera.",
            icon=":material/gavel:",
            title="Ide na ljudsku proveru",
        )
    else:
        st.success("Obrađuje se automatski", icon=":material/bolt:")
    st.caption(f":material/arrow_forward: {r.next_action}")


# ---------------------------------------------------------------------------
# Kartice sa objašnjenjem
# ---------------------------------------------------------------------------


def prikazi_detalje(r: ProcessingResult, domen: DomainConfig, trajanje_ms: float | None = None) -> None:
    """Kartice poređane redom kojim sistem radi: čitanje → podaci → odluka → skor → provere → trag."""
    kartice = st.tabs(
        [
            ":material/text_fields: 1 · Pročitano iz teksta",
            ":material/database: 2 · Nađeno u tabelama",
            ":material/account_tree: 3 · Odluka",
            ":material/speed: 4 · Skor",
            ":material/fact_check: 5 · Provere",
            ":material/timeline: 6 · Trag izvršenja",
        ]
    )
    with kartice[0]:
        prikazi_izdvajanje(r, domen)
    with kartice[1]:
        prikazi_alate(r, domen)
    with kartice[2]:
        prikazi_obrazlozenje(r, domen)
    with kartice[3]:
        prikazi_skor(r, domen)
    with kartice[4]:
        prikazi_provere(r)
    with kartice[5]:
        prikazi_trag(r, trajanje_ms)


def prikazi_izdvajanje(r: ProcessingResult, domen: DomainConfig) -> None:
    ko = {
        "rule_based": "ključnim rečima i obrascima (bez modela)",
        "direct_llm": "jezičkim modelom",
        "agentic": "jezičkim modelom",
    }[r.system]
    naslov_sa_objasnjenjem(
        "Podaci izdvojeni iz teksta",
        "Podatke koje je sistem pročitao iz slobodno napisanog zahteva: šta se traži, koliko, "
        "za koju mašinu, kako je hitnost napisana.",
        f"Iz teksta zahteva, izdvojeni {ko}. Spisak polja i njihov opis zadaju se u podešavanju domena (`fields`).",
        "Nema računanja. Kod jezičkog modela se uz svaku vrednost traži i doslovan citat iz teksta "
        "i samoprocena sigurnosti (0–1). Polje „Hitnost napisana u tekstu“ nije prioritet — "
        "prioritet kasnije računaju pravila.",
        key=f"obj-izdv-{r.system}-{id(r)}",
    )

    polja = r.extraction.fields
    redovi = []
    for spec in domen.fields:
        obavezno = spec.required or bool(
            spec.required_when
            and r.classification.category in spec.required_when.get("category", [])
        )
        vrednost = polja.get(spec.name)
        redovi.append(
            {
                "Polje": R.naziv_polja(spec.name),
                "Vrednost": R.naziv(vrednost) if vrednost is not None else "—",
                "Obavezno": "da" if obavezno else "ne",
                "Citat iz teksta": r.extraction.evidence.get(spec.name, ""),
                "Samoprocena": r.extraction.self_confidence.get(spec.name),
                "Opis polja (iz podešavanja)": " ".join(spec.description.split()),
            }
        )
    st.dataframe(
        pd.DataFrame(redovi),
        hide_index=True,
        column_config={
            "Obavezno": st.column_config.TextColumn(
                help="Da li je polje obavezno za ovu vrstu zahteva. Ako obavezno polje nedostaje, zahtev ide čoveku i traži se dopuna."
            ),
            "Citat iz teksta": st.column_config.TextColumn(
                help="Deo teksta iz kog je model pročitao vrednost. Olakšava proveru, ali se automatski ne proverava."
            ),
            "Samoprocena": st.column_config.NumberColumn(
                format="%.2f",
                help="Koliko je model sam rekao da je siguran (0–1). Ulazi u skor sa najmanjom težinom.",
            ),
        },
    )
    if r.validation.missing_fields:
        st.caption(
            ":material/error: Nedostaju obavezni podaci: "
            + ", ".join(R.naziv_polja(p) for p in r.validation.missing_fields)
        )
    if r.system == "rule_based":
        st.caption(
            "Sistem A nema jezički model, pa nema ni citata ni samoprocene: naziv artikla nalazi "
            "poređenjem delova teksta sa šifarnikom, a količinu i oznake obrascima."
        )


def prikazi_alate(r: ProcessingResult, domen: DomainConfig) -> None:
    naslov_sa_objasnjenjem(
        "Pretraga tabela (alati)",
        "Šta je sistem našao u podacima firme: šifru artikla, stanje zaliha, kritičnost mašine. "
        "Tih podataka nema u tekstu zahteva.",
        "Iz tabela u `data/reference/` (simulirani informacioni sistem firme: šifarnik, magacin, mašine). "
        "Koji alat čita koju tabelu zadato je u podešavanju domena (`tools`).",
        "Alati se pokreću redom; kasniji koriste rezultat ranijih (npr. provera zaliha koristi pronađenu "
        "šifru). Neke činjenice su izvedene poređenjem, npr. „zaliha ispod minimuma“ = na stanju < minimum.",
        key=f"obj-alati-{r.system}-{id(r)}",
    )
    if not r.enrichment.tool_calls:
        st.info(
            "Ovaj sistem ne pristupa tabelama. Sistem B odluku donosi samo iz teksta — "
            "ne zna ni zalihe ni kritičnost mašine. To je jedna od dve glavne razlike prema Sistemu C.",
            icon=":material/block:",
        )
        return

    specifikacije = {t.name: t for t in domen.tools}
    for poziv in r.enrichment.tool_calls:
        spec = specifikacije.get(poziv.tool)
        if poziv.skipped:
            oznaka, boja, ikona = "Preskočeno", "gray", ":material/skip_next:"
            opis = "nije pokrenut: nedostaje ulazni podatak ili se alat ne primenjuje na ovu vrstu zahteva (to nije greška)"
        elif not poziv.ok:
            oznaka, boja, ikona = "Otkaz", "red", ":material/error:"
            opis = poziv.error or "tehnička greška"
        elif not poziv.matched:
            oznaka, boja, ikona = "Nije pronađeno", "orange", ":material/search_off:"
            opis = "pokrenut, ali u tabeli nema odgovarajućeg zapisa — zato zahtev ide čoveku"
        else:
            oznaka, boja, ikona = "Pronađeno", "green", ":material/check_circle:"
            opis = "pronađen odgovarajući zapis"

        with st.container(border=True):
            with st.container(horizontal=True, vertical_alignment="center", gap="small"):
                st.badge(oznaka, icon=ikona, color=boja)
                st.markdown(f"**{R.ALATI.get(poziv.tool, poziv.tool)}** · `{poziv.tool}`")
            st.caption(opis)
            if spec is not None:
                ulaz = ", ".join(f"{R.naziv_polja(k)} = „{R.naziv(v)}“" for k, v in poziv.arguments.items())
                st.markdown(
                    f"- **Tabela:** `{spec.source}`\n"
                    f"- **Način:** {R.NACIN_PRETRAGE.get(spec.match, spec.match)}"
                    + (f" (prag sličnosti {R.br(spec.min_score)})" if spec.match == "fuzzy" else "")
                    + f"\n- **Traženo:** {ulaz or '—'}"
                )
            if isinstance(poziv.result, dict) and poziv.result:
                izvedene = {d.name: d for d in (spec.derived if spec else [])}
                redovi = []
                for k, v in poziv.result.items():
                    kako = "pročitano iz tabele"
                    if k in izvedene:
                        d = izvedene[k]
                        desno = R.naziv_polja(d.right) if d.right else R.naziv(d.value)
                        kako = f"izračunato: {R.naziv_polja(d.left)} {R.OPERATORI.get(d.op, d.op)} {desno}"
                    elif spec is not None and k == spec.score_fact:
                        kako = "sličnost naziva iz teksta i naziva u tabeli (0–1)"
                    redovi.append({"Činjenica": R.naziv_polja(k), "Vrednost": R.naziv(v), "Kako je dobijena": kako})
                st.dataframe(pd.DataFrame(redovi), hide_index=True)


def _prikazi_pravilo(naslov: str, odluka: Decision, skup: RuleSet, fakti: dict, key: str) -> None:
    with st.container(border=True):
        st.markdown(f"**{naslov}: {R.naziv(odluka.value)}**")
        if odluka.source == "rule":
            pravilo = _pravilo(skup, odluka.matched_rule_id)
            st.markdown(f"Odlučilo je pravilo **{odluka.matched_rule_id}**" + (
                f" — _{' '.join(pravilo.description.split())}_" if pravilo and pravilo.description else ""
            ))
            if pravilo is not None:
                redovi = [
                    {
                        "Uslov": R.naziv_polja(k),
                        "Pravilo traži": _uslov_tekst(v),
                        "Vrednost u ovom zahtevu": R.naziv(fakti.get(k)),
                        "Ispunjeno": "da" if k in fakti and uslov_je_ispunjen(v, fakti[k]) else "ne",
                    }
                    for k, v in pravilo.when.items()
                ]
                st.dataframe(pd.DataFrame(redovi), hide_index=True)
            if odluka.conflicting_rules:
                st.error(
                    "Istovremeno su se poklopila i pravila "
                    + ", ".join(odluka.conflicting_rules)
                    + " sa drugačijim ishodom, a nijedno nije specifičnije. To je sukob u politici, pa zahtev ide čoveku.",
                    icon=":material/call_split:",
                )
            elif odluka.also_matched:
                st.caption(
                    "Poklopila su se i pravila " + ", ".join(odluka.also_matched)
                    + ", ali ona nisu u sukobu: pobeđuje prvo po redosledu, a ostala su opštija ili daju isti ishod."
                )
        elif odluka.source == "default":
            st.markdown(
                f"Nijedno pravilo nije bilo primenljivo, pa je upotrebljena **podrazumevana vrednost** "
                f"iz podešavanja: {R.naziv(skup.default)}."
            )
            redovi = []
            for p in skup.rules:
                for k, v in p.when.items():
                    if k not in fakti or not uslov_je_ispunjen(v, fakti[k]):
                        redovi.append(
                            {
                                "Pravilo": p.id,
                                "Ishod pravila": R.naziv(p.then),
                                "Neispunjen uslov": f"{R.naziv_polja(k)} {_uslov_tekst(v)}",
                                "Vrednost u ovom zahtevu": R.naziv(fakti.get(k)) if k in fakti else "nepoznata",
                            }
                        )
                        break
            if redovi:
                st.caption("Zašto nijedno pravilo nije primenljivo — za svako pravilo prvi uslov koji nije ispunjen:")
                st.dataframe(pd.DataFrame(redovi), hide_index=True)
        elif odluka.source == "llm":
            st.markdown(
                "Odredio ga je **jezički model**, samo na osnovu teksta — bez pravila firme i bez "
                "podataka o zalihama i mašinama."
            )
        else:
            st.markdown(f"Izvor: {R.IZVOR_ODLUKE.get(odluka.source, odluka.source)}.")

        with st.popover("Sva pravila (redosled je bitan)", icon=":material/list:", type="tertiary", key=key):
            st.caption(
                "Pravila se proveravaju odozgo nadole i pobeđuje prvo čiji su svi uslovi ispunjeni. "
                "Zapisana su u podešavanju domena (YAML), pa se politika menja bez programiranja."
            )
            st.dataframe(tabela_pravila(skup), hide_index=True)


def prikazi_obrazlozenje(r: ProcessingResult, domen: DomainConfig) -> None:
    naslov_sa_objasnjenjem(
        "Odakle je odluka došla",
        "Za svaku odluku — vrstu, prioritet i službu — ko ju je doneo i zašto.",
        "Kod sistema A i C iz zapisanih pravila firme u podešavanju domena (`priority_rules`, "
        "`routing_rules`); kod sistema B od jezičkog modela.",
        "Pravilo ima uslove („kada“) i ishod („onda“). Uslovi se porede sa podacima iz teksta i "
        "iz tabela. Pobeđuje prvo pravilo čiji su svi uslovi ispunjeni; ako nijedno nije, važi "
        "podrazumevana vrednost.",
        key=f"obj-odluka-{r.system}-{id(r)}",
    )

    with st.container(border=True):
        st.markdown(f"**Vrsta zahteva: {R.naziv(r.classification.category)}**")
        if r.classification.source == "rule" and r.system == "agentic":
            st.markdown(
                "Preuzeta je **iz šifarnika**: artikal je pouzdano prepoznat, a njegova vrsta je tamo "
                "zapisana, pa se ne pogađa."
            )
        elif r.system == "rule_based":
            st.markdown("Određena je **iz šifarnika** ako je artikal prepoznat, a inače **glasanjem ključnih reči**.")
        else:
            st.markdown("Predložio ju je **jezički model** uz izdvajanje podataka.")
        if r.classification.rationale:
            st.caption(r.classification.rationale)

    fakti = cinjenice(r)
    _prikazi_pravilo("Prioritet", r.priority, domen.priority_rules, fakti, key=f"pr-{r.system}-{id(r)}")
    _prikazi_pravilo("Služba", r.routing, domen.routing_rules, fakti, key=f"rt-{r.system}-{id(r)}")


def prikazi_skor(r: ProcessingResult, domen: DomainConfig) -> None:
    prag = domen.review_policy.confidence_threshold
    naslov_sa_objasnjenjem(
        "Skor pouzdanosti — kako je izračunat",
        "Koliko je obrada bila uredna i proverljiva. Služi da se nesigurni slučajevi pošalju čoveku. "
        "Nije verovatnoća da je odluka tačna.",
        "Pet merljivih signala iz same obrade; njihove težine su zapisane u podešavanju domena (`confidence_weights`).",
        "Skor = zbir (težina × vrednost) po komponentama. Svaka vrednost je između 0 i 1, a težine "
        "zajedno daju 1, pa je i skor između 0 i 1.",
        key=f"obj-skor-{r.system}-{id(r)}",
    )
    komp = r.confidence.components
    tez = r.confidence.weights
    if not komp:
        st.caption("Skor nije izračunat.")
        return

    redovi = []
    for ime, vrednost in komp.items():
        opis = R.KOMPONENTE_SKORA.get(ime, {"naziv": ime, "meri": "", "racun": ""})
        tezina = tez.get(ime, 0.0)
        redovi.append(
            {
                "Komponenta": opis["naziv"],
                "Šta meri": opis["meri"],
                "Kako se dobija vrednost": opis["racun"],
                "Vrednost": vrednost,
                "Težina": tezina,
                "Doprinos": round(vrednost * tezina, 4),
            }
        )
    st.dataframe(
        pd.DataFrame(redovi),
        hide_index=True,
        column_order=["Komponenta", "Vrednost", "Težina", "Doprinos", "Kako se dobija vrednost", "Šta meri"],
        column_config={
            "Komponenta": st.column_config.TextColumn(width="medium"),
            "Vrednost": st.column_config.ProgressColumn(format="%.2f", min_value=0.0, max_value=1.0, width="small"),
            "Težina": st.column_config.NumberColumn(format="%.2f", help="Iz podešavanja domena; zbir težina je 1."),
            "Doprinos": st.column_config.NumberColumn(format="%.3f", help="Težina × vrednost. Zbir doprinosa je skor."),
        },
    )
    zbir = sum(x["Doprinos"] for x in redovi)
    ishod = "ispod praga → zahtev ide čoveku" if r.confidence.score < prag else "iznad praga"
    st.markdown(
        f"**Skor = zbir doprinosa = {R.br(zbir, 3)} ≈ {R.br(r.confidence.score)}** · prag za ljudsku "
        f"proveru je **{R.br(prag)}** → {ishod}."
    )
    if r.system == "direct_llm":
        st.caption(
            "Sistem B nema pristup šifarniku, pa ne može da izračuna „poklapanje sa šifarnikom“. "
            "Ta komponenta se ne računa kao nula (to bi značilo „ne poklapa se“, a zapravo se ne zna), "
            "nego se njena težina srazmerno raspoređuje na ostale četiri."
        )
    if r.system == "rule_based":
        st.caption(
            "Sistem A nema jezički model: samoprocena je neutralnih 0,5, a „ispravan oblik odgovora“ je 1, "
            "jer ne postoji odgovor modela koji bi mogao biti neispravan."
        )
    st.caption(
        "Važno: bezuslovni okidači (npr. nedostaje podatak, artikal nije nađen) šalju zahtev čoveku "
        "i kada je skor visok. U eksperimentu je 9 od 152 automatski obrađena zahteva imalo pogrešnu "
        "odluku uz skor između 0,95 i 0,99 — skor ne otkriva sve greške."
    )


def prikazi_provere(r: ProcessingResult) -> None:
    naslov_sa_objasnjenjem(
        "Nalazi provere",
        "Sve što provera podataka smatra problematičnim: šta nedostaje, šta nije ispravno, šta je sumnjivo.",
        "Provera prema podešavanju domena: obavezna polja, dozvoljene vrednosti i opsezi; uz to nalazi "
        "alata i detektora ubačenih naredbi.",
        "Svaki nalaz ima kod i težinu. Nalaz težine „greška“ uvek šalje zahtev čoveku; "
        "„upozorenje“ samo ako je navedeno u politici provere.",
        key=f"obj-provere-{r.system}-{id(r)}",
    )
    if not r.validation.issues:
        st.success("Nema nalaza — zahtev je kompletan i ispravan.", icon=":material/check_circle:")
        return
    for nalaz in r.validation.issues:
        kod = nalaz.code.value
        ikona = {"error": ":material/error:", "warning": ":material/warning:", "info": ":material/info:"}[nalaz.severity]
        prikaz = {"error": st.error, "warning": st.warning, "info": st.info}[nalaz.severity]
        polje = f" · {R.naziv_polja(nalaz.field)}" if nalaz.field else ""
        prikaz(
            f"{nalaz.message}\n\n*Težina: {R.TEZINA_NALAZA[nalaz.severity]}. Kod: `{kod}`.*",
            icon=ikona,
            title=f"{R.NALAZI.get(kod, kod)}{polje}",
        )


def prikazi_trag(r: ProcessingResult, trajanje_ms: float | None) -> None:
    t = r.trace
    naslov_sa_objasnjenjem(
        "Trag izvršenja",
        "Tehnički zapis obrade: koji model je korišćen, koliko puta je pozvan, koliko teksta je "
        "poslato i primljeno i koliko je trajao svaki korak.",
        "Beleži ga sam sistem tokom obrade (`trace`). Isti zapis u eksperimentu služi za merenje vremena i troška.",
        "Tokeni su delovi reči kojima model meri tekst; po njima se plaća poziv. „Iz keša“ su ulazni "
        "tokeni koje je provajder već video (ista uputstva) i naplaćuje ih jeftinije.",
        key=f"obj-trag-{r.system}-{id(r)}",
    )
    x, y, z, w = st.columns(4)
    x.metric(
        "Model",
        t.model or "—",
        icon=":material/smart_toy:",
        border=True,
        help="Jezički model koji je obradio zahtev. Kod Sistema A modela nema (`rule_based`).",
    )
    y.metric(
        "Poziva modela",
        t.llm_calls,
        icon=":material/sync:",
        border=True,
        help="Sistem C: jedan poziv, a drugi samo ako vrsta ostane neodređena. Sistem B: uvek jedan. Sistem A: nijedan.",
    )
    z.metric(
        "Tokeni (ulaz → izlaz)",
        f"{t.tokens_in} → {t.tokens_out}",
        icon=":material/token:",
        border=True,
        help=f"Ulaz: uputstva + tekst zahteva; izlaz: odgovor modela. Od ulaznih, {t.tokens_cached} iz keša.",
    )
    ukupno = trajanje_ms if trajanje_ms is not None else t.total_ms
    w.metric(
        "Trajanje",
        f"{R.br(ukupno / 1000, 1)} s" if ukupno >= 1000 else f"{ukupno:.0f} ms",
        icon=":material/schedule:",
        border=True,
        help="Vreme od prijema teksta do gotovog predloga. Najveći deo kod B i C je čekanje na odgovor modela.",
    )
    if t.retries:
        st.caption(f":material/refresh: Ponovnih pokušaja: {t.retries} (odgovor modela nije imao ispravan oblik).")
    if t.step_timings_ms:
        podaci = pd.DataFrame(
            {
                "Korak": [R.KORACI.get(k, k) for k in t.step_timings_ms],
                "Šta radi": [R.OPIS_KORAKA.get(k, "") for k in t.step_timings_ms],
                "Trajanje (ms)": [round(v, 1) for v in t.step_timings_ms.values()],
            }
        )
        st.dataframe(
            podaci,
            hide_index=True,
            column_config={
                "Trajanje (ms)": st.column_config.ProgressColumn(
                    format="%.1f", min_value=0.0, max_value=max(podaci["Trajanje (ms)"].max(), 1.0)
                )
            },
        )
        st.caption("Korake 3–7 radi običan program, bez veštačke inteligencije — zato traju delove milisekunde.")
    elif r.system == "direct_llm":
        st.caption("Sistem B ima samo jedan korak: jedan poziv modelu.")
    elif r.system == "rule_based":
        st.caption("Sistem A ne poziva model; ceo zahtev obradi za nekoliko milisekundi.")
    if t.errors:
        st.error("\n".join(t.errors), icon=":material/error:")
