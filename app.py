"""Streamlit prikaz sistema — za demonstraciju na odbrani.

Nije deo eksperimenta i ne učestvuje ni u jednom merenju. Postoji zato što se
odluka sistema mnogo lakše razume kada se vidi **zašto** je doneta nego iz
tabele brojeva: koje je pravilo pobedilo, šta su alati vratili, od čega je
sastavljen skor pouzdanosti i zbog čega zahtev ide čoveku.

Tri kartice:

* **Kako rade sistemi** — kratko uputstvo šta rade sistemi A, B i C;
* **Obrada zahteva** — pripremljeni primeri za tipične slučajeve (ili svoj tekst),
  sva tri sistema jedan pored drugog i objašnjenje rezultata za svaki;
* **Rezultati testiranja** — brojevi iz rada, čitani iz `results/`.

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

from aplikacija import stil  # noqa: E402
from aplikacija.stranice import obrada, rezultati, uvod  # noqa: E402

st.set_page_config(
    page_title="Obrada tekstualnih zahteva",
    page_icon=":material/rule_settings:",
    layout="wide",
)
stil.primeni()

stranica = st.navigation(
    [
        st.Page(uvod.prikazi, title="Kako rade sistemi", icon=":material/school:", default=True, url_path="uvod"),
        st.Page(obrada.prikazi, title="Obrada zahteva", icon=":material/play_circle:", url_path="obrada"),
        st.Page(rezultati.prikazi, title="Rezultati testiranja", icon=":material/bar_chart:", url_path="rezultati"),
    ],
    position="top",
)
stranica.run()
