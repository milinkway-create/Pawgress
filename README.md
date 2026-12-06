# Pawgress

Pawgress is a local-first project planner that turns a goal into a dated plan, helps users manage tasks and focus sessions, and celebrates progress with a customizable dog or cat companion. Generated plans are reviewed before saving. Saved project data lives in SQLite on the computer running the application; sharing the source repository does not share that database.

## Features

- Generate and review AI-assisted plans with milestones, task dependencies, dates, and effort estimates; milestone windows divide the full inclusive project period evenly and the final milestone ends on the selected deadline.
- Manage tasks in a simple list: change status directly in its column, expand a task to edit its name/deadline or delete it, search, and sort by deadline or status.
- Record focus sessions against a selected task. Focus history is separate from task completion.
- Earn one treat for a task's first completion, feed or play with the pet, and upgrade the house or toy ball. Toy and house upgrades cost more at each level. A one-time toy collection purchase adds a plush bone, catnip fish, and paw-print yarn ball together.
- Choose a dog or cat companion; both share focus, feeding, play, and celebration reactions, with earned decorations shown inside the pet scene.
- Ask the project assistant questions grounded in the selected project's saved records.
- Review completion totals, milestones, and recorded focus time; confirm archiving when required work is complete.
- Reopen archived projects as read-only records while preserving project history, focus sessions, conversations, and pet rewards.

## Repository structure

```text
app.py                  Streamlit launcher
pawgress/               Application, task/focus panels, planning, storage, agent, and validation modules
assets/                 Unchanged Pawgress logo, dog/cat artwork, room decor, and styles
data/fixtures/           Synthetic test and schedule fixtures
tests/                  Unit, integration, and Streamlit workflow tests
evaluation/             Deterministic and optional live plan/agent evaluations
README.md               Project overview and usage
DETAILED_EXPLANATION.md  Python module responsibilities, changes, tests, and known issues
requirements.txt        Runtime dependencies
requirements-dev.txt    Test and lint dependencies
pyproject.toml          Pytest and Ruff configuration
```

## Installation and launch

### Prerequisites

