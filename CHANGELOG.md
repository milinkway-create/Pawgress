# Changelog

## Final-answer-only chat — 2026-10-31

- Request a schema-constrained `{ "answer": "..." }` reply and explicitly exclude reasoning/drafting notes. Keep `think=False`.
- Buffer raw model chunks until a complete final-only envelope is validated. Only the public answer reaches the UI callback and storage; the model transport can still stream privately.
- Strip tagged reasoning, detect known untagged drafting patterns and retry malformed/reasoning-only responses once without displaying them. Incomplete envelopes are never shown as partial answers.
- Filter old saved assistant messages for display/context without rewriting historical records; recover explicitly labelled final/proposed bullet sections where safe. New assistant writes reject reasoning-only text.
- Remove the How this answer was checked block from chat bubbles; retain diagnostic metrics internally. Distinguish first model text from first visible answer timing.
- Bump Settings version to 2026.10.31.4; keep existing-project editing and short bullet-style guidance.

Validation: 142 tests plus 10 unittest subtests passed locally; Ruff lint/format and diff checks passed. New tests cover actual HTTP split reasoning streams, final-only callback delivery, malformed/untagged drafting retries, old-message projection and Streamlit storage/display. No new live-model accuracy or latency claim.

## Concise chat replies — 2026-10-30

- Simplify the chat prompt: direct answers, usually 50–100 words, under 120 words, at most 2–3 short sections/paragraphs and preferably 3–5 brief bullets. Avoid long introductions, repetition and recap.
- For next-step questions, request one unfinished task and one small first action rather than asking the user to decide their next step.
- Remove long copied-answer examples while retaining language, saved-fact and read-only instructions. Keep warm tone brief and list-oriented.
- Preserve streaming, output headroom and labeled partial-answer recovery; bump Settings version to 2026.10.31.3.

Validation: 128 tests plus 10 unittest subtests passed; Ruff lint/format and diff checks passed. One live small-model reply used 38 words in two bullet points without truncation; this checks style only, with remaining semantic limitations documented in the evaluation report.

## Chat output-limit recovery — 2026-10-30

- Fix the 384-token chat cap discarding all generated text on `done_reason=length`; raise chat headroom to 768 while retaining concise prompting, streaming and disabled thinking.
- Preserve nonempty text from a completed token-limited stream with an explicit partial flag, visible label and Continue reply action. Do not silently present a cut-off response as complete.
- If a limited response has no visible text, retry once with the same verified context/question and a two-sentence instruction, without old history. Keep per-attempt metrics and actual request count.
- Remove consecutive identical history entries and avoid resending the same pending question in history plus the current user message.
- Keep disconnected streams unsaved and planning JSON strict. Bump the Settings version to 2026.10.31.2.

Validation: 128 tests plus 10 unittest subtests passed locally; Ruff lint/format and diff checks passed. Tests cover actual HTTP length frames, partial-label/save/continuation, bounded empty-output retry and repeated history. The exact-question live smoke returned without a length error; its remaining semantic limitations are recorded in `evaluation/REPORT.md`.

## Existing-project editor and default chat fix — 2026-10-30

- Make one-request verified-context chat the default agent mode, removing the model-tool-request prerequisite from normal callers. Keep course tool-protocol evaluations explicit.
- Treat repeated identical unanswered questions as retries; avoid duplicate saved messages and collapse legacy repeated user bubbles for display.
- Add a visible Edit selected project action and dedicated Edit project navigation page. Edit name, goal, start/deadline, existing milestone titles/reasons/dates and task titles/dates.
- Validate and save canonical records plus display name atomically; preserve IDs, completion timestamps/statuses, focus history, rewards and chat. Keep date-only callers compatible with the same validation/write implementation.
- Add Settings version 2026.10.31.1 and exact update/restart instructions, because merging GitHub code does not update an already-running local app.

Validation: 123 tests plus 10 unittest subtests passed locally; Ruff lint/format and diff checks passed. Click-through tests cover editing old and completed projects, restart persistence, outage retries and atomic rollback.

## Streamed chat and project controls — 2026-10-30

