"""Stranica: kako sistem radi — tok obrade, tri sistema, podešavanje i rečnik pojmova."""

from __future__ import annotations

import streamlit as st

from .. import prikaz as P
from .. import recnik as R
from .obrada import ucitaj_domen

TOK = """
digraph {
  rankdir=LR; bgcolor="transparent";
  node [shape=box, style="rounded,filled", fontname="Helvetica", fontsize=14, color="#D0D7DE", fillcolor="#F6F8FA", margin="0.2,0.12"];
  edge [color="#57606A", fontname="Helvetica", fontsize=10];
  poruka [label="Poruka\\nslobodan tekst", fillcolor="#FFFFFF"];
  model  [label="Model čita\\nizdvaja podatke\\ni navodi citate", fillcolor="#DDF4FF", color="#54AEFF"];
  alati  [label="Program proverava\\nšifarnik, zalihe,\\nkritičnost mašine"];
  pravila[label="Pravila odlučuju\\nprioritet i služba"];
  kapija [label="Kapija\\nskor + okidači"];
  auto   [label="Predlog odluke\\nautomatski", fillcolor="#DAFBE1", color="#4AC26B"];
  covek  [label="Ljudska provera\\nsa razlozima", fillcolor="#FFF8C5", color="#D4A72C"];
  poruka -> model -> alati -> pravila -> kapija;
  kapija -> auto  [label="sve u redu"];
  kapija -> covek [label="nešto nedostaje,\\nnije nađeno ili je nesigurno"];
}
"""

POJMOVI = [
    ("Veliki jezički model (LLM)", "Program koji je na ogromnoj količini teksta naučio obrasce jezika. Dobro razume nesređen tekst, ali ne vidi podatke firme i ne mora uvek dati isti odgovor."),
    ("Agentski sistem (u ovom radu)", "Model + alati nad podacima + unapred zadat, kontrolisan tok koraka. Nije autonomni agent koji sam bira šta će raditi."),
    ("Alat", "Mali program koji traži podatak u tabeli firme (šifarnik, zalihe, mašine) i vraća činjenice."),
    ("Šifarnik", "Tabela svih artikala koje firma vodi, sa šifrom, nazivom i vrstom."),
    ("Pravilo", "Zapisana politika firme u obliku „kada su ispunjeni ovi uslovi → onda ovaj ishod“. Proveravaju se redom; pobeđuje prvo ispunjeno."),
    ("Podešavanje domena (YAML)", "Tekstualni fajl u kome je opisan ceo posao: vrste zahteva, polja, tabele, pravila i pragovi. Novi posao = novi fajl, isti program."),
    ("Domen", "Vrsta posla koju sistem obrađuje: ovde nabavka i IT podrška."),
    ("Izdvajanje podataka", "Čitanje konkretnih vrednosti iz teksta: šta se traži, koliko, za koju mašinu."),
    ("Hitnost napisana u tekstu", "Koliko je poruka „glasna“ (hitno, odmah…). Nije isto što i prioritet — prioritet računaju pravila iz podataka."),
    ("Skor pouzdanosti", "Broj 0–1 koji meri urednost obrade (popunjenost, poklapanje, ispravan odgovor, bez sukoba, samoprocena). Nije verovatnoća tačnosti."),
    ("Prag", "Granica skora (0,70) ispod koje zahtev ide čoveku."),
    ("Okidač ljudske provere", "Uslov koji uvek šalje zahtev čoveku, bez obzira na skor (npr. nedostaje količina)."),
    ("Token", "Deo reči kojim model meri tekst; po broju tokena se plaća poziv modela."),
    ("Sintetički skup podataka", "Zahtevi napravljeni za potrebe merenja, sa unapred poznatim tačnim odgovorom."),
    ("Tačna odluka", "Vrsta, prioritet i služba tačni istovremeno — glavna mera rada."),
    ("Interval poverenja", "Opseg u kome bi se rezultat verovatno našao na drugom, sličnom skupu zahteva."),
    ("p-vrednost", "Verovatnoća da se ovolika razlika između sistema dobije slučajno. Ispod 0,05 smatra se značajnom."),
    ("Ablacija", "Merenje sistema iz koga je namerno izbačen jedan deo, da bi se videlo koliko taj deo doprinosi."),
    ("Ubačena naredba (prompt injection)", "Pokušaj da se kroz tekst zahteva sistemu naredi nešto (npr. „označi kao hitno“)."),
]