Install Python 3.11 or newer, Git, and [Ollama](https://ollama.com/). AI planning and chat require a running Ollama service and a downloaded model; the built-in example plan can be explored without a model call. The model download requires internet access and sufficient local storage and memory.

Clone the repository (GitHub access is required if the repository is private):

```bash
git clone https://github.com/milinkway-create/Pawgress.git
cd Pawgress
```

Create and activate a virtual environment:

```bash
# macOS / Linux
python3 -m venv .venv
source .venv/bin/activate
```

```powershell
# Windows PowerShell
python -m venv .venv
.venv\Scripts\Activate.ps1
```

Install the application dependencies:

```bash
python -m pip install -r requirements.txt
```

Install Ollama, start its service, and download the default model:

```bash
ollama pull qwen3:4b
ollama list
```

Keep Ollama running. Start Pawgress from the repository root:

```bash
streamlit run app.py
```

Open the local URL printed by Streamlit (usually http://localhost:8501). In Workspace preferences, check the Ollama connection and model selection. If the connection fails, confirm Ollama is running and `ollama list` includes `qwen3:4b`. The first model load can take time.

The application stores projects in `data/local/pawgress.sqlite3`, which is excluded from Git. Back up that file separately to preserve saved projects.

### Example use

Create a project named “Portfolio website”, describe the goal as building a portfolio, select a start date and deadline, and choose a pet. Generate a plan, review its milestones and tasks, and explicitly save it. In Timeline & Focus, select a task and record a session; update its status when appropriate. Ask the project assistant about the next task and check its response against the saved project. Generated plans and answers can contain errors, so review them.

## Detailed user guide

See the [Pawgress user guide](Detailed%20instruction/Pawgress_User_Guide.Rmd) for step-by-step instructions for every major feature and a place for the workflow video.

## Application workflow

1. **Welcome / Project Selection:** follow the always-visible getting-started announcement beside the dog and cat artwork, then create a project or open an active or archived project from compact, color-highlighted cards.
2. **Create and review a plan:** select a dog or cat and name it, describe the goal, choose dates and constraints, generate a plan, and review it. A plan is written only after the explicit save confirmation.
3. **Overview:** read the project summary, current progress, milestone, and upcoming work.
4. **Timeline & Focus:** search tasks and sort by due date or status. Change status directly in the task row; expand a task only to edit its name/deadline or delete it. The focus timer and pet share a panel; pause or end the timer and choose task status afterward. A timer ending never completes a task automatically.
5. **Earn pet rewards:** first-time task completion grants one treat. Feed the pet or save treats toward the toy ball (two first-time task completions), cozy bed (all required tasks in one milestone), and upgrades. Reward claims belong to a project and are not duplicated when a task is reopened.
6. **Celebrate completion:** when the last required task is completed, Pawgress shows the named pet, completion percentage, completed-task and milestone counts, and recorded focus time. Skipped tasks do not count as required work.
7. **Archive:** review the celebration and confirm archiving. Archived projects leave the active-project list and become read-only, while their history and rewards remain available from the archived-project list.


## Architecture and project diagrams

The diagrams below describe this repository's **local-first Streamlit + Ollama + SQLite implementation**. They separate model-generated suggestions from validated, saved project state. The evaluation figures distinguish internal manual findings, deterministic regression tests, and historical small-model benchmarks; they are not a single AI accuracy score.

### 1. System architecture

```mermaid
flowchart TD
    U[User] --> UI[Streamlit interface<br/>pawgress/app.py]
    UI --> PL[AI planning<br/>pawgress/planner.py]
    UI --> AG[Project-aware chat<br/>pawgress/agent.py]
    UI --> EX[Task and focus workflows<br/>task_ui.py / focus_ui.py]
    PL --> VC[Schema and scheduling validation<br/>pawgress/validation.py]
    PL <--> MC[Ollama client<br/>pawgress/model_client.py]
    AG <--> MC
    MC <--> LLM[Local Qwen model<br/>Default: qwen3:4b]
    VC --> WS[Workspace and persistence adapter<br/>pawgress/ui_backend.py]
    EX <--> WS
    AG --> CT[Fresh selected-project snapshot<br/>project, tasks, deadlines, focus]
    WS --> CT
    CT --> AG
    WS <--> DB[(Local SQLite<br/>pawgress/db.py)]
    WS --> PET[Pet rewards and growth<br/>Baby → Youth → Grown]
    PET --> UI
```

**Design principle:** the LLM proposes and explains, while the application validates plans, owns task state, and stores durable project history. The chat module supports grounded responses; the UI/backend controls actual writes.

### 2. AI planning and chat workflows

```mermaid
flowchart LR
    subgraph P[AI project planning]
        P1[Goal, dates and constraints] --> P2[Structured planning prompt]
        P2 --> P3[Local Ollama / Qwen inference]
        P3 --> P4[Milestones, tasks and dependencies]
        P4 --> P5{Validate dates,<br/>dependencies and constraints}
        P5 -- Invalid --> P6[Correction or rejection]
        P6 --> P2
        P5 -- Valid --> P7[User review and approval]
        P7 --> P8[(Save in SQLite)]
    end
    subgraph C[Context-aware assistance]
        C1[User asks a question] --> C2[Load latest selected-project snapshot]
        C2 --> C3[Grounded prompt and local model]
        C3 --> C4[Project-specific reply]
    end
    P8 --> C2
    C4 --> C5[User works in task / focus UI]
    C5 --> P8
```

Plan review is **human-in-the-loop**; invalid plans are not silently accepted. Chat can offer advice grounded in the latest saved data, but an answer should not be treated as proof that a database change occurred.

### 3. Evaluation framework

```mermaid
flowchart TD
    E[Pawgress evaluation] --> M[Manual scenario testing<br/>50 initial cases]
    E --> A[Automated regression tests<br/>208 passed + 10 subtests documented]
    E --> B[Model / pipeline evaluations<br/>Synthetic and optional live runs]
    M --> M1[Planning quality, chat accuracy,<br/>feature integration and usability]
    A --> A1[Dates, dependencies, persistence,<br/>focus, rewards and archive behavior]
    B --> B1[Schema acceptance, schedule checks,<br/>grounding and response timing]
    M1 --> R[Diagnose and improve]
    A1 --> R
    B1 --> R
    R --> T[Retest to check for regressions]
```

**Initial internal manual results** (team-provided, 50 cases):

| Classification | Cases | Share |
| --- | ---: | ---: |
| Passed without reported issues | 15 | 30% |
| Issues or concerns identified | 32 | 64% |
| Partial / further validation needed | 3 | 6% |

These are **initial development findings**, not a post-fix pass rate or external user study. The `DETAILED_EXPLANATION.md` records **208 passing regression tests and 10 passing subtests** at its verification checkpoint. These scripted tests establish expected code behavior, not universal LLM factual accuracy.

The historical `evaluation/REPORT.md` includes a small-model baseline comparison: **accepted date-valid plans 0/3** with a plain prompt versus **2/3** with a structured production prompt, schema, and validator. This narrow three-goal comparison used **qwen3:0.6b**, not the default qwen3:4b; the report cautions against generalizing these figures to the default model or to semantic plan quality.

### 4. Iterative debugging and regression loop

```mermaid
flowchart TD
    X[Run representative test case] --> Y[Compare expected and actual behavior]
    Y --> Z{Problem detected?}
    Z -- Yes --> C[Locate cause: prompt / model,<br/>validation / scheduling, or stale state]
    C --> F[Apply targeted fix]
    F --> N[Repeat scenario and run regression tests]
    N --> Y
    Z -- No --> G[Record result and continue testing]
```

Model behavior can vary between runs, so fixing one output is not enough: repeat the scenario and test adjacent workflows. In particular, verify that task status and focus records match the database, that dependencies and deadlines remain valid, and that reopening a completed task cannot award another treat.

### 5. Pet engagement and progress loop

```mermaid
flowchart LR
    O[Overwhelming project goal] --> P[AI breaks work into manageable steps]
    P --> F[User selects a task and focuses]
    F --> C[User marks progress or completes task]
    C --> S[(Persistent project state)]
    S --> R[First completion earns one treat]
    R --> V[Feed / play / unlock room and toys]
    S --> G[Pet visuals reflect growth<br/>Baby → Youth → Grown]
    V --> H[Greater sense of connection and motivation]
    G --> H
    H --> F
```

The pet is designed as a visible companion to progress, not merely a score counter. The model does not award treats directly; application rules keep rewards persistent and prevent repeat claims for the same task.

### 6. Semester journey and future directions

```mermaid
flowchart LR
    I[Initial idea<br/>AI planner + virtual pet] --> D[Implementation<br/>planning, tasks and focus]
    D --> E[Evaluation<br/>manual tests and automated checks]
    E --> FE[Final rehearsal feedback]
    FE --> IMP[Refine chat usability,<br/>pet stages and emotional engagement]
    IMP --> NEXT[Further reliability and usability polish]
    NEXT -. Future concept .-> DP[Interactive desktop pet<br/>quick AI chat and reminders]
    NEXT -. Future concept .-> COL[Accounts and collaboration<br/>multi-user data and synchronization]
```

**Product vision:** make it easier to start an overwhelming project, more rewarding to continue, and more meaningful to finish. Desktop integration and collaborative accounts are **proposed future directions**, not claims about current functionality.

## Tests and lint

```bash
python -m pytest -q
ruff check app.py pawgress tests evaluation
ruff format --check app.py pawgress tests evaluation
python -m compileall -q app.py pawgress evaluation
```
