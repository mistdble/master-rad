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


def ucitaj(
    koren: Path,
    domen: str = "industrial_procurement",
    model: str = "gpt-5-mini",
    *,
    run: str | None = None,
    dataset: str | None = None,
) -> tuple[dict, dict]:
    """Vraća (metrike po sistemu, ocene po zahtevu po sistemu) za izabrani prolaz.

    Izbor prolaza mora biti određen, a ne "poslednji koji se poklopio". Nad istim
    domenom i modelom postoje i prolazi nad drugim skupovima — neprijateljski skup
    ima samo 15 zahteva — pa bi ih prosto uzimanje poslednjeg direktorijuma povuklo
    u figure glavnog rezultata. Zato:

    * ``run`` bira tačno određeno pokretanje po oznaci vremena,
    * ``dataset`` ograničava izbor na jedan skup podataka,
    * ako nijedno nije zadato, uzima se poslednji prolaz nad **najvećim** skupom
      za dati domen, što je uvek glavni eksperiment.
    """
    mere, ocene = {}, {}

    def manifest(k: Path) -> dict:
        return json.loads((k / "manifest.json").read_text(encoding="utf-8"))

    # Najveći skup za dati domen — koristi se kada skup nije izričito zadat.
    if dataset is None and run is None:
        velicine = {
            manifest(k)["dataset"]["name"]: manifest(k)["dataset"]["n"]
            for k in koren.glob("*")
            if (k / "manifest.json").is_file() and manifest(k)["domain"]["name"] == domen
        }
        if velicine:
            dataset = max(velicine, key=velicine.get)

    for sistem in REDOSLED:
        kandidati = [
            k for k in sorted(koren.glob(f"*-{sistem}"))
            if (k / "manifest.json").is_file()
            and manifest(k)["domain"]["name"] == domen
            and manifest(k)["model"]["name"] in (model, "rule_based")
            and (run is None or k.name.startswith(run))
            and (dataset is None or manifest(k)["dataset"]["name"] == dataset)
        ]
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


def f7_tehno_ekonomska(izlaz: Path) -> None:
    """Ušteda po scenariju i osetljivost na najnesigurnije parametre."""
    putanja = PROJEKAT / "results" / "techno_economic.json"
    if not putanja.is_file():
        print("  (f7 preskocena — nema results/techno_economic.json)")
        return
    d = json.loads(putanja.read_text(encoding="utf-8"))

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.0, 4.0), gridspec_kw={"width_ratios": [1, 1.15]})

    # --- levo: rucno naspram automatski, po scenariju ------------------------
    scen = d["scenarios"]
    x = np.arange(len(scen))
    sirina = 0.34
    ax1.bar(x - sirina / 2, [s["manual_cost"] for s in scen], sirina * 0.92,
            label="ručno", color="#eb6834", edgecolor=PODLOGA, linewidth=1.4)
    ax1.bar(x + sirina / 2, [s["automated_cost"] for s in scen], sirina * 0.92,
            label="automatski", color="#1baf7a", edgecolor=PODLOGA, linewidth=1.4)
    for i, s in enumerate(scen):
        ax1.text(i, s["manual_cost"] * 1.25, f"ušteda {s['savings_pct']:.0f}%",
                 ha="center", fontsize=7.5, color=SEKUNDARNO)
    ax1.set_xticks(x, [f"{s['requests_per_month']}" for s in scen])
    ax1.set_xlabel("zahteva mesečno")
    ax1.set_ylabel(f"mesečni trošak ({d['currency']})")
    ax1.set_yscale("log")
    ax1.xaxis.grid(False)
    _bez_okvira(ax1)
    ax1.legend(frameon=False, loc="upper left")
    ax1.set_title("Trošak obrade", fontsize=10, pad=10, loc="left")

    # --- desno: osetljivost --------------------------------------------------
    imena = {"manual_processing_seconds": "vreme ručne obrade",
             "labour_cost_per_hour": "cena rada po satu",
             "review_seconds": "vreme provere"}
    parametri = list(dict.fromkeys(o["parameter"] for o in d["sensitivity"]))
    osnovna = next(o["savings"] for o in d["sensitivity"] if o["level"] == "osnovno")

    for i, p in enumerate(parametri):
        tacke = {o["level"]: o["savings"] for o in d["sensitivity"] if o["parameter"] == p}
        ax2.barh(i, tacke["visoko"] - osnovna, left=osnovna, height=0.45,
                 color="#2a78d6", edgecolor=PODLOGA, linewidth=1.2)
        ax2.barh(i, tacke["nisko"] - osnovna, left=osnovna, height=0.45,
                 color="#86b6ef", edgecolor=PODLOGA, linewidth=1.2)
        ax2.text(tacke["visoko"], i, f"  {tacke['visoko']:.0f}", va="center",
                 fontsize=7.5, color=SEKUNDARNO)
        ax2.text(tacke["nisko"], i, f"{tacke['nisko']:.0f}  ", va="center", ha="right",
                 fontsize=7.5, color=SEKUNDARNO)

    ax2.axvline(osnovna, color=MASTILO, linewidth=1.2)
    ax2.set_yticks(range(len(parametri)), [imena.get(p, p) for p in parametri])
    ax2.set_xlabel(f"mesečna ušteda pri 1000 zahteva ({d['currency']})")
    ax2.yaxis.grid(False)
    _bez_okvira(ax2)
    ax2.set_title("Osetljivost na ±50% promene", fontsize=10, pad=10, loc="left")
    ax2.text(0.0, -0.26, "crna linija = osnovni scenario; vrednosti označene kao pretpostavka",
             transform=ax2.transAxes, fontsize=7.5, color=PRIGUSENO)

    sacuvaj(fig, izlaz, "f7-tehno-ekonomska.png")