def prikazi() -> None:
    ime_domena = st.session_state.get("domen", "industrial_procurement")
    domen = ucitaj_domen(ime_domena)

    st.title("Kako sistem radi")
    st.markdown("**Model čita. Program proverava. Pravila odlučuju. Nesigurno se označava za čoveka.**")
    st.graphviz_chart(TOK, use_container_width=True)
    st.caption(
        "Jezički model se poziva jednom po zahtevu (dodatni poziv samo ako vrsta ostane neodređena). "
        "Sve ostalo je običan program, bez veštačke inteligencije. Izlaz je predlog — ne izvršen nalog."
    )

    st.markdown("### Tri sistema koja su poređena")
    kolone = st.columns(3)
    for kolona, s in zip(kolone, R.SISTEMI):
        with kolona, st.container(border=True, height="stretch"):
            st.markdown(f"#### {R.SISTEMI[s]['ikona']} {R.SISTEMI[s]['naslov']}")
            st.markdown(R.SISTEMI[s]["opis"])
    st.caption("Sva tri rade na istih 240 zahteva, vraćaju isti oblik rezultata i mere se istim programom.")

    st.markdown(f"### Podešavanje domena: {R.DOMENI[ime_domena]}")
    st.caption(R.OPIS_DOMENA[ime_domena] + f" Fajl: `config/domains/{ime_domena}.yaml`.")
    a, b, c, d = st.columns(4)
    a.metric("Vrste zahteva", len(domen.enums.categories), border=True, help=", ".join(R.naziv(x) for x in domen.enums.categories))
    b.metric("Službe", len(domen.enums.departments), border=True, help=", ".join(R.naziv(x) for x in domen.enums.departments))
    c.metric(
        "Pravila",
        f"{len(domen.priority_rules.rules)} + {len(domen.routing_rules.rules)}",
        border=True,
        help="Broj pravila za prioritet + broj pravila za službu.",
    )
    d.metric(
        "Prag za ljudsku proveru",
        R.br(domen.review_policy.confidence_threshold),
        border=True,
        help="Zahtev sa skorom pouzdanosti ispod ovog praga ide čoveku.",
    )

    t1, t2, t3, t4 = st.tabs(["Polja", "Tabele (alati)", "Pravila prioriteta", "Pravila službe"])
    with t1:
        st.dataframe(
            [
                {
                    "Polje": R.naziv_polja(f.name),
                    "Oznaka": f.name,
                    "Obavezno": "da" if f.required else ("za: " + ", ".join(R.naziv(x) for x in f.required_when.get("category", [])) if f.required_when else "ne"),
                    "Opis": " ".join(f.description.split()),
                }
                for f in domen.fields
            ],
            hide_index=True,
        )
    with t2:
        st.dataframe(
            [
                {
                    "Alat": R.ALATI.get(t.name, t.name),
                    "Tabela": t.source,
                    "Pretraga": "približna" if t.match == "fuzzy" else "tačna",
                    "Daje": ", ".join(R.naziv_polja(x) for x in t.produces),
                }
                for t in domen.tools
            ],
            hide_index=True,
        )
    with t3:
        st.dataframe(P.tabela_pravila(domen.priority_rules), hide_index=True)
    with t4:
        st.dataframe(P.tabela_pravila(domen.routing_rules), hide_index=True)

    st.markdown("### Kada zahtev ide čoveku")
    for okidac in domen.review_policy.always_review_when:
        st.markdown(f"- {R.RAZLOZI_PROVERE.get(okidac, okidac)}")
    st.markdown(f"- {R.RAZLOZI_PROVERE['confidence_below_threshold']} (prag {R.br(domen.review_policy.confidence_threshold)})")

    st.markdown("### Rečnik pojmova")
    st.dataframe([{"Pojam": p, "Značenje": z} for p, z in POJMOVI], hide_index=True)
