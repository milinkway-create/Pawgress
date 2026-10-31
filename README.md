# Pawgress

Pawgress is a project management companion that turns a goal into a reviewed plan, keeps the next task clear, and gives progress a small, visible home. The task-first Streamlit workspace combines saved tasks, a timeline, focus sessions, a project chatbox, and a dog companion in a white and mist-blue interface.

The application uses the team's real `planner.py`, `db.py`, `progress.py`, and read-only project agent. Plans, task changes, focus records, chat, preferences, and earned companion items persist in local SQLite.

**Project flow:** Enter a goal and deadline → generate and review an AI plan → save it → work with the pet during a focus session → update tasks and check progress. The app assigns database IDs when records are saved; users do not enter IDs.

**Qi's contribution:** [`app.py`](app.py) implements the user-facing Streamlit journey; [`assets/`](assets/README.md) supplies the three pet states and product visuals. See the [Chinese handoff and run guide](docs/setup.md) for these two deliverables and their acceptance checks.

## Week 9 demo revision

See [the changelog](CHANGELOG.md), [rubric and technical walkthrough](docs/week9-demo.md), and [preliminary evaluation](evaluation/REPORT.md). Run `python -m evaluation.run` for deterministic rule checks, or `python -m evaluation.run --live --model qwen3:4b` for the model baseline comparison. Offline examples and scripted tests are not live AI evidence.

## Professor review: run the live app

Pawgress runs **locally on the reviewer's computer**. The GitHub repository contains the code, not a hosted app or a shared project database. The Streamlit page is available at `http://localhost:8501` only while the app is running. Python 3.11 or newer is required.

### 1. Clone, install, and open the app

On macOS or Linux, open a terminal and run:

```bash
git clone https://github.com/milinkway-create/Pawgress.git
cd Pawgress
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m streamlit run app.py
```

Leave this terminal open. Open the URL printed by Streamlit (normally `http://localhost:8501`) in a browser. To stop the app, press **Control+C** in its terminal. If already cloned, first `cd` into the existing repository folder, then run the commands beginning with `python3 -m venv .venv`; create `.venv` only if it does not already exist.

If the repository is private, the professor needs access to it before cloning. For this revision before merge, switch to `codex/week9-demo` after cloning. After merge, use `main`. The app requires the whole repository, including `ui_backend.py` and `assets/`.

On Windows, create the environment with `py -3.11 -m venv .venv`, then activate it with `.venv\Scripts\Activate.ps1` in PowerShell. The remaining `python -m ...` commands are the same.

On macOS/Linux, `sh scripts/start.sh` is an alternative to the final Streamlit command after installation. It uses `.venv/bin/python` when present and accepts Streamlit arguments, for example `sh scripts/start.sh --server.port 8502`.

### 2. Review the working interface without Ollama (optional)

Choose **Explore with an example**. Review the clearly labelled example milestones and tasks, then choose **Save plan**. This path makes no model request. Reviewing a draft does not create a database project; saving explicitly does. The saved project keeps its example label after a restart.

After saving, you can update tasks, view the timeline, start/end focus sessions, and unlock companion items. AI planning and AI chat require Ollama; the offline example is not presented as an AI-generated result.

### 3. Enable and verify live AI planning and chat

