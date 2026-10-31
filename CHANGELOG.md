# Changelog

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
- Local single-workspace architecture, large UI module and separate planner/agent transports remain. No public hosting or multiuser authorization is introduced.
