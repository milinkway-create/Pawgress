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

Use Python 3.11 or newer. From the repository root:

```bash
python -m venv .venv
source .venv/bin/activate       # Windows: .venv\Scripts\activate
python -m pip install -r requirements-dev.txt
streamlit run app.py
```

Pawgress uses a local Ollama model for AI planning and chat. Install and start Ollama, then choose the model and connection in Workspace preferences. The project can also be explored with the built-in example plan without a model call. The application creates its SQLite database at `data/local/pawgress.sqlite3`; keep that file backed up if you need to preserve local projects. It is intentionally excluded from Git.

## Application workflow

1. **Welcome / Project Selection:** follow the always-visible getting-started announcement beside the dog and cat artwork, then create a project or open an active or archived project from compact, color-highlighted cards.
2. **Create and review a plan:** select a dog or cat and name it, describe the goal, choose dates and constraints, generate a plan, and review it. A plan is written only after the explicit save confirmation.
3. **Overview:** read the project summary, current progress, milestone, and upcoming work.
4. **Timeline & Focus:** search tasks and sort by due date or status. Change status directly in the task row; expand a task only to edit its name/deadline or delete it. The focus timer and pet share a panel; pause or end the timer and choose task status afterward. A timer ending never completes a task automatically.
5. **Earn pet rewards:** first-time task completion grants one treat. Feed the pet or save treats toward the toy ball (two first-time task completions), cozy bed (all required tasks in one milestone), and upgrades. Reward claims belong to a project and are not duplicated when a task is reopened.
6. **Celebrate completion:** when the last required task is completed, Pawgress shows the named pet, completion percentage, completed-task and milestone counts, and recorded focus time. Skipped tasks do not count as required work.
7. **Archive:** review the celebration and confirm archiving. Archived projects leave the active-project list and become read-only, while their history and rewards remain available from the archived-project list.

## Tests and lint

```bash
python -m pytest -q
ruff check app.py pawgress tests evaluation
ruff format --check app.py pawgress tests evaluation
python -m compileall -q app.py pawgress evaluation
```