Install [Ollama](https://ollama.com/download) on the same computer running Streamlit and open it. In a **second terminal**, download and check the team's default local model:

```bash
ollama pull qwen3:4b
ollama list
```

If Ollama is not already serving, start it in its own terminal and leave it running. Do not start a second server when the Ollama app is already using the port:

```bash
ollama serve
```

On macOS/Linux, `sh scripts/start_model.sh` can start an installed Ollama or this development checkout’s ignored portable runtime. Model files are never included in the repository.

Keep the server running and start Pawgress. In **Settings → Check model connection**, confirm the selected model is available. The default address is `http://127.0.0.1:11434`. This local setup needs no API key. See the [official Ollama quickstart](https://docs.ollama.com/quickstart) for installation details.

AI-generated milestone and task dates can be edited before **Save plan**. Invalid date relationships are rejected before a plan can be saved.

### 4. Reproduce the main result and inspect the code

1. In the browser, enter a name, goal, and future deadline. Choose **Generate plan** to see an actual model response. The app sends the goal/deadline through [`planner.py`](planner.py) and checks the returned dates.
2. Review the draft milestones and tasks, then choose **Save plan**. The approved records are written through [`db.py`](db.py) to local SQLite.
3. Open the saved project and mark one task **Blocked**. The progress panel uses [`progress.py`](progress.py) to show **at risk** with a reason. Ask the chat agent, “Am I on track?” and expand its tool activity to see its read-only schedule check against saved data.
4. Start and end a focus session. The dog changes state; the session records time but does not mark the task complete. Stop and restart Streamlit to confirm the saved project and task status are still there.

From the repository root with `.venv` active, the professor can also run these code-level checks:

```bash
python -m pytest tests/test_planner.py -v
python -m pytest tests/test_ui_backend.py -v
```

The planner tests use controlled responses, while the backend tests check saving and reading project data. The browser's **Generate plan** and chat steps above demonstrate the real local model. Offline tests do not by themselves prove a live AI response.

## Agent and focus behavior

Ending a focus session records effort. **It does not complete the task.** Completing a task is a separate explicit action. The task controls are **To do**, **In progress**, **Blocked**, and **Complete**.

The chat agent requests one read-only schedule tool, reads current database facts and the team's progress assessment, and then explains them. Its activity record can be expanded in the chatbox. Chat does not apply date changes, complete tasks, or automatically replan a project. Failed model/tool calls show an error and can be retried; there is no fallback pretending to be a live model.

## The companion

The current release includes one dog with three focus states. Completed tasks earn treats; two first-time task completions unlock a ball. A completed milestone unlocks a cozy bed and advances the exterior home through its available construction stages. Items already earned remain available if a task is reopened, and completing that task again does not award it twice.

Switch between the inside room and outside home in **My companion**. Names, response style, focus target, time zone, and reduced motion can be changed in **Settings**. More pet species are a future product option.

## Data and configuration

The default database is `data/local/pawgress.sqlite3`. It is created automatically and ignored by Git. **GitHub shares the code, not each teammate's local projects.** Different computers start with different local databases; this release has no account or cloud synchronization layer.

Settings can be changed in the app. These environment variables override the corresponding connection settings:

| Variable | Default | Purpose |
| --- | --- | --- |
| `PAWGRESS_DB_PATH` | `data/local/pawgress.sqlite3` under this repository | Database file; use an absolute path for an external data volume. |
| `OLLAMA_HOST` | `http://127.0.0.1:11434` | Model server reachable from the machine running Streamlit. |
| `PAWGRESS_MODEL` | `qwen3:4b` | Installed model used for planning and project chat. |
| `PAWGRESS_TIMEZONE` | `America/Los_Angeles` | IANA time zone for calendar checks and displayed session times. |

Plans and task/focus records use the existing team tables. `ui_backend.py` adds one namespaced key/value table, `pawgress_ui_state`, for UI preferences, chat, rewards, active timers, and save receipts. It does not alter the team tables. See [Qi's integration notes](docs/integration.md) for the exact contracts.

### Runtime data format

| Record | Fields to inspect | Relationship |
| --- | --- | --- |
| Project | `id`, `goal`, `deadline` | One project has many milestones and tasks. |
| Milestone | `id`, `project_id`, `title`, `due_date` | `project_id` refers to a project. |
| Task | `id`, `project_id`, `milestone_id`, `title`, `due_date`, `status`, `completed_at` | `milestone_id` refers to a milestone. |
| Focus session | `id`, `project_id`, `task_id`, `started_at`, `ended_at`, `duration_seconds` | `task_id` refers to a task. |
| Progress result | `status`, `reason`, `as_of`, `total_tasks`, `completed_tasks`, `percent_complete` | Calculated from the project's saved tasks when requested; not a separate SQLite table. |

SQLite assigns IDs when rows are saved. Project, milestone, and task dates use `YYYY-MM-DD`; a task is due no later than its milestone, and a milestone no later than the project deadline. Task statuses are `not_started`, `in_progress`, `blocked`, and `done`. Progress statuses are `on_track`, `at_risk`, `behind`, and `insufficient_data` when no tasks have been saved. These are transparent date/task rules, not a trained risk predictor. `schemas.py` documents typed SQLite row contracts. Focus records store UTC start/end times and duration in seconds.

Do not commit personal database files, `.env`, `.streamlit/secrets.toml`, or downloaded model/runtime files. Artwork is included in `assets/`; no image-generation service is called while the app runs. See [asset provenance and state mapping](assets/README.md).

## Tests

Install the development requirements, then run the application/backend tests from the repository root:

```bash
python -m pip install -r requirements-dev.txt
python -m pytest tests -q
```

Yuri's independent agent tests run from its directory:

```bash
cd agent_demo
python -m unittest discover -s tests -v
```

A GitHub Actions workflow runs the offline checks on Python 3.11 and 3.12 after the branch is pushed. Local verification results are recorded in [docs/verification.md](docs/verification.md).

Offline tests use controlled model responses and real temporary SQLite files where appropriate. They verify application behavior and the tool protocol; they do not measure live model accuracy. For a real-model check, start Ollama and complete the Generate → Review → Save → task update → chat journey in the application.

## Sharing and deployment

Teammates can clone the same branch, install the requirements, and follow the local setup above. Keep the application and its dependencies together; copying only `app.py` omits its integration code, static assets, and shared modules.

GitHub Codespaces is a separate computer: `127.0.0.1` there means the Codespace, not your laptop. Run Ollama in that environment if its resources support the model, or configure a model endpoint the Codespace can reach. The example path can be reviewed without a model server.

A hosted Streamlit process has the same network constraint. Publishing the repository to [Streamlit Community Cloud](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app) does not make your laptop's local Ollama reachable. An online AI deployment needs a reachable model service, and durable project storage needs a persistent volume or a separately integrated database. This repository currently provides the local SQLite implementation, not a managed cloud persistence or multi-user account service. No hosting deployment is implied by adding these files to GitHub.

For a supervised same-network demonstration, the presenter can run Streamlit on their computer with `--server.address 0.0.0.0`; the app and Ollama still run on that computer. Anyone using that instance shares its workspace because this release has no sign-in separation.

## Modules

| File | Responsibility |
| --- | --- |
| `app.py` | Qi: goal entry, plan review/save, task-first workspace, timeline, focus controls, chatbox, companion and settings. |
| `assets/` | Qi: three pet states, room/home/item artwork, theme, and asset provenance. |
| `ui_backend.py` | Qi: thin UI adapter, persistence for UI state, reward claims, focus lifecycle, and agent snapshot mapping. |
| `planner.py` | Team planning module: Ollama structured output and plan validation. |
| `db.py` | Team storage module: SQLite projects, milestones, tasks and focus sessions. |
| `progress.py` | Team assessment module: transparent date/task rules and supporting reasons. |
| `agent_demo/agent.py` | Yuri: model-requested read-only schedule check and explanation. |
| `schemas.py` | Original shared object definitions; current integration differences are recorded in the integration notes. |
| `data/fixtures/`, `tests/` | Synthetic project examples and offline behavior checks. |

Qi's integration was prepared against team main **`1123821`**. The planner, database, progress rules, schemas, and agent implementation remain owned by their original modules.
