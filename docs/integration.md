# Module connections and contracts

The runtime has one path from UI to persistence and one Ollama transport. There is no parallel project store or duplicate progress calculator.

| Caller | Calls | Purpose |
| --- | --- | --- |
| `app.py` | `planner.generate_plan` | Produce a reviewable model draft |
| `app.py` | `Workspace` in `ui_backend.py` | Save approved plans; update tasks, focus, rewards and chat |
| `planner.py` and `agent.py` | `model_client.OllamaClient` | Shared host, transport and error handling |
| `planner.py`, `db.py`, `progress.py`, `agent.py` | `validation.py` | Common date/text/plan/timestamp rules |
| `Workspace` | `PawgressDB` and `assess_progress` | Read/write authoritative rows; calculate one progress result |
| `agent.ask_project_agent` | Injected `Workspace.schedule_reader` | Model-requested read-only access to fresh selected-project facts |

`app.py` contains views and navigation; model protocol, business validation and persistence remain outside it. The view file is intentionally kept together for this small Streamlit prototype; splitting every panel into a new file would add navigation overhead without removing duplicated behavior.

## Shared data contract

`schemas.py` defines SQLite row types and the canonical task states: `not_started`, `in_progress`, `blocked`, `done`. The agent and synthetic fixtures use these same states; there is no `done`/`completed` translation. Integer database IDs become strings only at the tool boundary.

- Project: `id`, `goal`, `deadline`, nullable `start_date`, `created_at`.
- Milestone: `id`, `project_id`, `title`, `due_date`, nullable `start_date` and `rationale`, `position`.
- Task: project/milestone IDs, title/date/status, position, optional `estimated_minutes`, optional `completed_at`.
- Focus session: project/task IDs, UTC `started_at`, UTC `ended_at`, positive `duration_seconds`.
- Generated plan: `{"milestones": [{"title", "start_date", "due_date", "rationale", "tasks": [{"title", "due_date"}]}]}`.

Validation happens at model and persistence boundaries using the **same implementation**, rather than trusting one caller. Model completion claims reset to `not_started`; direct database creation rejects non-new states. Estimates are preserved. Dates use canonical YYYY-MM-DD; project start ≤ milestone start ≤ task due ≤ milestone due ≤ project deadline. Older records without phase start dates keep their original deadline-only validation. DB creation disallows past dates unless explicitly loading historical fixtures.

## User-selected milestone detail

`planner.MILESTONE_LEVELS` is the shared UI/prompt/schema configuration: Auto (AI chooses), Low (3–5), Medium (5–9), High (at least 10), and As many as useful (largest meaningful breakdown, no arbitrary count ceiling). Low/Medium overlap at five intentionally. These are user-selected count constraints, not a programmed time allocation.

The selected preference is passed to the model and JSON array bounds; generated counts are checked before review. A mismatch can be corrected by the model. Python never pads, duplicates or deletes phases to meet a range. The maximum-useful choice is bounded by model capacity and distinct useful work, rather than an unlimited-output promise.

Response budgets are 1,536 tokens for Auto/Low, 3,072 for Medium, 6,144 for High and 8,192 for maximum-useful. The UI explains that more detail may take longer. The preference travels through the draft and saved-project metadata; missing legacy metadata defaults to Auto. Default receipt fingerprints remain compatible.

## AI-selected scheduling

The transport requests compact `start_day`, `end_day`, task `day` and one short `why` sentence. These are model-selected inclusive offsets inside the user window; Python maps them exactly to dates without redistributing time. The wire schema constrains day numbers to the provided period, not stage counts. Stored/reviewed records still use calendar dates and timing rationale; existing calendar-form clients stay compatible.

The user supplies the goal and project start/deadline. The model chooses how many milestones/tasks are useful and each phase's date range and timing rationale. There is no preferred three-stage count, equal-day split or programmed allocation formula. Independent phases may overlap; the rationale should explain why. A displayed duration is only inclusive date arithmetic on the AI's choices, not a Python scheduling decision. For example, four phases totalling 11 phase-days can fit a 10-day window with a justified one-day overlap.

Generation requires explicit ranges and explanations. If parsing/consistency validation fails, the actual failed output and error are sent back to the model for one correction. Python never clamps or redistributes dates. Persistent invalid output is rejected without saving. Model calls use a 180-second socket timeout in the app; this is not a strict total wall-clock deadline. One correction can mean two generation calls. Loading is separate and the model is kept resident for 15 minutes. Planning disables separate thinking output, uses compact JSON, uses a detail-dependent response budget (1,536 tokens for the default Auto option), streams real progress, and does not resend a whole failed plan during correction. A cut-off stream is rejected; no partial draft is saved. The single-call baseline evaluator disables correction retries to keep the comparison budget explicit.

SQLite adds nullable project/phase start dates and phase rationale columns on opening an older database. Rows, IDs and receipts are preserved; missing historical dates/reasons stay null. The migration is idempotent. New ranges/reasons survive draft approval and reopening the workspace.

## Transactions and UI metadata

The four authoritative tables are `projects`, `milestones`, `tasks` and `focus_sessions`. `pawgress_ui_state` holds namespaced JSON metadata: settings, project title/source, chat, companion reward claims, active timer, finished-timer receipts and saved-draft receipts.

A `Workspace` write owns `BEGIN IMMEDIATE` and the final commit. Nested DB methods use savepoints, so project+receipt, task+reward and focus+receipt commit together or roll back together. SQLite serializes writers across processes. Each action opens/closes its connection; no Streamlit thread-bound connection is cached.

Focus uses real elapsed time, survives refresh, and remains active if the session is under one second. Repeated saves/end requests return their receipt rather than duplicating records. Recovery of older partially committed focus rows is retained for existing workspaces; it is not a second recording path.

First completion earns a treat; two unique task claims unlock a ball; completed milestones unlock a bed/home stages. Reopening tasks does not revoke earned items or let users earn the same task reward twice. These deterministic rewards do not change progress calculations.

## Read-only chat

The model gets up to 12 recent selected-project user/assistant messages, each capped at 4,000 characters, plus the latest question. Metadata and system-role messages are excluded from history. Every question still requires a fresh `check_schedule` call with exactly the selected project ID; no write tool exists.

The validated tool result includes project name, assessment date, deadline, status/reason, source, tasks, completion counts and `next_task`. Next-task selection excludes done tasks and prioritizes blocked work, then date/ID. Missing or invalid data produces a structured error. Synthetic fixtures always receive a code-added demo label. Final natural-language claims still need evaluation; the visible tool result remains authoritative.

## Model startup and streaming

`warm_up` checks `/api/ps` and preloads a cold model with an empty `/api/generate` request; an already resident model skips loading. The UI distinguishes loading, generation and correction, with throttled status updates. Settings also offers **Load model now**. Planning collects streamed `/api/chat` content only until the final `done` event, then validates the complete JSON. Model metrics retain load/generation durations and generated-token counts for evaluation. The default model stays `qwen3:4b`; no automatic quality downgrade is made.

Protocol references: [Ollama chat](https://docs.ollama.com/api/chat), [Ollama generate](https://docs.ollama.com/api/generate). Large plans can hit the output budget; the model can attempt a more concise correction, and invalid/truncated plans are never saved.

## Boundaries

The app is a trusted local workspace with unencrypted local SQLite, no user accounts or public deployment. Model/runtime files and private data stay ignored. Source PNGs are retained for editing; WebP files are optimized runtime assets. [Asset provenance](../assets/README.md) documents those intentional pairs. Evaluation inputs and measured reports are synthetic, not personal project data.
