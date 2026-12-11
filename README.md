# Data and code for "From Human Requests to Distributed Work in an LLM Multi-Agent Workspace"

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24741398.svg)](https://doi.org/10.5281/zenodo.24741398)

A pseudonymous, text-free structural log of an LLM multi-agent workspace, with the scripts that reproduce every number, the data figure and the data tables of the paper "From Human Requests to Distributed Work in an LLM Multi-Agent Workspace" (M. L. Arifin and S. G. Rabiha, DeSE 2026, IEEE). Release v1.0 is archived on Zenodo: [doi:10.5281/zenodo.24741398](https://doi.org/10.5281/zenodo.24741398).

**Setting.** A self-hosted multi-agent workspace whose source code is publicly available, used by a small Indonesian digital-services firm. The data cover its first 20 days of operation (the study window).

## Quick start

Python 3.11 with the pinned packages:

```
python -m venv .venv
.venv/bin/pip install -r requirements.txt        # Windows: .venv\Scripts\pip install -r requirements.txt
.venv/bin/python scripts/reproduce.py             # every printed number
.venv/bin/python scripts/export_floats.py         # Fig. 2 and the data tables, written to output/
```

Each script prints `PASS|FAIL` lines and a summary line, and exits with status 0 only if nothing fails (`reproduce.py` takes about half a minute). What the keys mean, and what the figure and tables contain: [docs/reproduce.md](docs/reproduce.md).

## The data at a glance

Every agent run sits at the centre: it is executed by one agent, usually works on one task, and traces back to the run or person that started it. Following those links back to a root run gives a **request chain**.

```mermaid
flowchart LR
  P["HUMAN<br/>pooled people"] -->|starts| C["Request chain<br/>runs linked by parent_run"]
  C -->|holds| R["Run<br/>runs.csv"]
  H["Handover<br/>handovers.csv"] -.->|from_run, to_run| R
  R -->|executed by| A["Agent<br/>agents.csv"]
  R -->|works on| T["Task<br/>tasks.csv"]
  A -->|member of| S["Squad<br/>squads.csv"]
  AS["Assignment act<br/>assignments.csv<br/>to an agent or a squad"] -.->|on| T
```

- A **request chain** is the set of runs that trace back to one root run through each run's triggering run, else the run it retries; a rerun roots its own chain.
- An **assignment act** is a task created with, or reassigned to, an agent or a squad. A **trigger act** is a run started by another agent's run.
- A **handover** is two consecutive runs on the same task by different agents.
- `data/ocel/` holds the object-centric subset (OCEL 2.0) that RQ1 and the pm4py comparator read. `reproduce.py` computes RQ1 from it, RQ2 and RQ3 from the relational tables, and checks that the two sources agree chain by chain on every RQ1 measure.

Full ERD, the OCEL object and event model, and notes on the mixed-kind columns: [docs/data-model.md](docs/data-model.md). Every column: [DATA_DICTIONARY.md](DATA_DICTIONARY.md).

## Files

| Path | Content |
|---|---|
| `data/agents.csv`, `squads.csv`, `squad_members.csv` | configured agents (leader flag, primary squad), squads (display label, function family, leader, archived flag) and memberships |
| `data/tasks.csv` | tasks created in the window: creation time, creating run, kind of the first assignee |
| `data/runs.csv` | agent runs enqueued in the window: times, agent, task, squad and its source, leader role, parent run and link, rerun link, trigger |
| `data/assignments.csv` | assignment acts in the window: kind, time, sender, receiver, task |
| `data/handovers.csv` | handovers of work in the window |
| `data/human_pool.csv` | one row: the pooled actor `HUMAN` and the number of human members it stands for |
| `data/ocel/` | `objects.csv`, `o2o.csv`, `events.csv`, `e2o.csv`: the object-centric subset |
| `DATA_DICTIONARY.md` | every column: type, missing values, distinct values, meaning, value range |
| `docs/data-model.md`, `docs/reproduce.md` | data model diagrams; keys, figure and tables explained |
| `expected_numbers.json`, `expected_figures.json` | the printed values and the plotted rows of Fig. 2 that the scripts check |
| `scripts/reproduce.py`, `scripts/export_floats.py` | recompute every key; redraw Fig. 2 and rebuild the data tables |
| `CITATION.cff`, `.zenodo.json` | citation and archive metadata |

## What the data leave out

- **No individual people.** All human members are one pooled actor, `HUMAN`; the head count is given once (`data/human_pool.csv`). No per-person row or column, no human squad memberships, no human-performed events.
- **No absolute time.** Times are hours from the window start (window [0, 480) h; halves [0, 240) and [240, 480)), rounded to 4 decimals (0.36 seconds). No date, weekday or clock time appears in any data file; the only calendar reference is the dataset table's month label ("Oct 2026"), as the paper prints it. Four decimals is the coarsest rounding at which every number reproduces: with 2 or 3, ties between rounded times change which running run a reassignment is attributed to.
- **No original identifiers.** Random codes: agents `A###`, squads `S##`, tasks `T####`, runs `R#####`, events `E######`; a request carries the digits of its root run (`Q#####`). The map is not released. Codes are drawn in creation order (runs: enqueue order; events: the export order of the event log), because the seeded procedures and the analysis follow that order; someone who knows the workspace may still match some events by relative time and structure.
- **No names.** Squads carry a display label (function family and letter, e.g. `Engineering A`; the small squads `Small squad A` to `E`) and the function family the analysis uses, which pools the small squads and the one archived squad. Letters follow started runs with a known squad in the window, most first (ties by code); the paper names squads only by function family. Agents carry only their code, leader flag and primary squad.
- **No content.** No free text (task titles and descriptions, comments, chat messages, agent instructions, run outputs, error messages), no credentials, no customer data. Also out: pull requests, error classes, run status and failure fields, who cancelled a run, reopen counts, token usage, model, runtime and host details, project and domain labels. Failures, retries and reruns appear only as lineage links (`parent_run` with `parent_link`, `rerun_of`); a run's trigger is only `assignment` or `other`; event activities are coarse (`run enqueued`, `run started`, `run ended`, `task activity`). Only the columns the printed numbers need are included.
- **Study window only.** Tasks, runs, assignment acts and handovers are those inside the window, and every link of a window row stays inside it. Agent, squad and membership rows cover the whole configuration; membership times are in window hours (negative = before the window).

## Licences

- Code (`scripts/`): MIT License, see `LICENSE`.
- Data (`data/`, `expected_numbers.json`, `expected_figures.json`): Creative Commons Attribution 4.0 International (CC BY 4.0), see `LICENSE-DATA`.

## How to cite

Please cite the paper, and the data release when you use the data or scripts.

- Paper: M. L. Arifin and S. G. Rabiha, "From Human Requests to Distributed Work in an LLM Multi-Agent Workspace," in *Proc. 19th Int. Conf. on Developments in eSystems Engineering (DeSE 2026)*, IEEE, 2026.
- Data and code: M. L. Arifin and S. G. Rabiha, *Data and code for "From Human Requests to Distributed Work in an LLM Multi-Agent Workspace"*, v1.0, Zenodo, 2026, doi:[10.5281/zenodo.24741398](https://doi.org/10.5281/zenodo.24741398).

```bibtex
@misc{arifin2026distworkdata,
  author    = {Arifin, Muhammad Luthfi and Rabiha, Sucianna Ghadati},
  title     = {Data and code for ``From Human Requests to Distributed Work in an {LLM} Multi-Agent Workspace''},
  version   = {v1.0},
  publisher = {Zenodo},
  year      = {2026},
  doi       = {10.5281/zenodo.24741398},
  url       = {https://doi.org/10.5281/zenodo.24741398}
}
```
