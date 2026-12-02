# Data and code for "From Human Requests to Distributed Work in an LLM Multi-Agent Workspace"

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24741398.svg)](https://doi.org/10.5281/zenodo.24741398)

This repository holds the pseudonymous, text-free structural log and the scripts that reproduce the numbers, the data figure and the data tables reported in the paper "From Human Requests to Distributed Work in an LLM Multi-Agent Workspace" (M. L. Arifin and S. G. Rabiha, DeSE 2026, IEEE). Release v1.0 is archived on Zenodo: [doi:10.5281/zenodo.24741398](https://doi.org/10.5281/zenodo.24741398).

**Setting.** The data come from a self-hosted multi-agent workspace whose source code is publicly available, used by a small Indonesian digital-services firm. They cover the workspace's first 20 days of operation (the study window).

## What the data are

A structural log of the work in the study window, as the paper follows it: each request chain (the runs that trace back to one root run through each run's triggering run, else the run it retries; a rerun roots its own chain), the tasks its runs worked on and created, the agent that executed each run, the squad of each run, which runs ran in the leader role, the assignment acts (a task created with or reassigned to an agent or a squad) and the trigger acts (a run started by another agent's run), the configured squads and their leaders, and the handovers of work between consecutive runs on a task.

The request objects and the relations that the paper's RQ1 reads from the object-centric event log are included as an object-centric subset (`data/ocel/`): request, run, task, agent and squad objects; the object-to-object relations `belongs to request`, `executes`, `created by run` and `member of`; and the events RQ1 reads (the run-started events) plus the agent-performed events that the pm4py comparator reads (every event an agent performed on a task: run lifecycle events and task activity events), with their `by` (agent), `of` (run) and `on` (task) relations. `scripts/reproduce.py` computes RQ1 from this subset, RQ2 and RQ3 from the relational tables, and checks that the two sources agree chain by chain on every RQ1 measure, as the paper does; it also computes the handover-of-work network of the pooled reading with pm4py's standard miner on this subset flattened by task.

`scripts/reproduce.py` recomputes every printed number, and `scripts/export_floats.py` redraws the data figure and rebuilds the data tables.

## What the data are not

1. **No individual human members.** All human members appear as one pooled actor, `HUMAN`. There is no per-person column or row, and their squad memberships are not included. The pooled actor's head count is given once, as the paper prints it (`data/human_pool.csv`).
2. **No absolute time.** Every time is given in hours from the start of the study window (window = [0, 480) h, halves [0, 240) and [240, 480)), rounded to 4 decimals (0.36 seconds). No date, weekday or clock time appears in any data file. The release's only calendar reference is the month label in the dataset table ("Oct 2026"), as the paper prints it. Four decimals is the coarsest rounding at which every number reproduces exactly: with 2 or 3 decimals, ties between rounded times change which running run a reassignment is attributed to.
3. **No original identifiers.** Agents, squads, tasks and runs carry random codes (`A###`, `S##`, `T####`, `R#####`); a request carries the digits of its root run (`Q#####`); events carry random codes `E######`. The map to the original identifiers is not released. Codes are drawn in creation order (runs: enqueue order; events: the export order of the event log, which orders events with equal times), because the seeded procedures and the event order of the analysis follow that order; someone who already knows the workspace may still be able to match some events by their relative times and structure.
4. **No names.** Squads carry only a display label (function family and letter, e.g. `Engineering A`; the small squads `Small squad A` to `E`) and the function family the analysis uses, in which the small squads and the one archived squad are pooled. Within each function family, letters are assigned in order of the started runs with a known squad in the window, most first (ties by code); the paper itself names squads only by function family. Agents carry only their code, whether they are a configured squad leader, and their primary squad.
5. **Excluded content.** No free text of any kind (task titles and descriptions, comments, chat messages, agent instructions, run outputs, error messages), no credentials, no customer data. Also excluded: pull requests, error classes, run status and failure fields, who cancelled a run, reopen counts, token usage, model, runtime and host details, and project and domain labels. Failures, retries and reruns appear only as lineage links (`parent_run` with `parent_link`, `rerun_of`). A run's trigger is given only as `assignment` or `other`. Event activities are coarse: `run enqueued`, `run started`, `run ended` (any final state) and `task activity` (any action of an agent on a task). Human-performed events are not included. Only the columns that the printed numbers need are included.
6. **Study window only.** Only tasks, runs, assignment acts and handovers inside the window are included; every link of a window row stays inside the window. Agent, squad and membership rows cover the whole configuration; membership creation times are in window hours (negative = before the window).

## Files

| Path | Content |
|---|---|
| `data/agents.csv` | configured agents: leader flag, primary squad |
| `data/squads.csv` | configured squads: display label, function family, leader agent, archived flag |
| `data/squad_members.csv` | agent memberships of squads, with creation time |
| `data/tasks.csv` | tasks created in the window: creation time, creating run, kind of the first assignee |
| `data/runs.csv` | agent runs enqueued in the window: times, agent, task, squad and its source, leader role, parent run and link, rerun link, trigger |
| `data/assignments.csv` | assignment acts in the window: kind, time, sender, receiver, task |
| `data/handovers.csv` | handovers of work in the window: consecutive runs on a task by different agents |
| `data/human_pool.csv` | one row: the pooled actor `HUMAN` and the number of human members it stands for |
| `data/ocel/objects.csv`, `o2o.csv`, `events.csv`, `e2o.csv` | the object-centric subset that RQ1 and the pm4py comparator read |
| `DATA_DICTIONARY.md` | every column: type, missing values, distinct values, meaning, value range |
| `expected_numbers.json` | the printed values (key: value) that `scripts/reproduce.py` checks |
| `expected_figures.json` | the plotted rows of Fig. 2 (all three panels), checked by `scripts/export_floats.py` |
| `scripts/reproduce.py` | recomputes every key from `data/` and compares it with `expected_numbers.json` |
| `scripts/export_floats.py` | redraws Fig. 2 and rebuilds the data tables from `data/` (through `reproduce.py`) and checks every plotted value and table cell |
| `CITATION.cff`, `.zenodo.json` | citation and archive metadata (GitHub's "Cite this repository" and the Zenodo record) |

## Reproduce

Python 3.11 with the pinned packages:

```
python -m venv .venv
.venv/bin/pip install -r requirements.txt        # Windows: .venv\Scripts\pip install -r requirements.txt
.venv/bin/python scripts/reproduce.py             # Windows: .venv\Scripts\python scripts\reproduce.py
```

The script prints one line per key, `PASS|FAIL <key> <expected> <got>`, and a summary line; it exits with status 0 only if every key passes. A run takes about half a minute. `--dump FILE` also writes every key the script computes, printed or not, to a JSON file.

The keys follow the paper: `window_days`, `pop_*` and `ctx_*` the dataset and populations; `rq1_*` the spread of human-started request chains by size stratum (1, 2–3, 4–11, ≥ 12 started runs) against a size-matched null; `xc_*` the agreement of the object-centric subset with the relational tables; `rq2_*` allocation versus execution (assignment acts, trigger acts and both combined, with all runs and acts or without leader-role runs); `rq3_*` leaders (leader-role run outcomes, where `self` means the run issued no allocation act; leaders' shares; the default leader assignment validity check); `cmp_*` the pooled organizational-mining reading; `v9_rho_trg_exec_with` the Spearman rank correlation of agents' started runs and trigger acts (all agents with a started run, average ranks, all runs and acts), and `v9_m4_*` the derivation of `cmp_pool_acts_n` (`rq2_asg_n` less the assignment acts a leader sends to the squad it leads, which pooling removes as self-loops, plus the trigger records, of which some runs never started); `v9_loso_*` the leave-one-squad-out range (each squad with a started run dropped in turn with the acts issued in its runs: lowest and highest Gini differences, leaders' surplus and agent-set size); `r8_d1_*` the assignment acts of agents that are not configured squad leaders; `r8_nsq_*` and `r8_nfam_*` the spread against nulls that permute labels only within the run's squad or within its function family (runs without a squad form one block; `_degenerate` flags cells no permutation can change, which get no test; Holm's correction within each null); `r8_dep_*` the linked-chain clusters (request chains joined when started runs of both work on the same task) and 95% limits from resampling these clusters (`r8_dep_comp_*`), from the shared chain resamples (`r8_dep_chain_*`) and from a two-way bootstrap that resamples chains and agents (`r8_dep_2w_*`, the interval of record when the largest cluster holds more than 20% of the started runs, `r8_dep_dominated`); `rob_*` and `sens_*` the robustness checks; `strata_*` and `tab_*` values printed in the tables. Share keys come in groups `_k`, `_n`, `_pct`, with Wilson 95% limits `_ci_lo`, `_ci_hi` for chain-level proportions and cluster-bootstrap 95% limits `_cb_lo`, `_cb_hi` (2,000 resamples of the request chains, seed 7); `_p` and `_p_holm` are p-values before and after Holm's correction. Differences are allocation minus execution. Every key must equal the expected value (stored at 4 decimals; p-values at 4 significant digits) exactly; the seeded bootstrap and the permutation null (500 permutations, seed 11), the within-squad and within-family nulls (500 permutations, seeds 12 and 13), the cluster bootstrap (seed 17) and the agent draws of the two-way bootstrap (seed 18) are reproduced exactly.

`cmp_pm4py_*` is pm4py's handover-of-work network (`pm4py.discover_handover_of_work_network`, beta = 0) on the object-centric subset flattened by task with `pm4py.ocel_flattening`: resource = the agent related with `by`, events ordered within a task by time and then by event code; the script asserts that pm4py's pair weights equal the pair counts it derives from the same ordered log.

### Figure and tables

The data figure and tables of the paper are Fig. 2 and the dataset, leaders and robustness tables; Fig. 1 (a schematic with placeholder agents and squads) and the related-work table are not data-derived. To redraw and rebuild them:

```
.venv/bin/python scripts/export_floats.py         # Windows: .venv\Scripts\python scripts\export_floats.py
```

It writes to `output/` (not tracked): `fig_spread_concentration.pdf|png` (Fig. 2: (a) spread of human-started request chains by size stratum, (b) Gini over agents, (c) leaders' share of execution, assignment acts and trigger acts) and `table_dataset.csv|tex`, `table_leaders.csv|tex`, `table_robustness.csv|tex`, the tables in IEEEtran LaTeX as printed. It compares every plotted value (observed means, interval limits and null values of panel (a); Gini values and interval limits of panel (b); leaders' shares, interval limits and the two reference lines at leaders' execution share of panel (c)) and every table cell with the paper's value from `expected_numbers.json` and `expected_figures.json`, prints `PASS|FAIL` lines and a summary line, and exits with status 0 only if nothing fails. The month label of the dataset table is fixed text, as the paper's analysis script writes it, not a data value. The PDF carries no creation date, producer or author. The figure text is set at 8 pt in Times New Roman when it is installed, else in the first installed free serif with the same metrics (Liberation Serif, TeX Gyre Termes, Nimbus Roman); the script prints the family it used.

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
