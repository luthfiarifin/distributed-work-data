# Data model

How the files in `data/` fit together. Back to the [README](../README.md); every column is described in [DATA_DICTIONARY.md](../DATA_DICTIONARY.md).

## Relational tables

`runs.csv` is the hub: each run is executed by one agent, usually works on one task (empty for runs without a task, mostly chats), may carry a squad, and points to the run it traces back to (`parent_run`) or re-executes (`rerun_of`). A request chain is not a table of its own: it is the set of runs that share one root through `parent_run`.

```mermaid
erDiagram
  SQUADS ||--o{ SQUAD_MEMBERS : "has"
  AGENTS ||--o{ SQUAD_MEMBERS : "joins"
  AGENTS ||--o| SQUADS : "leads"
  SQUADS |o--o{ AGENTS : "primary squad of"
  AGENTS ||--o{ RUNS : "executes"
  TASKS |o--o{ RUNS : "worked on by"
  SQUADS |o--o{ RUNS : "squad of"
  RUNS |o--o{ RUNS : "parent_run, rerun_of"
  RUNS |o--o{ TASKS : "creates"
  TASKS ||--o{ ASSIGNMENTS : "concerns"
  TASKS ||--o{ HANDOVERS : "on"
  RUNS ||--o| HANDOVERS : "from_run, to_run"
  AGENTS {
    string agent_code PK
    bool is_squad_leader
    string primary_squad FK
  }
  SQUADS {
    string squad_code PK
    string display_label
    string function_family
    string leader_agent FK
    bool archived
  }
  SQUAD_MEMBERS {
    string squad_code FK
    string agent_code FK
    float joined_h
  }
  TASKS {
    string task_code PK
    float created_h
    string creating_run FK
    string initial_assignee_kind
  }
  RUNS {
    string run_code PK
    float created_h
    float started_h
    float completed_h
    string agent_code FK
    string task_code FK
    string squad_code FK
    string squad_source
    bool leader_role
    string parent_run FK
    string parent_link
    string rerun_of FK
    string trigger_actor_kind
    string trigger_actor "agent code, HUMAN or SYSTEM"
    string trigger_kind
  }
  ASSIGNMENTS {
    string kind
    float ts_h
    string from_kind
    string from_code "agent code or HUMAN"
    string to_kind
    string to_code "agent code, squad code or HUMAN"
    string task_code FK
  }
  HANDOVERS {
    string task_code FK
    string from_run FK
    string to_run FK
  }
  HUMAN_POOL {
    string actor_code PK "HUMAN"
    int members
  }
```

| Table | Rows | One row per |
|---|---:|---|
| `agents.csv` | 136 | configured agent (test and archived agents included) |
| `squads.csv` | 19 | configured squad (one archived) |
| `squad_members.csv` | 130 | agent membership of a squad |
| `tasks.csv` | 3,181 | task created in the window |
| `runs.csv` | 15,493 | agent run enqueued in the window |
| `assignments.csv` | 15,932 | assignment act in the window |
| `handovers.csv` | 8,754 | handover of work in the window |
| `human_pool.csv` | 1 | the pooled actor `HUMAN` |

Row counts are rows of the files, not the populations the paper reports: the paper counts started runs (15,227), human-started request chains (2,190) and agents with a started run (128).

**Mixed-kind columns.** Three columns hold codes of more than one kind, so they are not plain foreign keys; the `*_kind` column next to each says which table to read:

- `runs.trigger_actor`: an agent code, `HUMAN` or `SYSTEM` (`trigger_actor_kind`).
- `assignments.from_code`: an agent code or `HUMAN` (`from_kind`).
- `assignments.to_code`: an agent code, a squad code or `HUMAN` (`to_kind`).

`human_pool.csv` is reached only through these columns.

## Object-centric subset (`data/ocel/`)

An OCEL 2.0 subset with five object types and four event activities. Objects are linked to each other in `o2o.csv`; events are linked to objects in `e2o.csv`.

```mermaid
flowchart TB
  subgraph Objects["Objects: objects.csv, o2o.csv"]
    direction LR
    Q["request<br/>Q#####"]
    R["run<br/>R#####"]
    T["task<br/>T####"]
    A["agent<br/>A###"]
    S["squad<br/>S##"]
    R -->|belongs to request| Q
    R -->|executes| T
    T -->|created by run| R
    A -->|member of| S
  end
  E["event E######: events.csv, e2o.csv<br/>run enqueued, run started, run ended, task activity"]
  E -->|of| R
  E -->|on| T
  E -->|by| A
```

| File | Rows | Content |
|---|---:|---|
| `objects.csv` | 21,066 | 2,238 requests, 15,493 runs, 3,181 tasks, 136 agents, 18 squads |
| `o2o.csv` | 33,474 | 15,493 `belongs to request`, 14,722 `executes`, 3,131 `created by run`, 128 `member of` |
| `events.csv` | 97,648 | 15,227 `run started`, 14,722 `run enqueued`, 14,722 `run ended`, 52,977 `task activity` |
| `e2o.csv` | 239,216 | 97,648 `by`, 44,671 `of`, 96,897 `on` |

- **Requests** carry `root_trigger_kind` (who triggered the root run: `human`, `agent` or `system`); the paper's RQ1 uses the human-started ones.
- **`member of`** links each agent to its primary squad only, so one squad that is no agent's primary squad has no object here.
- **Events** are every run-started event (one per started run, which RQ1 reads) and every event an agent performed on a task (which the pm4py comparator reads). Each is linked to the agent that performed it (`by`), its run (`of`, run events only) and the tasks it concerns (`on`). Human-performed events are not included.
- The pm4py comparator flattens this subset by task and uses the agent (`by`) as the resource; see [docs/reproduce.md](reproduce.md).
