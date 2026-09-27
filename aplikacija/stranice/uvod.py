"""Stranica: kratko uputstvo šta rade tri sistema i kako se koristi aplikacija."""

from __future__ import annotations

import streamlit as st

from .. import podaci as D
from .. import recnik as R
from .. import stil as S

TOK = """
digraph {
  rankdir=LR; bgcolor="transparent";
  node [shape=box, style="rounded,filled", fontname="Helvetica", fontsize=14, fontcolor="#E6EEEF", color="#2B4B52", fillcolor="#15333A", margin="0.22,0.14"];
  edge [color="#8FA3A7", fontcolor="#9FB4B7", fontname="Helvetica", fontsize=11];
  poruka [label="Poruka\\nobičan tekst"];
  model  [label="Model čita\\ni izdvaja podatke", fillcolor="#14525A", color="#3FB8AF"];
  alati  [label="Program proverava\\nšifarnik i zalihe"];
  pravila[label="Pravila firme\\nodređuju prioritet\\ni službu"];
  auto   [label="Predlog odluke", fillcolor="#173F31", color="#4CC38A"];
  covek  [label="Ljudska provera", fillcolor="#43331A", color="#E0A04A"];
  poruka -> model -> alati -> pravila -> auto;
  pravila -> covek [label="nešto nedostaje\\nili je nesigurno"];
}
"""

SISTEMI = [
    (
        "rule_based",
        "Bez jezičkog modela",
        [
            "Traži ključne reči i obrasce u tekstu (npr. „hitno“, „kom“, oznaku mašine).",
            "Naziv artikla pronalazi poređenjem delova teksta sa šifarnikom.",
            "Proverava iste tabele i primenjuje ista pravila firme kao sistem C.",
        ],
        "Brz i besplatan, ali ne razume rečenicu.",
    ),
    (
        "direct_llm",
        "Model radi sve",
        [
            "Jedan poziv jezičkom modelu.",
            "Model sam određuje vrstu zahteva, prioritet i službu.",
            "Ne vidi šifarnik, zalihe ni pravila firme.",
        ],
        "Dobro čita tekst, ali prioritet pogađa po tonu poruke.",
    ),
    (
        "agentic",
        "Predloženi sistem",
        [
            "Jezički model samo čita tekst i izdvaja podatke.",
            "Program proverava šifarnik, zalihe i podatke o mašini.",
            "Pravila firme određuju prioritet i službu; nesigurno ide čoveku.",
        ],
        "Model čita, a odluku donose podaci i pravila.",
    ),
]


def _tacnost(sistem: str) -> float | None:
    prolaz = f"{D.GLAVNI_PROLAZ['industrial_procurement']}-{sistem}"
    if not D.postoji(prolaz):
        return None
    return D.metrike(prolaz)["metrics"]["end_to_end"]["decision_correct_rate"]


def prikazi() -> None:
    S.hero(
        "PRAKTIČNI DEO MASTER RADA",
        "Obrada tekstualnih zahteva",
        "Sistem prima zahtev napisan običnim tekstom, na primer poruku iz pogona, i vraća predlog "
        "odluke: vrstu zahteva, prioritet, službu kojoj zahtev ide i da li zahtev treba da pogleda čovek.",
    )

    # Ključni brojevi iz testiranja, čitani iz results/.
    kolone = st.columns(4)
    for kolona, (s, _, _, _) in zip(kolone, SISTEMI):
        v = _tacnost(s)
        kolona.html(S.kpi(f"Sistem {S.SISTEM_SLOVO[s]}: tačna odluka", R.pct(v) if v is not None else "—",
                          S.SISTEM_BOJA[s], "na 240 test zahteva"))
    kolone[3].html(S.kpi("Test skup", "240", S.TEKST, "zahteva sa poznatim tačnim odgovorom"))

    st.subheader("Tri sistema na istom zahtevu")
    kolone = st.columns(3)
    for kolona, (s, ime, koraci, ukratko) in zip(kolone, SISTEMI):
        with kolona, st.container(border=True, height="stretch"):
            st.html(S.zaglavlje_sistema(s, f"Sistem {S.SISTEM_SLOVO[s]}", ime))
            st.markdown("\n".join(f"{i}. {k}" for i, k in enumerate(koraci, 1)))
            st.caption(ukratko)

    st.subheader("Kako radi predloženi sistem")
    with st.container(border=True):
        st.graphviz_chart(TOK, width="stretch")

    levo, desno = st.columns(2)
    with levo, st.container(border=True, height="stretch"):
        st.markdown("#### :material/fact_check: Šta znači rezultat")
        st.html(
            '<div class="odluka">'
            f'<span class="lbl">Prioritet</span><span>{S.cip("Nizak", S.PRIORITET_BOJA["low"])} '
            f'{S.cip("Srednji", S.PRIORITET_BOJA["medium"])} {S.cip("Visok", S.PRIORITET_BOJA["high"])} '
            f'{S.cip("Kritičan", S.PRIORITET_BOJA["critical"])}</span></div>'
        )
        st.markdown(
            "- **Vrsta zahteva**: npr. rezervni deo, potrošni materijal, usluga.\n"
            "- **Prioritet**: kod sistema A i C određuje ga pravilo firme, i uz rezultat piše koje.\n"
            "- **Služba**: kome zahtev ide (nabavka, magacin, održavanje, proizvodnja).\n"
            "- **Ljudska provera**: zahtev ide čoveku ako nedostaje podatak, ako artikal nije pronađen, "
            "ako se pravila sukobljavaju, ako je u tekstu naredba sistemu ili ako je skor ispod 0,70.\n"
            "- **Skor pouzdanosti**: od 0 do 1, pokazuje da li je obrada prošla bez problema. "
            "Ne meri tačnost; tačnost je izmerena u testiranju."
        )
    with desno, st.container(border=True, height="stretch"):
        st.markdown("#### :material/touch_app: Kako koristiti aplikaciju")
        st.markdown(
            "1. Otvorite karticu **Obrada zahteva**.\n"
            "2. Izaberite jedan od pripremljenih slučajeva ili upišite svoj tekst.\n"
            "3. Kliknite **Obradi**: sva tri sistema obrađuju isti zahtev.\n"
            "4. Uporedite odluke u tabeli poređenja i pročitajte objašnjenje ispod svakog sistema.\n"
            "5. Rezultati merenja su na kartici **Rezultati testiranja**."
        )
        st.caption(
            "Sistemi B i C pozivaju jezički model preko interneta, pa odgovor ne mora svaki put biti isti. "
            "Primer pokazuje kako sistem radi, a tačnost je izmerena na 240 zahteva."
        )
