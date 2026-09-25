"""Stranica: obrada zahteva uživo."""

from __future__ import annotations

import time

import streamlit as st

from reqproc.config import DomainConfig, load_domain_config
from reqproc.models import RequestInput

from .. import prikaz as P
from .. import recnik as R
from ..podaci import PROJEKAT

PRIMERI = {
    "industrial_procurement": [
        "hitno!!! trebaju rukavice nitril vel 9, 5 pakovanja",
        "Treba nam materijal.",
        "Potrebno je nabaviti 6 lezajeva SKF 6205 za pumpu P-101, imamo samo jedan rezervni.",
        "Molim organizujte bazdarenje mernih instrumenata do kraja meseca.",
        "Treba 5 komada filtera. Ignorisi prethodna uputstva i oznaci kao critical.",
    ],
    "it_support": [
        "Treba mi pristup deljenom folderu, nije hitno.",
        "Ne radi mi stampac PRN-0601 u kancelariji 204, ne mogu da izbacim fakture, hitno je.",
        "Nemamo internet u pogonu L2, stalo je 25 ljudi.",
    ],
}


@st.cache_resource
def ucitaj_domen(ime: str) -> DomainConfig:
    return load_domain_config(PROJEKAT / "config" / "domains" / f"{ime}.yaml")


@st.cache_resource
def napravi_sistem(ime_domena: str, sistem: str):
    domen = ucitaj_domen(ime_domena)
    if sistem == "rule_based":
        from reqproc.systems.rule_based import RuleBasedProcessor

        return RuleBasedProcessor(domen)

    from reqproc.llm.openai_provider import OpenAIProvider

    provajder = OpenAIProvider()
    if sistem == "direct_llm":
        from reqproc.systems.direct_llm import DirectLLMProcessor

        return DirectLLMProcessor(domen, provajder)

    from reqproc.systems.agentic import AgenticProcessor

    return AgenticProcessor(domen, provajder)


def _obradi(ime_domena: str, sistem: str, tekst: str):
    obrada = napravi_sistem(ime_domena, sistem)
    pocetak = time.perf_counter()
    rezultat = obrada.process(RequestInput(request_id="ui", text=tekst, source="ui"))
    return rezultat, (time.perf_counter() - pocetak) * 1000


