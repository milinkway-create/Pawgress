# Pawgress

Pawgress is a project management companion that turns a goal into a reviewed plan, keeps the next task clear, and gives progress a small, visible home. The task-first Streamlit workspace combines saved tasks, a timeline, focus sessions, a project chatbox, and a dog companion in a white and mist-blue interface.

The application uses the team's real `planner.py`, `db.py`, `progress.py`, and read-only project agent. Plans, task changes, focus records, chat, preferences, and earned companion items persist in local SQLite.

**Qi's contribution:** [`app.py`](app.py) implements the user-facing Streamlit journey; [`assets/`](assets/README.md) supplies the three pet states and product visuals. See the [Chinese handoff and run guide](docs/QI_DELIVERY.md) for these two deliverables and their acceptance checks.

## Run on your computer

Use **Python 3.11 or newer**. While Qi's contribution is under review, clone its branch explicitly; the default `main` does not contain these new screens until the pull request is merged:

```bash
git clone --branch qi/streamlit-app-assets --single-branch https://github.com/milinkway64/Pawgress.git
cd Pawgress
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Already have the repository? Run `git fetch origin` and `git switch qi/streamlit-app-assets` before installing requirements. Once merged, the same application can be run from the updated `main` branch.

On Windows, create the environment with `py -3.11 -m venv .venv`, then activate it with `.venv\Scripts\Activate.ps1` in PowerShell. The remaining `python -m ...` commands are the same.

Open the local URL printed by Streamlit, usually `http://localhost:8501`. On macOS/Linux, `sh scripts/start.sh` is also available after installing the dependencies. It starts the app using `.venv/bin/python` when present and accepts Streamlit arguments, for example `sh scripts/start.sh --server.port 8502`.

### Try the interface without a model

Choose **Explore with an example**. Review the clearly labelled example milestones and tasks, then choose **Save plan**. This path makes no model request. Reviewing a draft does not create a database project; saving explicitly does. The saved project keeps its example label after a restart.

After saving, you can update tasks, view the timeline, start/end focus sessions, and unlock companion items. AI planning and AI chat require Ollama; the offline example is not presented as an AI-generated result.

### Enable AI planning and chat

Install [Ollama](https://ollama.com/download), open it, and download the team's default local model:

```bash
ollama pull qwen3:4b
```

If the Ollama server is not already running, start it in another terminal:

```bash
ollama serve
```

On macOS/Linux, `sh scripts/start_model.sh` can start an installed Ollama or this development checkout’s ignored portable runtime. Model files are never included in the repository.

Keep the server running and start Pawgress. In **Settings → Check model connection**, confirm the selected model is available. The default address is `http://127.0.0.1:11434`. This local setup needs no API key. See the [official Ollama quickstart](https://docs.ollama.com/quickstart) for installation details.

For your own project, enter a name, goal, and target date, then choose **Generate plan**. Review and edit the suggested milestone/task dates before choosing **Save plan**. Invalid date relationships are rejected before a plan can be saved.

## What to click through

1. Enter a goal and deadline; generate an AI plan, or explicitly choose the example.
2. Review the milestones and tasks; save only after approval.
3. Open the saved project and timeline. These views read database records.
4. Update a task using **To do**, **In progress**, **Blocked**, or **Complete**.
5. Select an unfinished task, start a focus session, and end it. The pet changes from idle to focusing to session finished; the elapsed time is recorded.
6. Read the progress assessment and ask the project agent about progress, risks, or the next step.
7. Stop and restart Streamlit to confirm that the saved plan, task state, focus records, and companion rewards remain available.

Ending a focus session records effort. **It does not complete the task.** Completing a task is a separate explicit action.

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

Plans and task/focus records use the existing team tables. `ui_backend.py` adds one namespaced key/value table, `pawgress_ui_state`, for UI preferences, chat, rewards, active timers, and save receipts. It does not alter the team tables. See [Qi's integration notes](docs/qi-integration.md) for the exact contracts.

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

Qi's integration was prepared against team main **`1123821`**. The planner, database, progress rules, schemas, and agent implementation remain owned by their original modules.