- Use fresh validated project context in one streamed UI chat request, removing the extra model tool-request round trip. Keep the original tool protocol for CLI/course evaluation.
- Add conversational instructions/examples for natural wording, typos, follow-ups, English/Chinese and deadline shorthand; cap recent history and reply length, disable thinking, and preserve first-token/generation metrics.
- Show reply chunks as they arrive; save only completed replies and preserve outage retry without duplicate user messages.
- Make page/panel headlines and Markdown emphasis bolder.
- Add Manage project: edit deadline and milestone/task dates atomically without replacing IDs, statuses, focus records or rewards. Validate conflicts rather than automatically splitting or moving dates.
- Add confirmed deletion, cascading canonical records and cleaning project metadata, receipts and active timers while preserving unrelated projects.

Validation: 116 tests plus 10 unittest subtests passed locally; Ruff lint/format and diff checks passed. Live CPU smoke streamed four context replies in 2.300–6.346 seconds total, with first content in 0.343–2.842 seconds. Small-model status/language failures and unmeasured default-model limits are preserved in `evaluation/REPORT.md`.

## Milestone detail choice — 2026-10-30

- Add Auto, Low (3–5), Medium (5–9), High (10+) and As many as useful to the goal form. Preserve Auto as the default.
- Send the selected count preference to the model and schema; validate returned counts and let the AI correct mismatches without padding or duplicating milestones.
- Keep phase content and unequal/overlapping time allocations AI-decided. Give detailed choices more response space and explain the latency tradeoff in the UI.
- Preserve the selection through draft review, save and reopening a project. Existing projects/receipt fingerprints retain Auto compatibility.
- Test range boundaries, no upper count bound for High/maximum-useful, response budgets, correction behavior and interactive save/restart.


Validation: 103 tests plus 10 unittest subtests passed locally on Python 3.12; lint/format checks passed.

## Faster plan generation — 2026-10-30

- Replace the long planning prompt and repeated calendar dates with concise AI-selected project-day ranges and a short timing reason. Map chosen days exactly to calendar dates; retain AI-controlled milestone/task counts and unequal/overlapping ranges.
- Bound generated replies to 1,536 tokens and keep thinking output disabled. Corrections use the original compact request plus the error instead of resending the full failed JSON.
- Preload cold models separately, skip loading for a resident model and keep it available for 15 minutes. Add Settings → Load model now.
- Stream generation progress with throttled UI updates. Require a final completion event before accepting content, so interrupted streams never become saved partial plans.
- Preserve model load/generation/token metrics for measured diagnosis; add transport/warm-up/compact conversion regression tests.

Validation: 92 tests plus 10 unittest subtests pass locally; lint/format checks pass. Two live small-model CPU examples returned valid plans in 14.380 seconds (including a 5.682-second preload) and 7.983 seconds (warm). Hardware/model-specific limits and raw evidence are in `evaluation/REPORT.md` and `evaluation/results/fast-plan-smoke.json`.


## AI-selected project scheduling — 2026-10-30

- Remove the three-milestone/two-or-three-task preference. The AI chooses phase/task counts and unequal or justified overlapping date ranges from the goal and user-supplied start/deadline window.
- Require each generated milestone's start date, end date and timing rationale. Review and saved timeline show those dates, inclusive calendar-day counts and reasons. Duration display is arithmetic on model-selected dates, not an allocation algorithm.
- Add one model-only correction attempt for invalid JSON/date relationships. Python does not clamp, equalize or redistribute dates, and never substitutes a canned plan.
- Preserve scheduling fields and the project start date through review, persistence and restart. Add nullable SQLite fields with an idempotent migration; old records stay intact and do not receive invented timing data.
- Include conflicting dates in task consistency errors; retain task-within-phase/project-window checks. Allow same-day projects and rationalized overlap without fixing a stage count or duration.
- Add scheduling, correction, migration and interactive review regression tests. Let the existing evaluator accept a custom project window; baseline comparisons explicitly disable correction retries.


Validation: 84 tests plus 10 unittest subtests pass locally on Python 3.12; lint/format checks pass. The new small-model smoke accepted 1/3 plans; rejected/time-out plans and an agent protocol failure are retained rather than counted as successes. New live results and quality limits are recorded in `evaluation/results/adaptive-scheduling-smoke.json` and `evaluation/REPORT.md`.

## Repository simplification — 2026-10-30

