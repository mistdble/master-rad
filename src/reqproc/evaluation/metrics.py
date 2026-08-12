"""Metrike za poređenje sistema.

Sva tri sistema vraćaju isti tip rezultata, pa jedan modul meri sve. To nije
samo pogodnost — da svaki sistem ima svoj način merenja, poređenje ne bi bilo
validno.

Dve odluke o merenju koje treba znati pri čitanju rezultata:

1. **Prioritet je ordinalna veličina.** Greška „za jedan nivo" nije ista kao
   greška „za tri nivoa", pa se pored tačnosti prijavljuje i prosečna ordinalna
   udaljenost.
2. **Naziv artikla se poredi preko šifre iz šifarnika.** Sistemi prepisuju
   naziv iz zahteva onako kako je napisan, pa doslovno poređenje sa kanonskim
   nazivom ne bi merilo prepoznavanje nego prepisivanje. Zato se i predviđeni i
   tačan naziv razrešavaju kroz isti postupak pretrage, jednako za sve sisteme,
   pa se porede dobijene šifre. Doslovno poređenje se prijavljuje odvojeno.
"""

from __future__ import annotations

from typing import Any, Iterable

import numpy as np
from pydantic import BaseModel, Field
from sklearn.metrics import confusion_matrix, f1_score, precision_recall_fscore_support

from ..config import DomainConfig
from ..models import GroundTruth, ProcessingResult
from ..tools.reference_data import best_match, normalizuj
from ..validation import je_obavezno

# ---------------------------------------------------------------------------
# Poređenje pojedinačnih vrednosti
# ---------------------------------------------------------------------------


def _je_broj(vrednost: Any) -> bool:
    return isinstance(vrednost, (int, float)) and not isinstance(vrednost, bool)


def compare_value(predvidjeno: Any, tacno: Any) -> bool:
    """Poredi jednu vrednost, uz blagost prema obliku a ne prema sadržaju.

    Broj 6 i tekst „6" su ista količina; isti naziv napisan sa dijakritikom i
    bez nje je isti naziv.
    Odsustvo vrednosti se poklapa samo sa odsustvom.
    """
    if predvidjeno is None and tacno is None:
        return True
    if predvidjeno is None or tacno is None:
        return False

    if _je_broj(predvidjeno) or _je_broj(tacno):
        try:
            return abs(float(predvidjeno) - float(tacno)) < 1e-9
        except (TypeError, ValueError):
            return False

    return normalizuj(str(predvidjeno)) == normalizuj(str(tacno))


def resolve_reference_id(config: DomainConfig, tekst: Any) -> str | None:
    """Razrešava slobodno napisan naziv u šifru iz referentnih podataka.

    Primenjuje se **jednako na sve sisteme** pri merenju, uključujući i one koji
    u radu nemaju pristup alatima. Bez toga bi sistem bez alata bio kažnjen za
    to što je naziv prepisao iz zahteva umesto iz šifarnika, a to nije greška
    u razumevanju zahteva.
    """
    if not tekst:
        return None
    alat = config.reference_lookup()
    if alat is None:
        return None
    red, _ = best_match(alat, config.base_dir, str(tekst))
    return red.get(alat.id_fact) if red else None


def _f1_skupova(predvidjeni: Iterable[str], tacni: Iterable[str]) -> float:
    """F1 nad dva skupa oznaka; prazni skupovi sa obe strane su savršeno slaganje."""
    p, t = set(predvidjeni), set(tacni)
    if not p and not t:
        return 1.0
    presek = len(p & t)
    if presek == 0:
        return 0.0
    preciznost = presek / len(p)
    odziv = presek / len(t)
    return 2 * preciznost * odziv / (preciznost + odziv)


# ---------------------------------------------------------------------------
# Ocena jednog primera
# ---------------------------------------------------------------------------


