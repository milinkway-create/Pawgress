# Module connections and contracts

The runtime has one path from UI to persistence and one Ollama transport. There is no parallel project store or duplicate progress calculator.

| Caller | Calls | Purpose |
| --- | --- | --- |
| `app.py` | `planner.generate_plan` | Produce a reviewable model draft |
| `app.py` | `Workspace` in `ui_backend.py` | Save approved plans; update tasks, focus, rewards and chat |
| `planner.py` and `agent.py` | `model_client.OllamaClient` | Shared host, transport and error handling |
| `planner.py`, `db.py`, `progress.py`, `agent.py` | `validation.py` | Common date/text/plan/timestamp rules |
| `Workspace` | `PawgressDB` and `assess_progress` | Read/write authoritative rows; calculate one progress result |
| `agent.ask_project_agent` | Injected `Workspace.schedule_reader` | Fresh selected-project context for UI chat; optional model-requested tool evaluation |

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

Generation requires explicit ranges and explanations. If parsing/consistency validation fails, the original compact request and specific error are sent to the model for one correction. Python never clamps or redistributes dates. Persistent invalid output is rejected without saving. Model calls use a 180-second socket timeout in the app; this is not a strict total wall-clock deadline. One correction can mean two generation calls. Loading is separate and the model is kept resident for 15 minutes. Planning disables separate thinking output, uses compact JSON, uses a detail-dependent response budget (1,536 tokens for the default Auto option), streams real progress, and does not resend a whole failed plan during correction. A cut-off stream is rejected; no partial draft is saved. The single-call baseline evaluator disables correction retries to keep the comparison budget explicit.

SQLite adds nullable project/phase start dates and phase rationale columns on opening an older database. Rows, IDs and receipts are preserved; missing historical dates/reasons stay null. The migration is idempotent. New ranges/reasons survive draft approval and reopening the workspace.

## Transactions and UI metadata

The four authoritative tables are `projects`, `milestones`, `tasks` and `focus_sessions`. `pawgress_ui_state` holds namespaced JSON metadata: settings, project title/source, chat, companion reward claims, active timer, finished-timer receipts and saved-draft receipts.

A `Workspace` write owns `BEGIN IMMEDIATE` and the final commit. Nested DB methods use savepoints, so project+receipt, task+reward and focus+receipt commit together or roll back together. SQLite serializes writers across processes. Each action opens/closes its connection; no Streamlit thread-bound connection is cached.

Focus uses real elapsed time, survives refresh, and remains active if the session is under one second. Repeated saves/end requests return their receipt rather than duplicating records. Recovery of older partially committed focus rows is retained for existing workspaces; it is not a second recording path.

First completion earns a treat; two unique task claims unlock a ball; completed milestones unlock a bed/home stages. Reopening tasks does not revoke earned items or let users earn the same task reward twice. These deterministic rewards do not change progress calculations.

## Read-only chat

The UI uses `ask_project_agent(..., fast_context=True)`: read and validate the selected project's current SQLite snapshot once, then pass it directly to one streamed model request. It avoids a model round trip just to request data already identified by the selected project. The original two-request `check_schedule` tool protocol requires explicit `fast_context=False` for course tool-use evaluation; the CLI offers `--tool-protocol`; old reports measure that path, not the current UI.

Consecutive identical unanswered user submissions are idempotent; pressing a quick action again retries without duplicating the question. Existing repeated user bubbles are collapsed for display without deleting history. UI conversation history is limited to six recent user/assistant messages, each at most 1,200 characters. System-role history and activity metadata are excluded. Fresh context includes the goal, name, assessment date, deadline, status/reason, tasks, completion counts and unfinished `next_task`. The snapshot is authoritative over older conversation. Ordinary wording, typos, emotions, Chinese/English and deadline shorthand are handled by model instructions and examples, rather than a keyword router. Ambiguous messages can receive a clarifying question. Understanding is model-dependent; prompts do not guarantee factual or semantic correctness.

Thinking is disabled and replies use a 768-token ceiling; the prompt still asks for a concise answer. Transport content chunks stay private; the chat placeholder receives only the validated final answer. Only a completed stream with a valid final-answer envelope is eligible for saving. A stream that explicitly finishes at its token limit is saved with `truncated=true` only if the final-answer envelope validates; it is shown as a partial answer and offers **Continue reply**. A disconnected stream remains an error and is never saved. If a token-limited response contains no visible text, retry once with fresh context, the same question and a two-sentence instruction, omitting conversation history. A second empty result reports a model-budget issue rather than blaming question specificity. No automatic retry is needed for usable partial text. Evidence records context, model, total/first-token latency, request count, per-attempt metrics and generation metrics. No automatic task or date writes are available to chat. Bold Markdown is preserved.