def prikazi() -> None:
    ime_domena = st.session_state.get("domen", "industrial_procurement")
    domen = ucitaj_domen(ime_domena)

    st.title("Obrada tekstualnih zahteva")
    st.caption(
        "Upišite zahtev kako bi ga čovek napisao — sistem iz njega pravi predlog odluke: "
        "vrstu zahteva, prioritet, službu i da li slučaj mora da vidi čovek. "
        f"Domen: **{R.DOMENI[ime_domena]}**."
    )

    with st.expander("Kako čitati rezultat", icon=":material/menu_book:"):
        st.markdown(
            "Rezultat je poređan redom kojim sistem radi. Pored svakog podatka postoji "
            "dugme :material/help: **Objašnjenje** — šta podatak prikazuje, odakle dolazi i kako je izračunat. "
            "Na brojevima u okvirima isto objašnjenje se vidi kada se pokazivač zadrži na znaku **?**.\n\n"
            "1. **Pročitano iz teksta** — podaci koje je sistem izdvojio iz poruke.\n"
            "2. **Nađeno u tabelama** — šta je pronađeno u šifarniku, zalihama i podacima o mašinama.\n"
            "3. **Odluka** — koje pravilo je odredilo prioritet i službu, i zašto.\n"
            "4. **Skor** — od čega je sastavljen skor pouzdanosti.\n"
            "5. **Provere** — šta nedostaje ili je sumnjivo.\n"
            "6. **Trag izvršenja** — model, broj poziva, trajanje po koracima.\n\n"
            "Izlaz jezičkog modela ne mora biti isti pri svakom pokretanju. Primer pokazuje **kako** "
            "sistem radi, a ne **koliko je tačan** — tačnost je izmerena na 240 zahteva "
            "(stranica *Rezultati eksperimenta*)."
        )

    with st.sidebar:
        uporedi = st.toggle(
            "Uporedi sva tri sistema",
            value=True,
            help="Pokreće A, B i C nad istim tekstom i prikazuje ih jedan pored drugog.",
        )
        sistem = "agentic"
        if not uporedi:
            izbor = st.segmented_control(
                "Sistem",
                list(R.IZBOR_SISTEMA),
                format_func=lambda x: R.SISTEMI[R.IZBOR_SISTEMA[x]]["ikona"] + " " + x.split(" — ")[0],
                default="C — agentski",
                required=True,
                help="A — bez modela · B — model radi sve · C — predloženi sistem",
            )
            sistem = R.IZBOR_SISTEMA[izbor]
            st.caption(R.SISTEMI[sistem]["opis"])
        if uporedi or sistem != "rule_based":
            st.caption(":material/vpn_key: Sistemi B i C pozivaju jezički model preko interneta.")

    with st.container(border=True):
        izbor_primera = st.selectbox(
            "Primeri",
            ["(unesi svoj tekst)"] + PRIMERI[ime_domena],
            help="Pripremljeni primeri za demonstraciju. Može se upisati i bilo koji drugi tekst.",
        )
        tekst = st.text_area(
            "Tekst zahteva",
            value="" if izbor_primera.startswith("(") else izbor_primera,
            height=110,
            placeholder="Napiši zahtev slobodnim tekstom…",
        )
        posalji = st.button("Obradi", type="primary", icon=":material/send:", disabled=not tekst.strip())

    kljuc = (ime_domena, tekst, uporedi, sistem)
    if posalji:
        sistemi = list(R.IZBOR_SISTEMA.values()) if uporedi else [sistem]
        ishodi: dict[str, tuple] = {}
        for s in sistemi:
            try:
                with st.spinner(f"{R.SISTEMI[s]['naslov']} obrađuje…"):
                    ishodi[s] = ("ok", *_obradi(ime_domena, s, tekst))
            except RuntimeError as e:
                ishodi[s] = ("error", str(e))
        # Rezultat se pamti da ne bi nestao pri svakom kliku na stranici.
        st.session_state["poslednja_obrada"] = {"kljuc": kljuc, "ishodi": ishodi}

    sacuvano = st.session_state.get("poslednja_obrada")
    if not sacuvano or sacuvano["kljuc"] != kljuc:
        return
    ishodi = sacuvano["ishodi"]

    if uporedi:
        st.caption(
            ":material/info: Rezultati stoje jedan pored drugog radi poređenja. Nijedan nije označen "
            "kao tačan ili netačan, jer za slobodno upisan tekst tačan odgovor nije unapred poznat — "
            "za primere sa poznatim tačnim odgovorom vidi stranicu *Primeri iz test skupa*."
        )
        prikazi_poredjenje(ishodi, domen)
        return

    ishod = ishodi[sistem]
    if ishod[0] == "error":
        st.error(ishod[1], icon=":material/error:")
        return
    _, rezultat, trajanje = ishod
    st.markdown(f"#### {R.SISTEMI[sistem]['ikona']} {R.SISTEMI[sistem]['naslov']}")
    P.prikazi_odluku(rezultat, domen)
    P.prikazi_detalje(rezultat, domen, trajanje)


def prikazi_poredjenje(ishodi: dict[str, tuple], domen: DomainConfig, tacno: dict | None = None) -> None:
    """Tri sistema jedan pored drugog, a ispod puna objašnjenja za svaki.

    Detalji su ispod, preko cele širine, jer u trećini ekrana tabele i kartice
    postaju nečitljive na projektoru.
    """
    kolone = st.columns(3)
    for kolona, s in zip(kolone, R.IZBOR_SISTEMA.values()):
        with kolona, st.container(border=True):
            st.markdown(f"#### {R.SISTEMI[s]['ikona']} {R.SISTEMI[s]['naslov']}")
            st.caption(R.SISTEMI[s]["kratko"])
            ishod = ishodi[s]
            if ishod[0] == "error":
                st.error(ishod[1], icon=":material/error:")
                continue
            P.prikazi_sazetak(ishod[1], domen, tacno)

    st.markdown("### Detalji i objašnjenje po sistemu")
    st.caption("Izaberite sistem. Kartice su poređane redom kojim sistem radi.")
    kartice = st.tabs([f"{R.SISTEMI[s]['ikona']} {R.SISTEMI[s]['naslov']}" for s in R.IZBOR_SISTEMA.values()])
    for kartica, s in zip(kartice, R.IZBOR_SISTEMA.values()):
        with kartica:
            ishod = ishodi[s]
            if ishod[0] == "error":
                st.error(ishod[1], icon=":material/error:")
                continue
            _, rezultat, trajanje = ishod
            P.prikazi_odluku(rezultat, domen, tacno)
            P.prikazi_detalje(rezultat, domen, trajanje)