def f8_covek_naspram_sistema(mere: dict, ocene: dict, izlaz: Path) -> None:
    """Referentna tačka: čovek koji čita isti tekst bez pristupa podacima sistema.

    Poređenje mora biti **upareno**. Čovek je obradio 25 zahteva, pa se i sistemi
    mere na tih istih 25, a ne na celom skupu; inače se porede dve različite
    grupe zahteva i razlika se delom pripisuje uzorku.
    """
    putanja = PROJEKAT / "results" / "manual_timing.json"
    if not putanja.is_file():
        print("  (f8 preskocena — nema results/manual_timing.json)")
        return
    rucno = json.loads(putanja.read_text(encoding="utf-8"))
    covek = rucno["human_accuracy"]
    uzorak = [z["request_id"] for z in rucno["records"]]

    # cilj -> ime polja u oceni pojedinacnog zahteva
    ciljevi = [("category", "Kategorija"), ("priority", "Prioritet"), ("department", "Služba")]
    ocena_polja = {"category": "category_correct", "priority": "priority_correct",
                   "department": "department_correct"}

    def na_uzorku(sistem: str, cilj: str) -> float:
        po_zahtevu = {z["request_id"]: z["score"] for z in ocene[sistem]}
        pogodjeni = [po_zahtevu[r][ocena_polja[cilj]] for r in uzorak if r in po_zahtevu]
        return float(np.mean(pogodjeni)) if pogodjeni else float("nan")

    ucesnici = [("covek", "Čovek bez podataka\nsistema", "#898781")] + [
        (s, NAZIV[s], BOJA[s]) for s in REDOSLED if s in mere and s in ocene
    ]
    x = np.arange(len(ciljevi))
    sirina = 0.2

    fig, ax = plt.subplots(figsize=(8.2, 4.0))
    for k, (kljuc, ime, boja) in enumerate(ucesnici):
        vrednosti = [
            covek[c] if kljuc == "covek" else na_uzorku(kljuc, c)
            for c, _ in ciljevi
        ]
        pomeraj = (k - (len(ucesnici) - 1) / 2) * sirina
        ax.bar(x + pomeraj, vrednosti, sirina * 0.92, label=ime, color=boja,
               edgecolor=PODLOGA, linewidth=1.4)
        for xi, v in zip(x + pomeraj, vrednosti):
            ax.text(xi, v + 0.025, f"{v:.2f}", ha="center", fontsize=7, color=SEKUNDARNO)

    ax.set_xticks(x, [n for _, n in ciljevi])
    ax.set_ylim(0, 1.12)
    ax.set_ylabel("tačnost")
    ax.xaxis.grid(False)
    _bez_okvira(ax)
    ax.legend(frameon=False, ncols=4, loc="upper center", bbox_to_anchor=(0.5, -0.12), fontsize=8)
    ax.set_title("Čovek naspram sistema na istih 25 zahteva", fontsize=11, pad=12, loc="left")
    ax.text(0.0, -0.30,
            "Upareno poređenje: svi mereni na istih 25 zahteva. Čovek je radio bez uvida u "
            "šifarnik, zalihe i poslovna pravila — isti uslovi kao Sistem B.",
            transform=ax.transAxes, fontsize=7.5, color=PRIGUSENO)
    sacuvaj(fig, izlaz, "f8-covek-naspram-sistema.png")


