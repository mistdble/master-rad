"""Provera da je okruzenje ispravno podeseno (Faza 0).

Ovaj test ne proverava nikakvu poslovnu logiku - samo da se paket uvozi
i da su sve kljucne zavisnosti dostupne u aktivnom okruzenju.
"""

import importlib

import reqproc


def test_paket_se_uvozi():
    assert reqproc.__version__ == "0.1.0"


def test_kljucne_zavisnosti_dostupne():
    for ime in [
        "pydantic",
        "yaml",
        "dotenv",
        "openai",
        "langgraph",
        "rapidfuzz",
        "pandas",
        "sklearn",
        "scipy",
        "matplotlib",
    ]:
        importlib.import_module(ime)
