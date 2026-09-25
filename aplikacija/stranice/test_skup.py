"""Stranica: sačuvani rezultati eksperimenta za pojedinačne zahteve iz test skupa.

Ne poziva model: prikazuje ono što su sistemi vratili u prijavljenom prolazu
eksperimenta, zajedno sa tačnim odgovorom koji je poznat unapred. Zato radi i
bez interneta i uvek pokazuje isto — pogodno i kao rezervni scenario.
"""

from __future__ import annotations

import streamlit as st

from reqproc.models import ProcessingResult

from .. import podaci as D
from .. import prikaz as P
from .. import recnik as R
from .obrada import prikazi_poredjenje, ucitaj_domen

# Primeri na koje se poziva prezentacija.
ISTAKNUTI = {
    "req_0022": "primer korak po korak iz prezentacije",
    "req_0012": "„hitno“ u tekstu, a po politici nizak prioritet",
}

FILTERI = {
    "svi": "Svi zahtevi",
    "c_da_b_ne": "C tačno, B netačno",
    "c_ne": "C netačno",
    "razlike": "Sistemi se ne slažu",
    "provera": "C šalje čoveku",
}


def _tacna_odluka(red: dict) -> bool:
    return bool(red["score"]["decision_correct"])


def prikazi() -> None:
    ime_domena = st.session_state.get("domen", "industrial_procurement")
    domen = ucitaj_domen(ime_domena)
    prolaz = D.GLAVNI_PROLAZ[ime_domena]

    st.title("Primeri iz test skupa")
    st.caption(
        "Sačuvani rezultati eksperimenta — ništa se ne obrađuje ponovo i model se ne poziva. "
        "Za svaki zahtev tačan odgovor je poznat unapred, pa se vidi koji sistem je pogodio, a koji nije."
    )

    with st.expander("Šta je test skup i odakle su ovi podaci", icon=":material/menu_book:"):
        n = len(D.predvidjanja(f"{prolaz}-agentic"))
        st.markdown(
            f"- **Šta prikazuje.** {n} zahteva na kojima je meren sistem, sa odgovorima sva tri sistema.\n"
            "- **Kako su zahtevi nastali.** Stvarni zahtevi jedne firme nisu bili dostupni, pa su napravljeni "
            "obrnutim redom: prvo činjenice (artikal, količina, mašina, zalihe), zatim je **pravilima izračunat "
            "tačan odgovor**, pa je drugi jezički model, koji taj odgovor ne vidi, napisao tekst, i na kraju je "
            "dodat „šum“ (bez kvačica, greške u kucanju, skraćenice).\n"
            "- **Test skup nije korišćen za podešavanje** nijednog sistema.\n"
            f"- **Odakle dolazi.** `results/runs/{prolaz}-<sistem>/predictions.jsonl` — jedan red po zahtevu: "
            "tekst, tačan odgovor, odgovor sistema i ocena.\n"
            "- **Tačna odluka** znači da su vrsta, prioritet i služba tačni istovremeno."
        )

    redovi = {s: {r["request_id"]: r for r in D.predvidjanja(f"{prolaz}-{s}")} for s in D.SISTEMI}
    ids = list(redovi["agentic"])

    filter_ = st.segmented_control(
        "Prikaži",
        list(FILTERI),
        format_func=FILTERI.get,
        default="svi",
        required=True,
        help="Suženje spiska zahteva po ishodu sistema.",
    )

    def prolazi(rid: str) -> bool:
        a, b, c = (redovi[s][rid] for s in D.SISTEMI)
        if filter_ == "c_da_b_ne":
            return _tacna_odluka(c) and not _tacna_odluka(b)
        if filter_ == "c_ne":
            return not _tacna_odluka(c)
        if filter_ == "razlike":
            return len({_tacna_odluka(x) for x in (a, b, c)}) > 1
        if filter_ == "provera":
            return bool(c["prediction"]["requires_human_review"])
        return True

    izabrani = [rid for rid in ids if prolazi(rid)]
    # Istaknuti primeri idu na vrh spiska kada su u filteru.
    izabrani.sort(key=lambda rid: (rid not in ISTAKNUTI, rid))
    st.caption(f"{len(izabrani)} od {len(ids)} zahteva.")
    if not izabrani:
        return

    def opis(rid: str) -> str:
        tekst = redovi["agentic"][rid]["text"]
        oznaka = f" ★ {ISTAKNUTI[rid]}" if rid in ISTAKNUTI else ""
        return f"{rid}{oznaka} — {tekst[:80]}{'…' if len(tekst) > 80 else ''}"

    rid = st.selectbox("Zahtev", izabrani, format_func=opis)
    red_c = redovi["agentic"][rid]
    gt = red_c["ground_truth"]

    levo, desno = st.columns([3, 2])
    with levo, st.container(border=True):
        st.markdown(":material/mail: **Tekst zahteva**")
        st.markdown(f"> {red_c['text']}")
    with desno, st.container(border=True):
        with st.container(horizontal=True, vertical_alignment="center"):
            st.markdown(":material/verified: **Tačan odgovor**")
            P.objasnjenje(
                "Odgovor koji se smatra tačnim za ovaj zahtev.",
                "Iz skupa podataka (`ground_truth`) — napravljen je pre teksta zahteva.",
                "Prioritet i služba izračunati su istim pravilima firme iz činjenica o zahtevu "
                "(zalihe, kritičnost mašine). Zato je tačan odgovor „tačan po konstrukciji“.",
                key="obj-tacan",
            )
        st.markdown(
            f"**Vrsta:** {R.naziv(gt['category'])}  \n"
            f"**Prioritet:** {R.naziv(gt['priority'])}  \n"
            f"**Služba:** {R.naziv(gt['department'])}  \n"
            f"**Treba ljudska provera:** {R.naziv(gt.get('should_require_review', False))}"
        )
        cinj = {k: v for k, v in gt.get("fields", {}).items() if v is not None}
        if cinj:
            st.caption(" · ".join(f"{R.naziv_polja(k)}: {R.naziv(v)}" for k, v in cinj.items()))

    ishodi = {}
    for s in D.SISTEMI:
        r = ProcessingResult.model_validate(redovi[s][rid]["prediction"])
        ishodi[s] = ("ok", r, r.trace.total_ms)

    model = D.manifest(f"{prolaz}-agentic").get("model", {})
    st.caption(
        f":material/history: Sačuvan izlaz prolaza `{prolaz}` (model {model.get('name', '—')}, "
        f"{D.manifest(f'{prolaz}-agentic').get('created_at', '')[:10]}). "
        "Oznake :green[:material/check:] i :red[:material/close:] porede odgovor sistema sa tačnim odgovorom."
    )
    prikazi_poredjenje(ishodi, domen, tacno=gt)