- Replace two Ollama transports with `model_client.py`; remove the unused Python Ollama SDK dependency. Planning, chat, connection checks, CLI and evaluation use one client/error contract.
- Move repeated plan/date/text/timestamp rules into `validation.py`. Preserve task time estimates, and reject invalid planning windows before a model call.
- Move the runtime agent to root `agent.py`, fixture snapshots to `data/fixtures/schedules.json`, its optional CLI to `scripts/agent_demo.py`, and agent tests into the root test suite. Remove obsolete standalone requirements, duplicate model startup script and stale agent README.
- Use canonical `done` task status in database, fixtures and agent; remove the completion-state translation. Retire unused duplicate schema definitions and database alias.
- Validate setting names, style, room, timezone and model addresses at the workspace boundary.
- Reuse shared Streamlit test helpers. Use one pytest command and a small Ruff configuration in CI; format Python consistently and remove unused imports/CSS.
- Integrate real SQLite end-to-end evaluation into `evaluation.run --live`; remove the repeated agent-iteration command. Keep prior raw measurements under `evaluation/results/`, explicitly labelled historical.
- Shorten README/setup/integration docs, correct obsolete claims, and add the file-by-file audit. Preserve author credits and the source PNG/runtime WebP pairs.
- Replace the generic ignore template with project-specific exclusions for local databases, private configuration, caches and model downloads.

Validation: 70 tests and 10 unittest subtests passed locally on Python 3.12, including actual HTTP transport tests and regression checks. Live cleanup smoke evidence and final review details are linked in `docs/file-audit.md`.


## Week 9 demo revision — 2026-10-30

### Fixed
- Keep project creation and draft receipt, task updates and rewards, and focus records and completion receipts inside one transaction. Nested DB methods use savepoints instead of committing the enclosing action.
- Preserve `blocked` task states in the agent snapshot.
- Supply recent project-specific conversation messages to the model. Strip metadata/system roles, bound context, and require a fresh read-only schedule check for every question.
- Give the model an explicit next unfinished task (blocked tasks first) and add a deterministic synthetic-data disclosure. A small-model benchmark exposed completed-task recommendations, motivating this measured iteration.
- Reject noncanonical dates and plans scheduled before the supplied start date during generation, before preview/save.
- Explain focus-target behavior when the countdown reaches zero: elapsed time continues until the user ends the session; task completion stays separate.
- Correct the repository owner, old clone branch instructions and broken documentation links.

### Changed
- Disable separate thinking for schedule chat and bound generated replies to 800 tokens; CPU benchmark runs use four inference threads.
- Move the production planning client and its prompt/schema customization from `app.py` into `planner.py`, shared by the app and live evaluation.
- Replace unused, inconsistent schema objects with typed SQLite row contracts. The old `FocusSession.duration_time` constructor is retired; records use UTC timestamps and `duration_seconds`.
- Update integration documentation for conversation context, blocked status and the current module contracts.

### Added
- Reproducible 12-case progress-rule evaluation against a naive completion-only baseline.
- Live evaluation runner: six varied planning goals × plain-prompt/production pipeline, plus three tool-agent scenarios. Stores measured metrics, outputs, runtime/model metadata and limitations.
- Failure-injection regression tests for project/receipt rollback, task/reward rollback, focus/receipt rollback and nested transaction ownership.
- Tests for bounded conversation context, preserved blocked states, strict dates and planning start dates.
- Week 9 rubric mapping, live demo script, architecture/model rationale, technical challenge and deployment constraints.

### Validation
- 36 application/planner/backend tests and 18 agent tests passed on Python 3.12.
- Measured a three-goal live planning comparison and three agent scenarios with `qwen3:0.6b`; accepted planning output improved from 0/3 to 2/3. This is not a default `qwen3:4b` benchmark.
- A generated plan passed five real SQLite/agent end-to-end checks; raw evidence and remaining factual-quality failures are in `evaluation/REPORT.md`.

### Verified behavior retained
- Existing reward claims already prevent earning the same task reward after reopen/recomplete; the regression test passes. No speculative replacement was needed.
- AI plans still require explicit review/approval. Example mode is labelled and never presented as live AI. Chat cannot mutate project records.

### Known limits
- Small synthetic evaluation; automatic structural checks do not establish semantic quality or answer faithfulness. See `evaluation/REPORT.md` for measured results and model-specific limits.
- At this earlier checkpoint, local single-workspace architecture, a large UI module and separate planner/agent transports remained; the cleanup above consolidates those transports. No public hosting or multiuser authorization is introduced.
