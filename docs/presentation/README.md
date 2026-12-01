# Presentation: tino_log_investigator

Slides and diagram from the FACM11 presentation of the `tino_log_investigator` workflow (code on the `tino` branch).

| File | What it is |
| ---- | ---------- |
| `harness.svg` | The harness diagram: one shared LangGraph loop runs every workflow |
| `harness.mmd` | The same diagram as Mermaid source, drawn below |
| `log-investigator.pptx` | The 8-slide deck, exported from the online slides |
| `harness-whiteboard.png` | The whiteboard version of the diagram |

## The harness

![Incident-Trawlers harness](harness.svg)

```mermaid
flowchart LR
    req(["POST /workflows/{name}/runs"]) --> lookup["WORKFLOWS[name]<br/>finds the config"]
    registry["WORKFLOWS registry<br/>default · zim_incident · rakesh_doc_intel · tino_log_investigator"] -- "state + tools + prompt" --> lookup
    lookup --> call_model

    subgraph loop["Shared agent loop · app/core/langgraph/graph.py"]
        call_model["call_model<br/>Claude picks the next step"] --> decide{"tool calls?"}
        decide -- yes --> run_tools["run_tools<br/>runs the tools Claude asked for"]
        run_tools -- "tool results" --> call_model
    end

    decide -- no --> answer(["Answer<br/>+ trace file, LangSmith run"])
```

- **A workflow is config:** a state schema, the tools its Claude may use, and a default prompt (`app/workflows/<name>.py`).
- **The loop repeats** while Claude asks for tools, and stops after 20 node visits (`recursion_limit`).
- **Every step is traced** to `tracelogs/<workflow>/`, and to LangSmith when tracing is on.

## The talk in one line

**Python measures, Claude explains.** `analyze_log` and `search_log` count and find lines in plain Python and return line numbers; `search_knowledge` adds YARN/HDFS background that the prompt marks as context, not evidence.
