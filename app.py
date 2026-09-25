"""Streamlit prikaz sistema — za demonstraciju na odbrani.

Nije deo eksperimenta i ne učestvuje ni u jednom merenju. Postoji zato što se
odluka sistema mnogo lakše razume kada se vidi **zašto** je doneta nego iz
tabele brojeva: koje je pravilo pobedilo, šta su alati vratili, od čega je
sastavljen skor pouzdanosti i zbog čega zahtev ide čoveku.

Četiri stranice:

* **Obrada zahteva** — obrada uživo, jednim ili sa sva tri sistema;
* **Primeri iz test skupa** — sačuvani rezultati eksperimenta za bilo koji od
  240 zahteva, uz unapred poznat tačan odgovor (radi i bez mreže);
* **Rezultati eksperimenta** — brojevi iz rada, čitani iz `results/`, uz
  objašnjenje šta koji meri i kako je izračunat;
* **Kako sistem radi** — tok obrade, tri sistema i rečnik pojmova.

Pokretanje:
    streamlit run app.py
"""

from __future__ import annotations

import os
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

PROJEKAT = Path(__file__).resolve().parent
load_dotenv(PROJEKAT / ".env")

# Na Streamlit Community Cloud API kljuc dolazi kroz Secrets, ne kroz .env.
# Ako je zadat, prepisuje se u os.environ da ga OpenAIProvider nadje na isti
# nacin kao lokalno (os.getenv). Lokalno st.secrets ne postoji pa ovo ne radi
# nista.
try:
    for _kljuc, _vrednost in st.secrets.items():
        os.environ.setdefault(_kljuc, str(_vrednost))
except Exception:
    pass

from aplikacija import recnik as R  # noqa: E402
from aplikacija.stranice import o_sistemu, obrada, rezultati, test_skup  # noqa: E402

st.set_page_config(
    page_title="Obrada tekstualnih zahteva",
    page_icon=":material/rule_settings:",
    layout="wide",
)

with st.sidebar:
    st.selectbox(
        "Domen",
        list(R.DOMENI),
        format_func=lambda x: R.DOMENI[x],
        key="domen",
        help=(
            "Vrsta posla koju sistem obrađuje. Oba domena obrađuje isti programski kod; "
            "razlikuje se samo podešavanje (YAML fajl u config/domains/)."
        ),
    )

stranica = st.navigation(
    [
        st.Page(obrada.prikazi, title="Obrada zahteva", icon=":material/play_circle:", default=True, url_path="obrada"),
        st.Page(test_skup.prikazi, title="Primeri iz test skupa", icon=":material/dataset:", url_path="test-skup"),
        st.Page(rezultati.prikazi, title="Rezultati eksperimenta", icon=":material/bar_chart:", url_path="rezultati"),
        st.Page(o_sistemu.prikazi, title="Kako sistem radi", icon=":material/schema:", url_path="kako-radi"),
    ]
)
stranica.run()

with st.sidebar:
    st.caption("Praktični deo master rada · v1.9.4")