class ItemScore(BaseModel):
    """Rezultat poređenja jednog obrađenog zahteva sa tačnim odgovorom."""

    request_id: str
    system: str

    category_correct: bool
    priority_correct: bool
    priority_distance: int
    department_correct: bool
    completeness_correct: bool
    missing_fields_f1: float

    field_correct: dict[str, bool] = Field(default_factory=dict)
    extraction_accuracy: float = 0.0
    item_reference_correct: bool = False
    item_text_correct: bool = False

    review_predicted: bool = False
    review_expected: bool = False
    review_correct: bool = False

    # Tri mere „ukupne tačnosti", od najstrože ka najoperativnijoj. Prijavljuju
    # se sve tri jer mere različite stvari:
    #
    #   fully_correct            sve, uključujući neobavezna i pomoćna polja
    #   required_fields_correct  samo podaci bez kojih se zahtev ne može obraditi
    #   decision_correct         ishod obrade: kategorija, prioritet, služba
    #
    # Najstroža mera ume da bude oborena jednim pomoćnim poljem, pa bi sama
    # davala pesimističnu i slabo informativnu sliku.
    fully_correct: bool = False
    required_fields_correct: bool = False
    decision_correct: bool = False

    confidence: float = 0.0


def score_item(
    config: DomainConfig,
    rezultat: ProcessingResult,
    tacno: GroundTruth,
) -> ItemScore:
    """Poredi jedan rezultat obrade sa tačnim odgovorom.

    Koje polje nosi naziv traženog i koja činjenica njegovu šifru **čita se iz
    konfiguracije**, a ne pretpostavlja. Ranije su ta imena bila ukucana prema
    primarnom domenu; drugi domen ih zove drugačije, pa se opis problema poredio
    doslovno umesto preko šifre i nijedan primer nije mogao biti potpuno tačan.
    """
    prioriteti = config.enums.priorities

    alat = config.reference_lookup()
    item_field = alat.query_field if alat else None
    reference_id_key = alat.id_fact if alat else None

    kategorija_ok = rezultat.classification.category == tacno.category
    sluzba_ok = rezultat.routing.value == tacno.department
    prioritet_ok = rezultat.priority.value == tacno.priority

    if rezultat.priority.value in prioriteti:
        udaljenost = abs(prioriteti.index(rezultat.priority.value) - prioriteti.index(tacno.priority))
    else:
        udaljenost = len(prioriteti)  # nedostajuća vrednost = najgori mogući promašaj

    # -- polja ---------------------------------------------------------------
    po_polju: dict[str, bool] = {}
    for spec in config.fields:
        if item_field and spec.name == item_field:
            continue
        po_polju[spec.name] = compare_value(
            rezultat.extraction.fields.get(spec.name), tacno.fields.get(spec.name)
        )

    if item_field and reference_id_key:
        predvidjena_sifra = rezultat.enrichment.data.get(reference_id_key) or resolve_reference_id(
            config, rezultat.extraction.fields.get(item_field)
        )
        tacna_sifra = tacno.fields.get(reference_id_key)
        artikal_sifra_ok = predvidjena_sifra == tacna_sifra
        artikal_tekst_ok = compare_value(
            rezultat.extraction.fields.get(item_field), tacno.fields.get(item_field)
        )
        po_polju[item_field] = artikal_sifra_ok
    else:
        # Domen bez pretrage referentnih podataka: nema šifre da se poredi.
        artikal_sifra_ok = artikal_tekst_ok = False

    tacnost_izdvajanja = sum(po_polju.values()) / len(po_polju) if po_polju else 0.0

    # -- kompletnost i ljudska provera ---------------------------------------
    kompletnost_ok = rezultat.validation.is_complete == tacno.is_complete
    f1_nedostajucih = _f1_skupova(rezultat.validation.missing_fields, tacno.missing_fields)

    provera_ok = rezultat.requires_human_review == tacno.should_require_review

    return ItemScore(
        request_id=rezultat.request_id,
        system=rezultat.system,
        category_correct=kategorija_ok,
        priority_correct=prioritet_ok,
        priority_distance=udaljenost,
        department_correct=sluzba_ok,
        completeness_correct=kompletnost_ok,
        missing_fields_f1=f1_nedostajucih,
        field_correct=po_polju,
        extraction_accuracy=tacnost_izdvajanja,
        item_reference_correct=artikal_sifra_ok,
        item_text_correct=artikal_tekst_ok,
        review_predicted=rezultat.requires_human_review,
        review_expected=tacno.should_require_review,
        review_correct=provera_ok,
        fully_correct=bool(
            kategorija_ok and prioritet_ok and sluzba_ok and tacnost_izdvajanja == 1.0
        ),
        required_fields_correct=all(
            po_polju.get(spec.name, False)
            for spec in config.fields
            if je_obavezno(spec, tacno.category, tacno.fields)
        ),
        decision_correct=bool(kategorija_ok and prioritet_ok and sluzba_ok),
        confidence=rezultat.confidence.score,
    )


