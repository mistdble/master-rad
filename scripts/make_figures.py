"""Generisanje figura za master rad iz izvršenih eksperimenata.

Svaka figura se pravi isključivo iz zapisanih rezultata — nijedan broj se ne
unosi ručno. Time je zagarantovano da ono što stoji u radu odgovara onome što
je izmereno.

Boje: prva tri slota referentne palete (plava, narandžasta, akva), koja su
proverena na razdvojivost i pri poremećajima vida u boji. Redosled je fiksan po
sistemu — sistem uvek ima istu boju, u svakoj figuri.

Figure se prave za štampu: svetla podloga, tanki tragovi, povučena mreža,
vrednosti ispisane uz stubiće (bez oslanjanja samo na boju).

Pokretanje:
    python scripts/make_figures.py
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LinearSegmentedColormap

PROJEKAT = Path(__file__).resolve().parents[1]

# --- paleta -----------------------------------------------------------------
BOJA = {"rule_based": "#2a78d6", "direct_llm": "#eb6834", "agentic": "#1baf7a"}
NAZIV = {"rule_based": "A — rule-based", "direct_llm": "B — direktan LLM", "agentic": "C — agentski"}
REDOSLED = ("rule_based", "direct_llm", "agentic")

PODLOGA = "#fcfcfb"
MASTILO = "#0b0b0b"
SEKUNDARNO = "#52514e"
PRIGUSENO = "#898781"
MREZA = "#e1e0d9"
OSA = "#c3c2b7"

# Sekvencijalna rampa za matricu konfuzije: jedna boja, svetlo -> tamno.
RAMPA = LinearSegmentedColormap.from_list(
    "plava", ["#fcfcfb", "#cde2fb", "#86b6ef", "#3987e5", "#1c5cab", "#0d366b"]
)

plt.rcParams.update({
    "figure.facecolor": PODLOGA,
    "axes.facecolor": PODLOGA,
    "savefig.facecolor": PODLOGA,
    "font.family": "sans-serif",
    "font.size": 9,
    "axes.labelcolor": SEKUNDARNO,
    "axes.edgecolor": OSA,
    "xtick.color": PRIGUSENO,
    "ytick.color": PRIGUSENO,
    "axes.titlecolor": MASTILO,
    "axes.grid": True,
    "grid.color": MREZA,
    "grid.linewidth": 0.6,
    "axes.axisbelow": True,
    "figure.dpi": 150,
})


def _bez_okvira(ax, ostavi=("left", "bottom")) -> None:
    for strana, osa in ax.spines.items():
        osa.set_visible(strana in ostavi)


# --- učitavanje --------------------------------------------------------------


def ucitaj(koren: Path) -> tuple[dict, dict]:
    """Vraća (metrike po sistemu, ocene po zahtevu po sistemu) za poslednji prolaz."""
    mere, ocene = {}, {}
    for sistem in REDOSLED:
        kandidati = sorted(koren.glob(f"*-{sistem}"))
        if not kandidati:
            continue
        d = kandidati[-1]
        mere[sistem] = json.loads((d / "metrics.json").read_text(encoding="utf-8"))
        ocene[sistem] = [
            json.loads(r)
            for r in (d / "predictions.jsonl").read_text(encoding="utf-8").splitlines()
            if r.strip()
        ]
    if not mere:
        raise SystemExit("Nema izvrsenih eksperimenata u results/runs.")
    return mere, ocene


def sacuvaj(fig, izlaz: Path, ime: str) -> None:
    putanja = izlaz / ime
    fig.savefig(putanja, bbox_inches="tight")
    plt.close(fig)
    print(f"  {ime}")


# --- figure ------------------------------------------------------------------


def f1_matrica_konfuzije(mere: dict, izlaz: Path, cilj: str = "priority") -> None:
    """Gde tačno svaki sistem greši. Sekvencijalna rampa: magnituda, jedna boja."""
    sistemi = [s for s in REDOSLED if s in mere]
    fig, axes = plt.subplots(1, len(sistemi), figsize=(3.1 * len(sistemi), 3.3))
    if len(sistemi) == 1:
        axes = [axes]
    fig.subplots_adjust(wspace=0.12)

    najveci = max(
        max(max(r) for r in mere[s]["metrics"][cilj]["confusion_matrix"]["matrix"]) for s in sistemi
    )

    for ax, sistem in zip(axes, sistemi):
        cm = mere[sistem]["metrics"][cilj]["confusion_matrix"]
        m = np.array(cm["matrix"])
        oznake = cm["labels"]

        ax.imshow(m, cmap=RAMPA, vmin=0, vmax=najveci)
        ax.set_xticks(range(len(oznake)), oznake, rotation=45, ha="right")
        # Oznake redova samo na prvom panelu — na ostalima naležu na susedni
        # panel, a skala je ionako zajednička.
        if ax is axes[0]:
            ax.set_yticks(range(len(oznake)), oznake)
        else:
            ax.set_yticks([])
        ax.set_title(NAZIV[sistem], fontsize=9, pad=8)
        ax.grid(False)
        _bez_okvira(ax, ())

        for i in range(len(oznake)):
            for j in range(len(oznake)):
                if m[i, j]:
                    ax.text(
                        j, i, str(m[i, j]), ha="center", va="center", fontsize=8,
                        color="#ffffff" if m[i, j] > najveci * 0.55 else MASTILO,
                    )

    axes[0].set_ylabel("tačno", color=SEKUNDARNO)
    for ax in axes:
        ax.set_xlabel("predviđeno", color=SEKUNDARNO)
    fig.suptitle("Matrica konfuzije — prioritet", fontsize=11, color=MASTILO, y=1.02)
    sacuvaj(fig, izlaz, f"f1-konfuzija-{cilj}.png")


def f2_tacnost_sa_intervalima(mere: dict, izlaz: Path) -> None:
    """Glavni rezultat: tačnost po ciljevima, sa intervalima poverenja."""
    ciljevi = [
        ("category_accuracy", "Kategorija"),
        ("priority_accuracy", "Prioritet"),
        ("department_accuracy", "Služba"),
        ("decision_correct_rate", "Tačna odluka"),
    ]
    sistemi = [s for s in REDOSLED if s in mere]
    x = np.arange(len(ciljevi))
    sirina = 0.26

    fig, ax = plt.subplots(figsize=(8.2, 4.0))
    for k, sistem in enumerate(sistemi):
        ci = mere[sistem]["metrics"]["confidence_intervals"]
        sredine = [ci[c]["mean"] for c, _ in ciljevi]
        donje = [ci[c]["mean"] - ci[c]["ci_low"] for c, _ in ciljevi]
        gornje = [ci[c]["ci_high"] - ci[c]["mean"] for c, _ in ciljevi]
        pomeraj = (k - (len(sistemi) - 1) / 2) * sirina

        ax.bar(x + pomeraj, sredine, sirina * 0.92, label=NAZIV[sistem],
               color=BOJA[sistem], edgecolor=PODLOGA, linewidth=1.4)
        ax.errorbar(x + pomeraj, sredine, yerr=[donje, gornje], fmt="none",
                    ecolor=SEKUNDARNO, elinewidth=1.1, capsize=3)
        # Oznaka ide iznad GORNJE granice intervala, ne iznad vrha stubića —
        # inače je preseca kapica intervala.
        for xi, v, g in zip(x + pomeraj, sredine, gornje):
            ax.text(xi, v + g + 0.028, f"{v:.2f}", ha="center", fontsize=7.5, color=SEKUNDARNO)

    ax.set_xticks(x, [n for _, n in ciljevi])
    ax.set_ylim(0, 1.12)
    ax.set_ylabel("tačnost")
    ax.xaxis.grid(False)
    _bez_okvira(ax)
    ax.legend(frameon=False, ncols=3, loc="upper center", bbox_to_anchor=(0.5, -0.10))
    ax.set_title("Tačnost po ciljevima sa 95% intervalima poverenja (test skup, n=240)",
                 fontsize=11, pad=12, loc="left")
    sacuvaj(fig, izlaz, "f2-tacnost-po-ciljevima.png")


def f3_f1_po_klasama(mere: dict, izlaz: Path, cilj: str = "priority") -> None:
    """Neizbalansirane klase: prosek krije promašaj retkih."""
    sistemi = [s for s in REDOSLED if s in mere]
    klase = mere[sistemi[0]]["metrics"][cilj]["confusion_matrix"]["labels"]
    podrska = [mere[sistemi[0]]["metrics"][cilj]["per_class"][k]["support"] for k in klase]
    x = np.arange(len(klase))
    sirina = 0.26

    fig, ax = plt.subplots(figsize=(7.4, 3.8))
    for k, sistem in enumerate(sistemi):
        vrednosti = [mere[sistem]["metrics"][cilj]["per_class"][kl]["f1"] for kl in klase]
        pomeraj = (k - (len(sistemi) - 1) / 2) * sirina
        ax.bar(x + pomeraj, vrednosti, sirina * 0.92, label=NAZIV[sistem],
               color=BOJA[sistem], edgecolor=PODLOGA, linewidth=1.4)
        for xi, v in zip(x + pomeraj, vrednosti):
            ax.text(xi, v + 0.03, f"{v:.2f}", ha="center", fontsize=7, color=SEKUNDARNO)

    ax.set_xticks(x, [f"{k}\n(n={n})" for k, n in zip(klase, podrska)])
    ax.set_ylim(0, 1.12)
    ax.set_ylabel("F1")
    ax.xaxis.grid(False)
    _bez_okvira(ax)
    ax.legend(frameon=False, ncols=3, loc="upper center", bbox_to_anchor=(0.5, -0.12))
    ax.set_title("F1 po klasama prioriteta", fontsize=11, pad=12, loc="left")
    sacuvaj(fig, izlaz, "f3-f1-po-klasama.png")


def f4_ordinalna_greska(ocene: dict, izlaz: Path) -> None:
    """Nije važno samo koliko sistem greši, nego i za koliko nivoa."""
    sistemi = [s for s in REDOSLED if s in ocene]
    razmaci = [0, 1, 2, 3]
    x = np.arange(len(razmaci))
    sirina = 0.26

    fig, ax = plt.subplots(figsize=(7.0, 3.6))
    for k, sistem in enumerate(sistemi):
        d = [z["score"]["priority_distance"] for z in ocene[sistem]]
        udeli = [sum(1 for v in d if v == r) / len(d) for r in razmaci]
        pomeraj = (k - (len(sistemi) - 1) / 2) * sirina
        ax.bar(x + pomeraj, udeli, sirina * 0.92, label=NAZIV[sistem],
               color=BOJA[sistem], edgecolor=PODLOGA, linewidth=1.4)
        for xi, v in zip(x + pomeraj, udeli):
            if v > 0.015:
                ax.text(xi, v + 0.02, f"{v:.0%}", ha="center", fontsize=7, color=SEKUNDARNO)

    ax.set_xticks(x, ["tačno", "za 1 nivo", "za 2 nivoa", "za 3 nivoa"])
    ax.set_ylim(0, 1.08)
    ax.set_ylabel("udeo zahteva")
    ax.xaxis.grid(False)
    _bez_okvira(ax)
    ax.legend(frameon=False, ncols=3, loc="upper center", bbox_to_anchor=(0.5, -0.12))
    ax.set_title("Koliko daleko promašuje prioritet", fontsize=11, pad=12, loc="left")
    sacuvaj(fig, izlaz, "f4-ordinalna-greska.png")


def f5_risk_coverage(mere: dict, izlaz: Path, cilj: str = "decision_correct") -> None:
    """Da li skor pouzdanosti razdvaja pouzdane od nepouzdanih slučajeva."""
    fig, ax = plt.subplots(figsize=(7.0, 4.0))

    najmanja_pokrivenost = 1.0
    for sistem in [s for s in REDOSLED if s in mere]:
        krive = mere[sistem]["metrics"].get("risk_coverage", {})
        kriva = krive.get(cilj) if isinstance(krive, dict) and cilj in krive else None
        if not kriva:
            continue
        tacke = [t for t in kriva["points"] if t["accuracy_on_auto"] is not None]
        pokrivenost = [t["coverage"] for t in tacke]
        tacnost = [t["accuracy_on_auto"] for t in tacke]
        najmanja_pokrivenost = min(najmanja_pokrivenost, min(pokrivenost))

        ax.plot(pokrivenost, tacnost, color=BOJA[sistem], linewidth=2, label=NAZIV[sistem])
        ax.plot(pokrivenost[0], tacnost[0], "o", color=BOJA[sistem], markersize=7,
                markeredgecolor=PODLOGA, markeredgewidth=1.5)
        # Direktna oznaka uz kraj linije: identitet ne sme da zavisi samo od boje,
        # a promena je premala da bi se videla na punoj skali — zato i brojevi.
        ax.text(pokrivenost[-1] - 0.012, tacnost[-1], f"  {NAZIV[sistem]}\n  {tacnost[0]:.2f} → {tacnost[-1]:.2f}",
                fontsize=7.5, color=SEKUNDARNO, va="center", ha="left")

    ax.set_xlabel("pokrivenost — udeo automatski obrađenih zahteva")
    ax.set_ylabel("tačnost odluke na automatskom podskupu")
    # Puna skala: mala promena ne sme da izgleda velika zbog isečene ose.
    ax.set_ylim(0, 1.02)
    ax.set_xlim(1.03, najmanja_pokrivenost - 0.22)
    _bez_okvira(ax)
    ax.legend(frameon=False, ncols=3, loc="upper center", bbox_to_anchor=(0.5, -0.16))
    ax.set_title("Risk–coverage: raste li tačnost kad se odbace nesigurni slučajevi",
                 fontsize=11, pad=12, loc="left")
    ax.text(0.0, -0.30, "tačka = pun obim bez odbacivanja; udesno = stroži prag i manja pokrivenost",
            transform=ax.transAxes, fontsize=7.5, color=PRIGUSENO)
    sacuvaj(fig, izlaz, "f5-risk-coverage.png")


def f6_vreme_obrade(ocene: dict, izlaz: Path) -> None:
    """Vreme po zahtevu — sa repovima, ne samo prosek."""
    sistemi = [s for s in REDOSLED if s in ocene]
    podaci = [[z["prediction"]["trace"]["total_ms"] for z in ocene[s]] for s in sistemi]

    fig, ax = plt.subplots(figsize=(6.6, 3.6))
    bp = ax.boxplot(podaci, orientation="horizontal", widths=0.55, patch_artist=True, showfliers=True,
                    flierprops={"marker": "o", "markersize": 3, "markerfacecolor": PRIGUSENO,
                                "markeredgecolor": "none", "alpha": 0.5},
                    medianprops={"color": MASTILO, "linewidth": 1.6},
                    whiskerprops={"color": OSA}, capprops={"color": OSA})
    for kutija, sistem in zip(bp["boxes"], sistemi):
        kutija.set(facecolor=BOJA[sistem], edgecolor=PODLOGA, linewidth=1.4, alpha=0.85)

    for i, (sistem, vrednosti) in enumerate(zip(sistemi, podaci), start=1):
        ax.text(np.median(vrednosti), i + 0.34, f"medijana {np.median(vrednosti):.0f} ms",
                fontsize=7.5, color=SEKUNDARNO, ha="center")

    ax.set_yticks(range(1, len(sistemi) + 1), [NAZIV[s] for s in sistemi])
    ax.set_xscale("log")
    ax.set_xlabel("vreme obrade jednog zahteva (ms, logaritamska skala)")
    ax.yaxis.grid(False)
    _bez_okvira(ax)
    ax.set_title("Vreme obrade", fontsize=11, pad=12, loc="left")
    sacuvaj(fig, izlaz, "f6-vreme-obrade.png")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="results/figures")
    argumenti = parser.parse_args()

    mere, ocene = ucitaj(PROJEKAT / "results" / "runs")
    izlaz = PROJEKAT / argumenti.out
    izlaz.mkdir(parents=True, exist_ok=True)

    print(f"Figure iz {len(mere)} sistema:")
    f1_matrica_konfuzije(mere, izlaz)
    f2_tacnost_sa_intervalima(mere, izlaz)
    f3_f1_po_klasama(mere, izlaz)
    f4_ordinalna_greska(ocene, izlaz)
    f5_risk_coverage(mere, izlaz)
    f6_vreme_obrade(ocene, izlaz)
    print(f"\nUpisano u {izlaz}")


if __name__ == "__main__":
    main()
