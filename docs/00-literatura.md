# 00 — Pregled literature

**Status:** lista dogovorena sa mentorom (mejl od 2026-07-31, potvrđeno 2026-08-03) ·
ovaj dokument povezuje svaki izvor sa mestom u projektu gde je stvarno primenjen —
nije samo spisak, nego trag odluke.

Puni tekst pregleda (sinteza, ne samo spisak) ide u Poglavlje 2 rada. Ovaj dokument
je radna mapa: izvor → odluka koju obrazlaže → gde u repozitorijumu se ta odluka vidi.

---

## Naučni radovi — teorijska osnova

| Izvor | Šta obrazlaže u ovom radu | Gde se vidi |
|---|---|---|
| Vaswani i dr., „Attention Is All You Need" ([link](https://papers.neurips.cc/paper_files/paper/2017/hash/3f5ee243547dee91fbd053c1c4a845aa-Abstract.html)) | Teorijski uvod — Transformer arhitektura na kojoj počivaju modeli korišćeni u sva tri sistema | Poglavlje 2 (teorijska osnova), nema direktnog koda — objašnjava **na čemu** LLM interfejs radi |
| Devlin i dr., „BERT" ([link](https://aclanthology.org/N19-1423/)) | Kontekst za poređenje pretreniranih modela sa pristupom zasnovanim na instrukcijama (zero-shot) koji rad koristi | Poglavlje 2 — kontrast sa pristupom u `src/reqproc/llm/` (nema fine-tuninga, vidi B4 u [06-odbrana.md](06-odbrana.md)) |
| Brown i dr., „Language Models Are Few-Shot Learners" ([link](https://proceedings.neurips.cc/paper_files/paper/2020/hash/1457c0d6bfcb4967418bfb8ac142f64a-Abstract.html)) | Osnova za zero-shot ekstrakciju i klasifikaciju bez treniranja — tačno pristup korišćen u sistemima B i C | `src/reqproc/llm/`, promptovi u `config/prompts/` |
| Yao i dr., „ReAct: Synergizing Reasoning and Acting" ([link](https://arxiv.org/abs/2210.03629)) | Osnova za povezivanje zaključivanja modela sa pozivanjem alata | Sistem C, alati `find_catalog_item`/`check_inventory`/`get_equipment_info` u `src/reqproc/tools/`, [docs/02](02-arhitektura.md) |
| Guo i dr., „LLM Based Multi-Agents: Survey" ([link](https://arxiv.org/abs/2402.01680)) | Definicija agenata i višeagentskih sistema — osnova za razgraničenje šta JESTE agentsko u sistemu C | Odgovor na pitanje B1 u [06-odbrana.md](06-odbrana.md), sekcija „Tri sistema" |
| Tran i dr., „Multi-Agent Collaboration Mechanisms" ([link](https://arxiv.org/abs/2501.06322)) | Obrazlaže izbor **jednog centralizovanog orkestratora** umesto više agenata koji pregovaraju | Odluka „NE RADI SE: više autonomnih agenata" u [docs/04](04-roadmap.md), sekcija 2 |
| Han i dr., „LLM Multi-Agent Systems: Challenges" ([link](https://arxiv.org/abs/2402.03578)) | Ograničenja višeagentskih sistema (koordinacija, pouzdanost, kontekst) — razlog zašto je izabran **kontrolisan workflow**, ne autonomni multi-agent | [docs/04](04-roadmap.md) sekcija 2 „NE RADI SE"; odgovor B1 u [06-odbrana.md](06-odbrana.md) |
| Li i dr., „Synthetic Data Generation with LLMs for Text Classification" ([link](https://arxiv.org/abs/2310.07849)) | Metodologija generisanja sintetičkog skupa i njegova ograničenja | [docs/03](03-eksperimentalni-dizajn.md) — label-first metodologija; ograničenje 1 u [docs/05](05-rezultati.md) |
| Razma & Jurkus, „AI-Based Classification of IT Support Requests" ([link](https://doi.org/10.3390/systems14020223)) | Primenjeni rad strukturno istog problema (klasifikacija/prioritizacija/rutiranje servisnih zahteva, F1 evaluacija) | Direktan oslonac za izbor **drugog domena** (IT podrška) kao dokaza generičnosti; `config/domains/it_support.yaml` |

## Standardi i tehnička dokumentacija

| Izvor | Šta obrazlaže u ovom radu | Gde se vidi |
|---|---|---|
| NIST, „AI Risk Management Framework 1.0" ([link](https://www.nist.gov/publications/artificial-intelligence-risk-management-framework-ai-rmf-10)) | Pouzdanost, ljudski nadzor, merenje performansi, dokumentovanje procesa | `confidence.py`, HITL gate, `manifest.json` reproduktivnost — [docs/02](02-arhitektura.md) |
| NIST, „GenAI Profile" ([link](https://www.nist.gov/publications/artificial-intelligence-risk-management-framework-generative-artificial-intelligence)) | Rizici generativne AI: netačni izlazi, potreba za validacijom, ljudska provera | `validation.py`, detektor ubačenih uputstava, bezuslovni okidači u [06-odbrana.md](06-odbrana.md) sekcija 3.4 |
| LangGraph, „Workflows and Agents" ([link](https://docs.langchain.com/oss/python/langgraph/workflows-agents)) | Tehnička osnova za kontrolisan tok sa stanjem, uslovnim granama, pozivanjem alata i `interrupt()` za predaju čoveku | Sistem C, [docs/02](02-arhitektura.md) sekcija 4; odgovor B2 u [06-odbrana.md](06-odbrana.md) |
| scikit-learn, „Classification Report" ([link](https://scikit-learn.org/stable/modules/generated/sklearn.metrics.classification_report.html)) | Preciznost, odziv, F1 po kategoriji | `src/reqproc/evaluation/` |
| scikit-learn, „F1 Score" ([link](https://scikit-learn.org/stable/modules/generated/sklearn.metrics.f1_score.html)) | Macro/weighted F1 za poređenje sistema A/B/C | `src/reqproc/evaluation/`, [docs/05](05-rezultati.md) |

---

## Napomena

Ova mapa pokazuje da izbor svake veće arhitektonske odluke (kontrolisan workflow
umesto autonomnog multi-agenta, tool-calling umesto čistog generisanja, label-first
sintetički dataset, drugi domen baš IT podrška, HITL gate) ima oslonac u literaturi
koju je mentor odobrio 2026-08-03 — nije naknadno pronađena da opravda već napravljen
izbor. Ovo je direktan materijal za odgovor na pitanje D1 („gde je naučni doprinos")
u [06-odbrana.md](06-odbrana.md).

Spisak se dopunjava tokom pisanja Poglavlja 2, u skladu sa najavom u mejlu od
2026-07-31.
