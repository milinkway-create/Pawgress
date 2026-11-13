# Pawgress

Pawgress is a local AI project companion. Turn a goal into a reviewed plan, work through tasks with a focus timer, and build a home with a dog or cat.

## Run

Python 3.11+ is required. From the repository root:

```bash
python -m pip install -r requirements.txt
ollama pull qwen3:4b
# Start the Ollama application, or run ollama serve if it is not already running.
python -m streamlit run app.py
```

Open the Streamlit URL. In Project Settings → Workspace preferences and model connection, check the connection and optionally preload the model. For installation and environment variables, see [setup](docs/setup.md). Merging a PR does not update an already-running copy: update your checkout and restart Streamlit.

## Workflow

1. **Welcome:** Create New Project, Active Projects, or Archived Projects.
2. **Create:** enter a goal, start/deadline and milestone detail; choose a dog/cat and a custom or curated random name. Generate, review, and explicitly approve the plan. The labelled example remains available without AI.
3. **Overview:** read-only progress, current milestone, recent updates, upcoming/overdue tasks and focus history.
4. **Timeline & Focus:** start/pause/resume/end a task timer; explicitly choose whether to update its status afterward. Filter/sort tasks, confirm bulk changes, or complete all tasks in a milestone.
5. **Pet's House:** first-time task completion earns one treat point. Feed or purchase toy, house and decoration upgrades. Achievements and purchases persist per project.
6. **Project Settings:** edit project details, add/edit/move/delete tasks and milestones, or preview an AI date-replanning proposal before applying it.
7. **Completion:** view the pet celebration, task/milestone totals, recorded focus time and completion dates; explicitly archive the project. Archived projects preserve records and are read-only in the interface.

The side assistant remains available in all four sections. On narrow screens it stacks below the main content in an expandable panel. Archived conversations can be read but not extended.

## Scheduling and data

The model chooses milestone count, tasks and unequal or justified overlapping day ranges. Python converts day numbers to calendar dates and validates consistency; it never equalizes durations or invents a fallback schedule. Inclusive calendar days are used. Milestone detail: Auto, Low (3–5), Medium (5–9), High (10+), As many as useful. More detail can take longer.

SQLite remains the single source for projects, milestones, tasks and focus sessions. Project pets, archive state, rewards, priorities and paused timers use the existing `pawgress_ui_state` metadata table. Existing records are preserved, and legacy projects receive a saved dog companion from their existing preferences. No reset or database replacement is required.

Chat receives fresh tasks, milestones and recorded focus sessions. It is read-only and displays validated final answers. Supplying correct context does not guarantee model accuracy; repeated-history answers receive one history-free retry. The final-output filter does not prove factual correctness.

## Test

```bash
python -m pip install -r requirements-dev.txt
python -m ruff check .
python -m ruff format --check .
python -m pytest tests -q
# Optional live-model evaluation (historical agent/tool cases are a separate mode):
python -m evaluation.run --live --model qwen3:4b
```

Tests cover migration/persistence, actual SQLite transactions, pause accounting, post-focus updates, record editing, bulk isolation, archive guards, pet rewards and Streamlit journeys. Model calls in automated UI tests are explicitly stubbed. They are not live-model accuracy or latency benchmarks. Earlier measurements remain labelled in [evaluation/REPORT.md](evaluation/REPORT.md).

## Architecture and limits

- `app.py`: views and interaction; `ui_backend.py`: workspace lifecycle, rewards, timers and persistence orchestration.
- `planner.py` / `agent.py`: AI scheduling, date-replanning and read-only chat.
- `db.py` / `progress.py`: canonical SQLite records and deterministic progress rules.
- `model_client.py`: shared Ollama transport; `validation.py` / `schemas.py`: common rules and record types.
- [Detailed explanation](DETAILED_EXPLANATION.md): workflow rules, safe editing and acceptance checks.

This is a trusted local workspace, with no authentication, user assignment, public hosting, collaborative conflict resolution or cross-device sync. A remote deployment needs a server-accessible model endpoint and durable storage. Task dependencies, budget feasibility and user availability are not fully enforced by scheduling validators. AI replanning changes dates only and requires review. Pet animations are lightweight state changes/CSS; cat artwork is an inline vector illustration, not a new generative image asset.

Original contributions remain credited: Minyun Wang — storage and progress; Qi — UI, adapter and visuals; Yuri — schedule agent; team — planning.