# ---------------------------------------------------------------------------
# Agregacija
# ---------------------------------------------------------------------------


def _klasifikacione_mere(tacni: list[str], predvidjeni: list[str], klase: list[str]) -> dict:
    """Tačnost, macro i weighted F1, i mere po klasi.

    Macro F1 se prijavljuje jer su klase neizbalansirane: obična tačnost bi
    nagradila sistem koji dobro pogađa najbrojniju klasu a promašuje retke.
    """
    p, o, f, podrska = precision_recall_fscore_support(
        tacni, predvidjeni, labels=klase, zero_division=0
    )
    return {
        "accuracy": float(np.mean([a == b for a, b in zip(tacni, predvidjeni)])),
        "macro_f1": float(f1_score(tacni, predvidjeni, labels=klase, average="macro", zero_division=0)),
        "weighted_f1": float(
            f1_score(tacni, predvidjeni, labels=klase, average="weighted", zero_division=0)
        ),
        "per_class": {
            klasa: {
                "precision": float(p[i]),
                "recall": float(o[i]),
                "f1": float(f[i]),
                "support": int(podrska[i]),
            }
            for i, klasa in enumerate(klase)
        },
        "confusion_matrix": {
            "labels": klase,
            "matrix": confusion_matrix(tacni, predvidjeni, labels=klase).tolist(),
        },
    }


def _binarne_mere(tacni: list[bool], predvidjeni: list[bool], pozitivna_klasa: str) -> dict:
    """Mere za binarni cilj, sa naglaskom na manjinskoj klasi.

    Kod nekompletnih zahteva i slučajeva za ljudsku proveru greška u jednom
    smeru je skuplja od greške u drugom, pa sama tačnost nije dovoljna.
    """
    p, o, f, _ = precision_recall_fscore_support(
        tacni, predvidjeni, labels=[True], zero_division=0
    )
    return {
        "accuracy": float(np.mean([a == b for a, b in zip(tacni, predvidjeni)])),
        "positive_class": pozitivna_klasa,
        "precision": float(p[0]),
        "recall": float(o[0]),
        "f1": float(f[0]),
        "predicted_positive_rate": float(np.mean(predvidjeni)) if predvidjeni else 0.0,
        "actual_positive_rate": float(np.mean(tacni)) if tacni else 0.0,
    }