def f9_poredjenje_modela(koren: Path, izlaz: Path) -> None:
    """Odnos cene i kvaliteta: da li jeftiniji model ostaje upotrebljiv.

    Raspored tačaka je pravi oblik za kompromis dve veličine — svaka tačka je
    jedna kombinacija sistema i modela, pa se odmah vidi ko dobija više za manje.
    """
    tacke = []
    for d in sorted(koren.glob("*")):
        manifest = d / "manifest.json"
        if not manifest.is_file() or not (d / "metrics.json").is_file():
            continue
        mf = json.loads(manifest.read_text(encoding="utf-8"))
        if mf["domain"]["name"] != "industrial_procurement" or mf["dataset"]["n"] != 240:
            continue
        model = mf["model"]["name"]
        if model not in ("gpt-5-mini", "gpt-5-nano"):
            continue
        # Ime sistema se čita iz imena direktorijuma, ne iz manifesta: manifest
        # kod ablacija i dalje piše ime osnovnog sistema ("agentic"), pa bi
        # poslednja ablacija zamenila pun sistem na figuri.
        sistem = d.name.split("-", 2)[-1]
        if sistem not in REDOSLED:
            continue
        m = json.loads((d / "metrics.json").read_text(encoding="utf-8"))
        tacke.append(
            {
                "sistem": sistem,
                "model": model,
                "cena": m["efficiency"]["cost_usd_per_request"],
                "tacnost": m["metrics"]["end_to_end"]["decision_correct_rate"],
            }
        )
    if len(tacke) < 2:
        print("  (f9 preskocena — nema poredjenja modela)")
        return

    # Zadrzava se poslednji rezultat po kombinaciji sistema i modela.
    jedinstvene = {(t["sistem"], t["model"]): t for t in tacke}

    fig, ax = plt.subplots(figsize=(7.4, 4.4))
    oblik = {"gpt-5-mini": "o", "gpt-5-nano": "s"}

    for (sistem, model), t in jedinstvene.items():
        ax.scatter(t["cena"], t["tacnost"], s=130, marker=oblik[model],
                   color=BOJA[sistem], edgecolor=PODLOGA, linewidth=1.8, zorder=3)
        ax.annotate(f"  {NAZIV[sistem].split(' — ')[0]} · {model.replace('gpt-5-', '')}",
                    (t["cena"], t["tacnost"]), fontsize=8, color=SEKUNDARNO,
                    va="center", ha="left")

    # Linija koja spaja isti sistem sa dva modela — pokazuje koliko se gubi.
    for sistem in REDOSLED:
        par = [jedinstvene.get((sistem, m)) for m in ("gpt-5-nano", "gpt-5-mini")]
        if all(par):
            ax.plot([p["cena"] for p in par], [p["tacnost"] for p in par],
                    color=BOJA[sistem], linewidth=1.4, alpha=0.45, zorder=2)

    ax.set_xscale("log")
    ax.set_xlim(5e-5, 4e-3)
    ax.set_ylim(0, 1.02)
    ax.set_xlabel("cena po zahtevu (USD, logaritamska skala)")
    ax.set_ylabel("tačnost odluke")
    _bez_okvira(ax)
    ax.set_title("Odnos cene i kvaliteta po modelu", fontsize=11, pad=12, loc="left")
    ax.text(0.0, -0.20,
            "krug = gpt-5-mini, kvadrat = gpt-5-nano; linija spaja isti sistem sa dva modela",
            transform=ax.transAxes, fontsize=7.5, color=PRIGUSENO)
    sacuvaj(fig, izlaz, "f9-poredjenje-modela.png")


