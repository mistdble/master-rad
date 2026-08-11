"""Sistem C — kontrolisani agentski workflow.

Isti čvorovi se mogu izvršiti na dva načina:

* **LangGraph** — deklarativan graf sa uslovnim granama. Njegova stvarna korist
  ovde je što se dijagram toka može generisati **iz koda** (`mermaid()`), pa UML
  u radu ne može da se raziđe sa implementacijom, i što nudi tačku prekida za
  uključivanje čoveka.
* **SimpleRunner** — istih tridesetak linija običnog Pythona. Postoji kao
  rezerva i kao dokaz da workflow ne zavisi od biblioteke: ako LangGraph
  postane problem, prelazak je izmena jednog argumenta.

Oba pokretača moraju da daju identičan rezultat; to proverava test.
"""

from __future__ import annotations

import time
from typing import Literal

from langgraph.graph import END, START, StateGraph

from ..config import DomainConfig
from ..llm.base import LLMProvider
from ..models import ProcessingResult, RequestInput
from .nodes import GraphState, Nodes

# Redosled i grananje su definisani na jednom mestu, pa oba pokretača
# opisuju isti tok.
GRANE_POSLE_IZDVAJANJA = {
    "failed": "gate",              # model nije vratio upotrebljiv odgovor
    "unknown_category": "reclassify",
    "ok": "enrich",
}


def build_graph(nodes: Nodes):
    """Sklapa LangGraph graf od čvorova."""
    graf = StateGraph(GraphState)

    graf.add_node("intake", nodes.intake)
    graf.add_node("extract", nodes.extract)
    graf.add_node("reclassify", nodes.reclassify)
    graf.add_node("enrich", nodes.enrich)
    graf.add_node("check", nodes.check)
    graf.add_node("decide_priority", nodes.decide_priority)
    graf.add_node("route", nodes.route)
    graf.add_node("gate", nodes.gate)

    graf.add_edge(START, "intake")
    graf.add_edge("intake", "extract")
    graf.add_conditional_edges("extract", nodes.branch_after_extract, GRANE_POSLE_IZDVAJANJA)
    graf.add_edge("reclassify", "enrich")
    graf.add_edge("enrich", "check")
    graf.add_edge("check", "decide_priority")
    graf.add_edge("decide_priority", "route")
    graf.add_edge("route", "gate")
    graf.add_edge("gate", END)

    return graf.compile()


class SimpleRunner:
    """Sekvencijalno izvršavanje istih čvorova, bez ijedne spoljne zavisnosti."""

    def __init__(self, nodes: Nodes) -> None:
        self.nodes = nodes

    def invoke(self, state: GraphState) -> GraphState:
        state.update(self.nodes.intake(state))
        state.update(self.nodes.extract(state))

        grana = self.nodes.branch_after_extract(state)
        if grana != "failed":
            if grana == "unknown_category":
                state.update(self.nodes.reclassify(state))
            state.update(self.nodes.enrich(state))
            state.update(self.nodes.check(state))
            state.update(self.nodes.decide_priority(state))
            state.update(self.nodes.route(state))

        state.update(self.nodes.gate(state))
        return state


class AgenticProcessor:
    """Obrada kroz kontrolisani workflow: model, alati, pravila i provere.

    `ablation` isključuje pojedine delove determinističkog sloja. Postoji da bi
    se izmerilo **koji** njegov deo nosi razliku, a ne samo da je nosi:

    * ``"no_tools"`` — bez pretrage referentnih podataka; pravila rade samo nad
      onim što je model izdvojio
    * ``"no_rules"`` — alati rade, ali prioritet i službu procenjuje model
    * ``"no_reference_category"`` — vrsta se ne preuzima iz šifarnika

    Ablacija menja samo ponašanje ovog sistema; jezgro ostaje netaknuto.
    """

    name = "agentic"

    def __init__(
        self,
        config: DomainConfig,
        provider: LLMProvider,
        *,
        runner: Literal["langgraph", "simple"] = "langgraph",
        ablation: str | None = None,
    ) -> None:
        self.config = config
        self.provider = provider
        self.ablation = ablation
        self.nodes = Nodes(config, provider, ablation=ablation)
        self.runner_kind = runner
        self.runner = build_graph(self.nodes) if runner == "langgraph" else SimpleRunner(self.nodes)

    def process(self, request: RequestInput) -> ProcessingResult:
        pocetak = time.perf_counter()
        stanje = self.runner.invoke({"request": request, "started_at": pocetak})
        rezultat: ProcessingResult = stanje["result"]
        rezultat.trace.total_ms = (time.perf_counter() - pocetak) * 1000
        return rezultat

    def mermaid(self) -> str:
        """Dijagram toka generisan iz stvarnog grafa.

        Koristi se za Activity dijagram u radu — time je zagarantovano da
        dijagram odgovara kodu, što je izričit zahtev (§18).
        """
        if self.runner_kind != "langgraph":
            raise RuntimeError("Dijagram se može generisati samo iz LangGraph pokretača.")
        return self.runner.get_graph().draw_mermaid()
