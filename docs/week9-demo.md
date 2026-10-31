# Week 9 working demo and technical walkthrough

Pawgress helps a student turn a vague goal into reviewable tasks, see what is blocked or due soon, and choose one next action. The companion rewards confirmed task completion; focus time is recorded separately.

## Rubric evidence

| Criterion | Implementation and evidence | Limitation |
|---|---|---|
| Interactive prototype | `streamlit run app.py`: goal → AI draft → review/edit → explicit save → task updates → grounded chat | Requires local Ollama; the labelled example path is not an AI demonstration |
| Core AI pipeline | `planner.py` requests schema-constrained JSON; semantic validation checks dates before preview/save. `agent.py` reads validated saved-project context and validates a final-only reply; the CLI also supports model-requested read-only tool use | No fine-tuning; rule-based progress is explained by an LLM, not predicted by it |
| AI depth | Goal-specific variable-count/time-allocation prompt, per-phase timing rationale, model-only correction, date schema patterns, temperature 0, separate thinking disabled for planning, user approval, restricted tool arguments, bounded conversation context, explicit next-task grounding | Prompt/schema engineering; semantic feasibility still needs human review |
| Evaluation | `evaluation/run.py` records a naive completion baseline vs progress rules, and an optional plain-prompt vs production-planner comparison using the same model and synthetic inputs | Small preliminary set; no claims of generalization or statistical significance |
| Product thinking | Local inference, explicit save, visible tool evidence and timing, retry after outage, persistent timer/chat, duplicate-action receipts | Single trusted local workspace; not a hosted multiuser product |

## Five-minute live demonstration

1. Before class: install dependencies, start Ollama, pull `qwen3:4b`, check the model in Settings, and run the benchmark on the presentation machine. Warm the model with a test question and disclose that latency is warmed.
2. Enter a new goal chosen by the audience and a project start/deadline window. Explain that the model selects the phase count and unequal ranges; review the calendar-day counts and rationale. Choose **Generate plan**. Show that the draft contains goal-specific tasks. Review the dates and confirm approval before **Save plan**.
3. Mark one task **Blocked**. Show the progress reason. Ask **Am I on track?** and show the final answer alongside the progress panel. During the technical walkthrough, inspect the `agent.py` fresh-context boundary and saved chat activity; normal chat hides diagnostics and drafting.
4. Ask a follow-up about that task. Recent messages provide context; the context reader checks current saved facts again. Complete the task and repeat the question to show the new state.
5. Start/end a focus session, refresh the app, and show persistence. Ending a session records elapsed time and does not complete the task. Rewards are claimed once per task even after reopening.
6. Show `evaluation/REPORT.md` and raw JSON. Identify model, machine, sample size, measured metrics, baseline and limitations. If Ollama is unavailable, show the error and labelled example, and explicitly state that this does not demonstrate a working AI pipeline.

## Architecture and data flow

| Module | Responsibility |
|---|---|
| `app.py` | Streamlit interaction, draft approval, navigation and display |
| `planner.py` | Shared production planning client, prompt, output schema and date validation |
| `ui_backend.py` | Workspace orchestration, UI metadata, receipts, rewards and project chat |
| `db.py` | SQLite records and composable transactions |
| `progress.py` | Explainable date/task rules and evidence; no ML prediction |
| `agent.py` | Bounded conversation context, restricted read-only tool protocol; calls the shared model client |
| `schemas.py` / `validation.py` | Typed record/status contracts and shared input validation |
| `model_client.py` | One Ollama HTTP transport shared by planning, chat and evaluation |
| `evaluation/` | Synthetic cases, baseline comparison, measured JSON and interpretation |

Planning: user goal/deadline → local model → JSON/schema checks → date hierarchy/window checks → editable draft → user approval → SQLite project/milestones/tasks and save receipt in one transaction.

Chat: selected project → fresh validated SQLite snapshot + deterministic progress result → recent messages + user sentence → one privately streamed model reply → final-answer envelope validation → only the answer displayed; context evidence and latency stored. The separate CLI tool evaluation retains the original two-request protocol. Chat cannot write changes; Manage project provides explicit date editing and confirmed deletion.

## Model choice and documented iteration

The default is local `qwen3:4b`: a compact instruction/tool-capable model with no per-request API charge and no external model endpoint by default. It still requires model download, RAM and compute. Larger models/hardware may improve quality or latency; measure rather than assume. The agent receives a deterministically selected unfinished task (blocked first, then earliest deadline), and synthetic fixture output carries a code-added demo label. The benchmark can test another installed model with `--model`, and the app accepts `PAWGRESS_MODEL` or Settings.

The existing historical run in `evaluation/results/legacy-model-verification.json` reports a generic-title draft, a rejected invalid date and a thinking timeout. Those observations motivated goal-specific instructions, date patterns and non-thinking planning. This revision moves that configuration into `planner.py` so evaluation measures the same planning pipeline as the UI, adds a start-date check, and compares it with a plain prompt. Historical timings are not new results for this revision.

## Technical challenge solved: interrupted writes

Previously a workspace action opened a transaction, but a nested database method could commit it before the UI saved its receipt or reward. If a later step failed, a retry could see incomplete state. Database methods now use savepoints inside existing transactions. The workspace owns `BEGIN IMMEDIATE` and the final commit; injected receipt/reward failures prove the entire action rolls back. SQLite serialization also protects receipts across processes; the Python lock alone would not do so.

## Deployment constraints and next steps

- Latency: planning is one model call; UI chat normally uses one privately streamed call (one final-answer repair is allowed) (the legacy tool evaluation uses two). Both can time out. Benchmark the presentation laptop and preserve errors; never substitute a fake response.
- Cost and privacy: local inference has no token invoice, but uses device memory/electricity. SQLite stores goals/chat unencrypted on that device. An explicitly configured remote Ollama host changes where prompts go.
- Scale: SQLite and a shared workspace are suitable for a local class prototype. Add authentication, per-user data ownership, migrations and a concurrent backend before public hosting. Do not expose this trusted workspace as a multiuser service.
- Quality: schema validity cannot establish whether a plan is achievable, safe or respects all natural-language constraints. Manually rate relevance/feasibility/language, test injection and sensitive-domain requests, and grow the held-out cases before making stronger claims.
- Maintenance: UI rendering remains large; view extraction can be revisited if more screens are added. This revision prioritizes tested behavior and evaluation over a broad rewrite.