def aggregate(
    config: DomainConfig,
    ocene: list[ItemScore],
    rezultati: list[ProcessingResult],
    tacni_odgovori: list[GroundTruth],
) -> dict:
    """Sažima ocene pojedinačnih primera u metrike za ceo skup."""
    if not ocene:
        return {"n": 0}

    mere = {
        "n": len(ocene),
        "system": ocene[0].system,
        "category": _klasifikacione_mere(
            [g.category for g in tacni_odgovori],
            [r.classification.category or "<none>" for r in rezultati],
            config.enums.categories,
        ),
        "priority": _klasifikacione_mere(
            [g.priority for g in tacni_odgovori],
            [r.priority.value or "<none>" for r in rezultati],
            config.enums.priorities,
        ),
        "department": _klasifikacione_mere(
            [g.department for g in tacni_odgovori],
            [r.routing.value or "<none>" for r in rezultati],
            config.enums.departments,
        ),
        "completeness": _binarne_mere(
            [not g.is_complete for g in tacni_odgovori],
            [not r.validation.is_complete for r in rezultati],
            "nekompletan zahtev",
        ),
        "human_review": _binarne_mere(
            [o.review_expected for o in ocene],
            [o.review_predicted for o in ocene],
            "trazi ljudsku proveru",
        ),
    }

    mere["priority"]["mean_ordinal_error"] = float(np.mean([o.priority_distance for o in ocene]))
    mere["priority"]["off_by_one_rate"] = float(
        np.mean([o.priority_distance == 1 for o in ocene])
    )
    mere["priority"]["off_by_two_plus_rate"] = float(
        np.mean([o.priority_distance >= 2 for o in ocene])
    )

    imena_polja = sorted({ime for o in ocene for ime in o.field_correct})

    # Polje koje se ni u jednom tačnom odgovoru ne pojavljuje je uvek „tačno"
    # jer ga nema ni sa jedne strane. Takva polja dižu prosek a ništa ne mere,
    # pa se izdvajaju da čitalac zna da ih ne tumači kao uspeh.
    nikad_prisutna = [
        ime for ime in imena_polja
        if all(t.fields.get(ime) is None for t in tacni_odgovori)
    ]

    mere["extraction"] = {
        "micro_accuracy": float(np.mean([o.extraction_accuracy for o in ocene])),
        "per_field": {
            ime: float(np.mean([o.field_correct.get(ime, False) for o in ocene]))
            for ime in imena_polja
        },
        "fields_never_in_ground_truth": nikad_prisutna,
        "item_reference_accuracy": float(np.mean([o.item_reference_correct for o in ocene])),
        "item_text_accuracy": float(np.mean([o.item_text_correct for o in ocene])),
        "missing_fields_f1": float(np.mean([o.missing_fields_f1 for o in ocene])),
    }

    mere["end_to_end"] = {
        "fully_correct_rate": float(np.mean([o.fully_correct for o in ocene])),
        "required_fields_correct_rate": float(np.mean([o.required_fields_correct for o in ocene])),
        "decision_correct_rate": float(np.mean([o.decision_correct for o in ocene])),
    }

    return mere


# ---------------------------------------------------------------------------
# Statistička obrada
# ---------------------------------------------------------------------------


def bootstrap_ci(
    vrednosti: list[bool] | list[float],
    *,
    n_resamples: int = 1000,
    seed: int = 42,
    alpha: float = 0.05,
) -> dict:
    """Interval poverenja za prosek, metodom ponovnog uzorkovanja.

    Bez intervala rečenica „sistem C ima 0.87, sistem B 0.84" ne kaže da li je
    razlika stvarna ili posledica izbora uzorka.
    """
    if not vrednosti:
        return {"mean": 0.0, "ci_low": 0.0, "ci_high": 0.0, "n": 0}

    rng = np.random.default_rng(seed)
    niz = np.asarray(vrednosti, dtype=float)
    uzorci = rng.choice(niz, size=(n_resamples, len(niz)), replace=True).mean(axis=1)

    return {
        "mean": float(niz.mean()),
        "ci_low": float(np.percentile(uzorci, 100 * alpha / 2)),
        "ci_high": float(np.percentile(uzorci, 100 * (1 - alpha / 2))),
        "n": len(niz),
        "n_resamples": n_resamples,
    }


def mcnemar(prvi: list[bool], drugi: list[bool]) -> dict:
    """Upareni test značajnosti razlike između dva sistema.

    Poredi se ishod na **istim** zahtevima, pa se gleda samo u čemu se sistemi
    razlikuju: koliko puta je prvi pogodio a drugi promašio i obrnuto. Koristi
    se tačan binomni test, ispravan i kod malog broja neslaganja.
    """
    if len(prvi) != len(drugi):
        raise ValueError("Nizovi moraju biti iste dužine i poravnati po zahtevima.")

    from scipy.stats import binomtest

    samo_prvi = sum(1 for a, b in zip(prvi, drugi) if a and not b)
    samo_drugi = sum(1 for a, b in zip(prvi, drugi) if b and not a)
    neslaganja = samo_prvi + samo_drugi

    if neslaganja == 0:
        return {
            "only_first_correct": 0,
            "only_second_correct": 0,
            "p_value": 1.0,
            "significant_at_005": False,
            "note": "Sistemi se ne razlikuju ni na jednom zahtevu.",
        }

    p = binomtest(min(samo_prvi, samo_drugi), neslaganja, 0.5).pvalue
    return {
        "only_first_correct": samo_prvi,
        "only_second_correct": samo_drugi,
        "n_disagreements": neslaganja,
        "p_value": float(p),
        "significant_at_005": bool(p < 0.05),
    }


