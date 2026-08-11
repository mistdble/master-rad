"""Zajednička podešavanja i pomoćni objekti za testove."""

from __future__ import annotations

from pathlib import Path

import pytest

from reqproc.config import DomainConfig, load_domain_config

PROJEKAT = Path(__file__).resolve().parents[1]
KONFIGURACIJE = PROJEKAT / "config" / "domains"


@pytest.fixture(scope="session")
def putanja_projekta() -> Path:
    return PROJEKAT


@pytest.fixture(scope="session")
def domen() -> DomainConfig:
    """Stvarna konfiguracija primarnog domena.

    Testovi je koriste namerno umesto izmišljene: time se pri svakoj promeni
    konfiguracije proverava i da je ona i dalje konzistentna.
    """
    return load_domain_config(KONFIGURACIJE / "industrial_procurement.yaml")


@pytest.fixture
def minimalna_konfiguracija() -> dict:
    """Najmanja validna konfiguracija — osnova za testove neispravnih varijanti."""
    return {
        "domain": "test_domain",
        "version": "0.0.1",
        "enums": {
            "categories": ["alpha", "beta"],
            "priorities": ["low", "high"],
            "departments": ["one", "two"],
        },
        "fields": [
            {"name": "subject", "type": "string", "required": True},
            {"name": "amount", "type": "number", "required": False, "min": 1},
        ],
        "priority_rules": {"default": "low", "rules": []},
        "routing_rules": {"default": "one", "rules": []},
        "review_policy": {"confidence_threshold": 0.5, "always_review_when": []},
        "confidence_weights": {"required_fields_present": 1.0},
        "next_action_templates": {"default": "Proslediti {department}."},
    }