## Edit dates and delete projects

**Edit selected project** opens a dedicated **Edit project** navigation page. The editor exposes name, goal, project start/deadline and existing milestone/task content and dates. `Workspace.update_project` delegates canonical validation/writes to `PawgressDB.update_project`, saving the display name in the same outer transaction. Date-only compatibility methods delegate to this canonical edit logic. Validate the entire resulting timeline using shared date rules before updating records. Earlier deadlines require conflicting phase/task dates to be edited in the same form. No automatic day redistribution occurs. IDs, statuses, completion timestamps, focus history, chat and rewards survive edits; progress and future chat read the new dates.

Deletion requires a UI confirmation checkbox. `Workspace.delete_project` deletes canonical project rows via SQLite cascades and removes namespaced UI metadata, saved-draft/focus receipts and any matching active timer in the same transaction. Unrelated projects and settings remain. The UI clears stale widget selection state after deletion. Deleted data cannot be restored through the app.

## Model startup and streaming

`warm_up` checks `/api/ps` and preloads a cold model with an empty `/api/generate` request; an already resident model skips loading. The UI distinguishes loading, generation and correction, with throttled status updates. Settings also offers **Load model now**. Planning collects streamed `/api/chat` content only until the final `done` event, then validates the complete JSON. Model metrics retain load/generation durations and generated-token counts for evaluation. The default model stays `qwen3:4b`; no automatic quality downgrade is made.

Protocol references: [Ollama chat](https://docs.ollama.com/api/chat), [Ollama generate](https://docs.ollama.com/api/generate). Large plans can hit the output budget; the model can attempt a more concise correction, and invalid/truncated plans are never saved.

## Boundaries

The app is a trusted local workspace with unencrypted local SQLite, no user accounts or public deployment. Model/runtime files and private data stay ignored. Source PNGs are retained for editing; WebP files are optimized runtime assets. [Asset provenance](../assets/README.md) documents those intentional pairs. Evaluation inputs and measured reports are synthetic, not personal project data.

## Concise chat style

The chat prompt asks for simple, direct answers, usually 50–100 words and under 120 words, using at most 2–3 short sections/paragraphs and default Markdown lists with 3–5 brief bullets. Simple questions may need fewer bullets. A next-step question should name one unfinished saved task and one small first action. Remove long few-shot examples that could be copied or contaminate reply language; retain saved-fact, language and read-only constraints. The output-token ceiling remains safety headroom rather than a target length, and partial-answer handling remains available. This is model guidance, not a guarantee or a Python word-cutting algorithm.

## Final-answer boundary

The current UI chat requests a strict one-field JSON envelope, `{"answer": "..."}`, through Ollama's format schema. `public_reply.py` validates the envelope and extracts only final user-facing text. Raw transport chunks are buffered privately; the public callback runs once after validation. This deliberately replaces raw token-by-token UI display so reasoning cannot flash before a final reply is checked. `think=False` remains in the request, and the transport does not expose a separate `message.thinking` field.

Tagged think/analysis/reasoning blocks are removed, including unclosed reasoning; recognised untagged drafting patterns are rejected. An invalid, cut-off or reasoning-only envelope gets one concise retry. If it still cannot produce a final answer, show a short retry error without raw content. A complete envelope ending at the token limit can retain a labelled partial answer only when its answer field passes validation. Planning keeps its separate strict JSON rules.

`Workspace.chat_history` projects legacy assistant messages through the same public-text filter and does not rewrite stored history. Explicit final sections, or a labelled Proposed response bullet section in older text, may be recovered; ambiguous reasoning-only messages stay hidden. Fresh assistant writes reject reasoning-only text. Model history is filtered too. The chat no longer renders the diagnostic expander; metadata is retained internally for evaluation. `first_token_seconds` now measures first visible validated output, while `first_model_text_seconds` measures the private first content chunk. Earlier latency reports predate this boundary.

The pattern filter covers known drafting forms, not every possible semantic expression of reasoning. Format/parse success also does not certify factual correctness. Tests verify no raw content crosses the display callback and cover the user's pasted drafting style; default-model live quality still needs evaluation on the user's machine.