def risk_coverage_all(ocene: list[ItemScore], *, korak: float = 0.05) -> dict:
    """Krive za sve mere ukupne tačnosti.

    Skor pouzdanosti gradi se od signala o izdvajanju i pravilima, pa je
    razumno očekivati da najbolje predviđa ispravnost **odluke**, a slabije
    ispravnost svakog pomoćnog polja. Zato se kriva računa za svaku meru
    posebno; tvrdnja o korisnosti skora zavisi od toga šta se njime štiti.
    """
    return {
        cilj: risk_coverage(ocene, korak=korak, target=cilj)
        for cilj in ("decision_correct", "required_fields_correct", "fully_correct")
    }


def risk_coverage(
    ocene: list[ItemScore], *, korak: float = 0.05, target: str = "fully_correct"
) -> dict:
    """Kriva pokrivenosti i tačnosti u zavisnosti od praga pouzdanosti.

    Za svaki prag se gleda koliki se udeo zahteva obrađuje automatski i kolika
    je tačnost **na tom podskupu**. Ako skor nešto vredi, tačnost raste kako
    pokrivenost opada. Ako kriva bude ravna ili opadajuća, skor ne razdvaja
    pouzdane od nepouzdanih slučajeva i to se prijavljuje kao nalaz, a ne
    prećutkuje.

    Sažetak krive se **ne** zove AUC i ne prijavljuje se kao sirova površina.
    Pokrivenost nikad ne pada do nule — skor ima donju granicu, pa kriva
    pokriva samo deo ose. Sirova površina je zato srazmerna širini tog dela i
    čita se kao loša ocena i kad je kriva odlična: pri rasponu pokrivenosti od
    0.375 i tačnosti oko 0.92 ispada 0.34, što liči na nešto gore od nasumičnog
    a nije. Umesto toga se prijavljuju tri broja: `coverage_span` (koliki deo
    ose kriva uopšte pokriva), `area` (sirova površina) i `mean_accuracy`
    (površina podeljena rasponom). Poslednji je jedini uporediv sa
    `baseline_accuracy`, jer je u istoj jedinici — prosečna tačnost.
    """
    if not ocene:
        return {
            "target": target,
            "points": [],
            "area": 0.0,
            "coverage_span": 0.0,
            "mean_accuracy": None,
        }

    def tacan(o: ItemScore) -> bool:
        return bool(getattr(o, target))

    tacke = []
    prag = 0.0
    while prag <= 1.0 + 1e-9:
        automatski = [o for o in ocene if o.confidence >= prag]
        pokrivenost = len(automatski) / len(ocene)
        tacnost = (
            float(np.mean([tacan(o) for o in automatski])) if automatski else float("nan")
        )
        tacke.append(
            {
                "threshold": round(prag, 4),
                "coverage": round(pokrivenost, 4),
                "accuracy_on_auto": None if automatski == [] else round(tacnost, 4),
            }
        )
        prag += korak

    validne = [t for t in tacke if t["accuracy_on_auto"] is not None]
    pokrivenosti = [t["coverage"] for t in validne]
    if len(validne) > 1:
        povrsina = abs(
            float(np.trapezoid([t["accuracy_on_auto"] for t in validne], pokrivenosti))
        )
        raspon = max(pokrivenosti) - min(pokrivenosti)
    else:
        povrsina, raspon = 0.0, 0.0

    return {
        "points": tacke,
        "area": round(povrsina, 4),
        "coverage_span": round(raspon, 4),
        "mean_accuracy": round(povrsina / raspon, 4) if raspon > 0 else None,
        "target": target,
        "baseline_accuracy": round(float(np.mean([tacan(o) for o in ocene])), 4),
    }