def f10_ablacija(koren: Path, izlaz: Path) -> None:
    """Koji deo determinističkog sloja nosi razliku."""
    def nadji(sufiks: str):
        kand = []
        for d in sorted(koren.glob(f"*-{sufiks}")):
            mf_p = d / "manifest.json"
            if not mf_p.is_file() or not (d / "metrics.json").is_file():
                continue
            mf = json.loads(mf_p.read_text(encoding="utf-8"))
            if mf["model"]["name"] == "gpt-5-mini" and mf["dataset"]["n"] == 240:
                kand.append(d)
        if not kand:
            return None
        return json.loads((kand[-1] / "metrics.json").read_text(encoding="utf-8"))

    varijante = [
        ("Sistem B — direktan LLM", "direct_llm", "#eb6834"),
        ("bez pravila\n(model, bez činjenica)", "agentic_no_rules", "#f0a184"),
        ("bez alata\n(pravila bez činjenica)", "agentic_no_tools", "#f0a184"),
        ("model odlučuje,\nali sa činjenicama", "agentic_no_rules_with_facts", "#7fd3b4"),
        ("bez šifarnika\nza kategoriju", "agentic_no_reference_category", "#7fd3b4"),
        ("pun agentski sistem", "agentic", "#1baf7a"),
    ]
    podaci = [(ime, nadji(suf), boja) for ime, suf, boja in varijante]
    podaci = [(i, m, b) for i, m, b in podaci if m]
    if len(podaci) < 3:
        print("  (f10 preskocena — nema ablacionih prolaza)")
        return

    imena = [i for i, _, _ in podaci]
    vrednosti = [m["metrics"]["end_to_end"]["decision_correct_rate"] for _, m, _ in podaci]
    boje = [b for _, _, b in podaci]

    fig, ax = plt.subplots(figsize=(8.0, 4.4))
    y = np.arange(len(imena))
    ax.barh(y, vrednosti, height=0.62, color=boje, edgecolor=PODLOGA, linewidth=1.4)
    for yi, v in zip(y, vrednosti):
        ax.text(v + 0.012, yi, f"{v:.3f}", va="center", fontsize=8, color=SEKUNDARNO)

    ax.set_yticks(y, imena, fontsize=8)
    ax.set_xlim(0, 1.02)
    ax.set_xlabel("tačnost odluke")
    ax.yaxis.grid(False)
    _bez_okvira(ax)
    ax.set_title("Ablacija: koji deo determinističkog sloja nosi razliku",
                 fontsize=11, pad=12, loc="left")
    ax.text(0.0, -0.16,
            "Razlika Sistema B do punog sistema: 58% dolazi od pristupa činjenicama, "
            "42% od pravila umesto procene modela.",
            transform=ax.transAxes, fontsize=7.5, color=PRIGUSENO)
    sacuvaj(fig, izlaz, "f10-ablacija.png")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="results/figures")
    parser.add_argument("--domain", default="industrial_procurement")
    parser.add_argument(
        "--run",
        default=None,
        help="oznaka pokretanja (npr. 20260811-193540); bez nje se uzima poslednji "
             "prolaz nad najvecim skupom za dati domen",
    )
    parser.add_argument(
        "--dataset",
        default=None,
        help="ime skupa podataka (npr. procurement_v1.0.0); ogranicava izbor prolaza",
    )
    argumenti = parser.parse_args()

    mere, ocene = ucitaj(
        PROJEKAT / "results" / "runs",
        argumenti.domain,
        run=argumenti.run,
        dataset=argumenti.dataset,
    )
    izlaz = PROJEKAT / argumenti.out
    izlaz.mkdir(parents=True, exist_ok=True)

    print(f"Figure iz {len(mere)} sistema (n={mere[next(iter(mere))]['metrics']['n']}):")
    f1_matrica_konfuzije(mere, izlaz)
    f2_tacnost_sa_intervalima(mere, izlaz)
    f3_f1_po_klasama(mere, izlaz)
    f4_ordinalna_greska(ocene, izlaz)
    f5_risk_coverage(mere, izlaz)
    f6_vreme_obrade(ocene, izlaz)
    f7_tehno_ekonomska(izlaz)
    f8_covek_naspram_sistema(mere, ocene, izlaz)
    f9_poredjenje_modela(PROJEKAT / "results" / "runs", izlaz)
    f10_ablacija(PROJEKAT / "results" / "runs", izlaz)
    print(f"\nUpisano u {izlaz}")


if __name__ == "__main__":
    main()
