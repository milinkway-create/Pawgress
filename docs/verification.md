> For the Week 9 revision, current checks, new live measurements and limitations are in [evaluation/REPORT.md](../evaluation/REPORT.md) and [week9-demo.md](week9-demo.md). The October 16 evidence and earlier test counts below are historical, not a fresh certification of this revision.

# Application verification

Verified on **October 15, 2026 (America/Los_Angeles)**, against team main `1123821`.
The implementation uses the original team planner, database, progress and read-only agent modules.

## Automated checks run locally

- `python -m pytest tests -q`: **21 passed** on Python 3.12.14. Includes the team's 3 planner tests, 10 real temporary-SQLite backend lifecycle tests and 8 application/adapter tests.
- From `agent_demo`, `python -m unittest discover -s tests -v`: **14 passed**.
- Application tests cover explicit plan approval, invalid-date rejection, database-backed timeline, task status changes, three pet states, real elapsed focus recording, restart recovery, duplicate-save/end protection, model outage, chat retry and project isolation. Injected model clients are deterministic test doubles, not live AI results.
- Source modules `db.py`, `planner.py`, `progress.py`, `schemas.py` and `agent_demo/` are unchanged from the reviewed main branch.

GitHub Actions passed on Python 3.11 and 3.12 for the delivered application: [PR #6 checks](https://github.com/milinkway-create/Pawgress/actions/runs/38835135003). PR #6 was subsequently merged into `main` at `2fe81c7`. A clean clone at `0df96c7`, with an isolated Python 3.12 environment, also passed all 21 application tests and 14 Agent tests and reopened a saved plan from temporary SQLite.

## Real local model checks

Ollama 0.40.5, `qwen3:4b` Q4_K_M, Apple M4 Metal. Downloaded runtime and models are ignored and excluded from the delivery package.

1. The final `PlanningClient` called the team's `generate_plan`, generated three goal-specific milestones and six tasks, passed date validation, saved through the team DB and read the result back. This direct check took **18.133 seconds**.
2. The original read-only agent requested `check_schedule` against an actual SQLite-backed project. Its tool result reported `team_database` and `at_risk`; the explanation correctly identified a blocked task. The full database snapshot was unchanged after the query. This check took **52.08 seconds**.
3. A real browser entered a different portfolio-website goal, clicked Generate, reviewed the generated plan and saved it, then saw the database-backed workspace. Generation took **23.62 seconds**. The browser then received the real agent's progress answer and visible tool evidence in **61.03 seconds**.

Committed machine-readable evidence: [live-model-verification.json](live-model-verification.json). Additional browser results and screenshots remain local review artifacts under the ignored `qa/` directory.

These are a few synthetic demonstration goals and queries, not a model accuracy or reliability benchmark. Users still review the AI plan before it is saved. The initial checks exposed a long-thinking timeout, generic task titles and an invalid time string in a date field. The final UI client disables planning thinking, requests concrete deliverables and constrains date syntax in a copy of the schema; the original team validator still rejects invalid dates before saving.

## Real browser and visual checks

Chrome on macOS, desktop 1440×1000 and mobile 390×844:

- Native Goal form → plan review → approval → save → saved project/timeline.
- Real Start/End focus controls change the pet between idle/focusing/session finished; the end action records a session without completing the task.
- Companion room and home views remain available alongside the task-first workspace.
- No Streamlit exceptions during the successful browser journeys.
- At mobile width, document scroll width remained 390 pixels; the sidebar uses Streamlit's expand/collapse control.

Visual screenshots are local review artifacts under `qa/screenshots/`, intentionally ignored by Git. Source PNGs and optimized transparent WebP files are included in `assets/`.

## Remaining boundaries

The source has been published to the team repository and merged through PR #6. No hosted deployment has been performed. The app is a local workspace with SQLite, not an account-separated cloud service. The project agent only reads schedules; it does not execute date changes or replan writes. Long-term model memory is not implemented. Live AI latency and response quality vary with hardware and inputs.
