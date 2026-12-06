# File-by-file cleanup review

> Historical cleanup record: paths have been updated where possible, but descriptions and test counts reflect earlier revisions. See the [README](../README.md) and [detailed explanation](../DETAILED_EXPLANATION.md) for the current structure.

Reviewed the repository source, configuration, documentation, synthetic fixtures and measured evidence. Python was parsed/linted/formatted; JSON/TOML parsed; optional CLI demonstrations exercised; all 12 runtime WebP assets decoded. Original PNG sources are retained with their provenance and were not regenerated.

## Consolidation decisions

- One model transport, one task-state convention, shared validation implementation and one test command.
- One app launcher and one model launcher; optional CLI demonstrations import production code.
- Historical measurements are retained as evidence, not alternate implementations.
- Boundary validation stays in place using shared rules. It prevents direct DB/model callers from bypassing invariants.
- Source PNG/runtime WebP pairs and separate tests for different failure modes are intentional.
- No circular imports among production modules were found. The UI remains one view module for this prototype.

## Verification

The final-answer-only revision introduces one public-text boundary shared by chat generation, storage and legacy history display. Raw chunks are buffered; schema/parse validation and reasoning filters run before UI output. Regression tests cover split thought tags, separate thinking fields, untagged drafting, legacy projection and actual Streamlit save/display.

The concise-chat revision simplifies the prompt and asks for short list-based replies, 2–3 sections/paragraphs at most, and a concrete two-bullet next step. The live style smoke records actual word/bullet counts and remaining semantic failures rather than treating a short answer as proof of understanding.

The chat output-limit revision passed 128 tests plus 10 subtests and distinguishes explicit length completion from interrupted streams, preserves partial chat text with a visible label/continuation, and bounds empty-output recovery to one attempt. The exact-question live smoke and its question-following limitation are recorded in the evaluation report.

The existing-project editor revision passed 123 tests plus 10 subtests and makes context chat the default, retains explicit course tool-protocol evaluation, deduplicates unanswered retries and adds full saved-content/date editing. Tests include legacy null-date projects, restart persistence, completed-task preservation, invalid/foreign-record rejection and metadata-failure rollback.

The chat/project-controls revision passed 116 tests plus 10 subtests and adds a one-request streamed UI path, free-form prompt guidance, bold headings, atomic timeline edits and confirmed deletion. New tests cover Streamlit typing, token streaming, truncation, deadline preservation, deletion isolation and rollback. Live small-model evidence records both latency and remaining language/status failures; protocol success is not understanding accuracy.

The milestone-detail revision passed 103 tests plus 10 subtests and adds user-selected count ranges and response budgets, with automated coverage for bounds, model correction and UI/persistence. Existing live latency reports remain earlier measurements, not timings for High/maximum detail.

Current fast-generation checks: 92 tests plus 10 subtests, lint/format checks and two accepted live small-model plans. [Measured latency and limitations](../evaluation/REPORT.md) distinguish cold model loading from streamed generation.

The current adaptive-planning smoke accepted 1/3 small-model plans and exposed remaining model/date/reasoning limitations and a tool-call failure. See [the measured report](../evaluation/REPORT.md); the earlier cleanup run below is a separate historical measurement.

- Current scheduling revision: 84 tests plus 10 unittest subtests passed on Python 3.12, including variable phase counts, unequal/overlapping durations, model-only corrections, legacy migration and UI persistence. The earlier cleanup smoke below is historical.
- Ruff lint and formatting checks passed.
- Local HTTP-server tests exercise the real shared transport.
- Live cleanup smoke: Qwen3:0.6b, 1/1 engineered plan accepted vs 0/1 baseline; all three agent tool scenarios succeeded; all five real SQLite checks passed.
- This one-goal smoke is a connection/regression check, not a new broad quality benchmark or a default-model certification. See [raw smoke evidence](../evaluation/results/cleanup-smoke.json) and [evaluation limitations](../evaluation/REPORT.md).

## Current files

| File | Review / retained purpose |
| --- | --- |
| [.github/workflows/tests.yml](../.github/workflows/tests.yml) | One CI workflow: lint, format and the unified test suite on Python 3.11/3.12. |
| [.gitignore](../.gitignore) | Project-specific private data/model/cache exclusions; database paths checked. |
| [.streamlit/config.toml](../.streamlit/config.toml) | App theme and telemetry preference; TOML parsed. |
| [CHANGELOG.md](../CHANGELOG.md) | Current cleanup and earlier revision history; prior limitations labelled by revision. |
| [README.md](../README.md) | Short entry point and links; setup details live in one guide. |
| [agent.py](../pawgress/agent.py) | Single production read-only agent; moved from standalone demo directory. |
| [app.py](../app.py) | UI rendering/navigation only; real planner, workspace and agent calls traced. |
| [assets/README.md](../assets/README.md) | Artwork roles/provenance; explains intentional source/runtime format pairs. |
| [assets/asset-prompts.json](../assets/asset-prompts.json) | Generated-art provenance and source-file manifest; JSON/paths checked. |
| [assets/theme.css](../assets/theme.css) | Rendered product selectors checked; unused pg-empty rule removed. |
| [data/fixtures/invalid_dates_plan.json](../data/fixtures/invalid_dates_plan.json) | Invalid synthetic date hierarchy for rejection tests. |
| [data/fixtures/on_track_plan.json](../data/fixtures/on_track_plan.json) | Valid synthetic plan for deterministic planner tests. |
| [data/fixtures/schedules.json](../data/fixtures/schedules.json) | Synthetic agent snapshots using the same canonical task states as SQLite. |
| [db.py](../pawgress/db.py) | Authoritative SQLite rows and composable transactions; uses shared validation/types. |
| [docs/file-audit.md](file-audit.md) | This file-by-file review and retained-file rationale. |
| [docs/integration.md](integration.md) | Current module links, status/plan contracts and transaction ownership. |
| [README setup](../README.md#installation-and-launch) | Current installation and launch instructions. |
| [docs/verification.md](verification.md) | Index of current versus historical verification evidence. |
| [docs/week9-demo.md](week9-demo.md) | Rubric mapping, presentation flow, technical rationale and limitations. |
| [evaluation/REPORT.md](../evaluation/REPORT.md) | Measured results, sample sizes, qualitative failures and reproduction. |
| [evaluation/__init__.py](../evaluation/__init__.py) | Package marker for the single evaluation entry point. |
| [evaluation/e2e.py](../evaluation/e2e.py) | Internal helper reusing the current run's accepted plan/client; no duplicate CLI. |
| [evaluation/results/adaptive-scheduling-smoke.json](../evaluation/results/adaptive-scheduling-smoke.json) | Current AI-scheduling live smoke; model-selected ranges/reasons and limitations. |
| [evaluation/results/chat-concise-smoke.json](../evaluation/results/chat-concise-smoke.json) | Concise-reply style smoke, raw answer, counts and semantic limitations. |
| [evaluation/results/chat-length-smoke.json](../evaluation/results/chat-length-smoke.json) | Exact screenshot question, real model/SQLite smoke and honest semantic limitations. |
| [evaluation/results/chat-speed-smoke.json](../evaluation/results/chat-speed-smoke.json) | Current streamed-chat latency, raw free-form answers and explicit quality failures. |
| [evaluation/results/fast-plan-smoke.json](../evaluation/results/fast-plan-smoke.json) | Actual compact streamed planning latency, warm-up and generation metrics. |
| [evaluation/results/cleanup-smoke.json](../evaluation/results/cleanup-smoke.json) | Current cleanup smoke evidence; JSON parsed. |
| [evaluation/results/legacy-browser-verification.json](../evaluation/results/legacy-browser-verification.json) | Historical synthetic measured evidence; preserved without editing the recorded outputs. |
| [evaluation/results/legacy-model-verification.json](../evaluation/results/legacy-model-verification.json) | Historical synthetic measured evidence; preserved without editing the recorded outputs. |
| [evaluation/results/week9-agent-iteration-results.json](../evaluation/results/week9-agent-iteration-results.json) | Historical synthetic measured evidence; preserved without editing the recorded outputs. |
| [evaluation/results/week9-e2e-results.json](../evaluation/results/week9-e2e-results.json) | Historical synthetic measured evidence; preserved without editing the recorded outputs. |
| [evaluation/results/week9-live-results.json](../evaluation/results/week9-live-results.json) | Historical synthetic measured evidence; preserved without editing the recorded outputs. |
| [evaluation/results/week9-rule-results.json](../evaluation/results/week9-rule-results.json) | Historical synthetic measured evidence; preserved without editing the recorded outputs. |
| [evaluation/run.py](../evaluation/run.py) | One entry point for rule/baseline/model/agent/SQLite evaluation. |
| [model_client.py](../pawgress/model_client.py) | One HTTP transport/error contract, used by planning, chat, connection checks and evaluation. |
| [planner.py](../pawgress/planner.py) | Readable output schema and planning customization over the common transport. |
| [public_reply.py](../pawgress/public_reply.py) | Final-answer envelope validation and shared reasoning/history display filter. |
| [progress.py](../pawgress/progress.py) | One date/task progress policy; shared types/date validation. |
| [pyproject.toml](../pyproject.toml) | Small pytest/Ruff configuration; one source for tooling rules. |
| [requirements-dev.txt](../requirements-dev.txt) | Reuses runtime requirements; adds pytest and Ruff only. |
| [requirements.txt](../requirements.txt) | Only application dependencies; separate Ollama Python SDK removed. |
| [schemas.py](../pawgress/schemas.py) | Record/status types used by the runtime; unused parallel assessment type removed. |
| [scripts/agent_demo.py](../scripts/agent_demo.py) | Optional terminal fixture demonstration; imports the production agent. |
| [scripts/demo_minyun_storage.py](../scripts/demo_minyun_storage.py) | Optional dedicated SQLite/CSV showcase; does not touch the normal app database. |
| [scripts/start.sh](../scripts/start.sh) | Only app launcher; checks runtime dependencies and starts Streamlit. |
| [scripts/start_model.sh](../scripts/start_model.sh) | Only model launcher; installed Ollama or ignored local runtime. |
| [tests/__init__.py](../tests/__init__.py) | Ensures local test helpers import consistently. |
| [tests/helpers.py](../tests/helpers.py) | Shared Streamlit test utilities replacing duplicates. |
| [tests/test_ai_scheduling.py](../tests/test_ai_scheduling.py) | AI-selected counts/date ranges, correction bounds, old database/receipt preservation and UI review/save. |
| [tests/test_agent.py](../tests/test_agent.py) | Agent protocol/history/next-task/synthetic disclosure checks; moved into root suite. |
| [tests/test_chat_and_project_controls.py](../tests/test_chat_and_project_controls.py) | Streamed natural-message UI, one-request protocol, timeline editing and deletion/rollback coverage. |
| [tests/test_app.py](../tests/test_app.py) | Interactive Streamlit journey and model-outage/retry checks. |
| [tests/test_model_client.py](../tests/test_model_client.py) | Actual HTTP requests to a local test server; response, host and error contracts. |
| [tests/test_onboarding.py](../tests/test_onboarding.py) | Empty-workspace/existing-workspace preview and explicit-save behavior. |
| [tests/test_public_reply.py](../tests/test_public_reply.py) | No raw reasoning in callbacks, HTTP streams, saved/displayed chat or legacy history. |
| [tests/test_planner.py](../tests/test_planner.py) | Plan schema/date/estimate/preflight and rule-evaluation contracts. |
| [tests/test_reliability.py](../tests/test_reliability.py) | Injected write failures and invalid settings cannot leave partial records. |
| [tests/test_ui_backend.py](../tests/test_ui_backend.py) | Real SQLite lifecycle, rewards, focus, persistence and concurrency. |
| [ui_backend.py](../pawgress/ui_backend.py) | Workspace orchestration and persistent UI metadata; input/settings validation. |
| [validation.py](../pawgress/validation.py) | One implementation for plan structure, calendar dates, text and UTC timestamps. |

## Artwork pairs

All artwork pairs remain in assets/: focusing, idle, item-ball, item-bed, item-treat, logo, room, session_finished, world-0, world-1, world-2, world-3. Each name has a .png source and an optimized .webp delivery copy; logo also serves as the assistant avatar. The manifest records generation provenance for the generated artwork.

## Removed or relocated redundancy

The agent_demo subtree is replaced by root agent.py, data/fixtures/schedules.json, scripts/agent_demo.py and tests/test_agent.py. Its duplicate setup files and model launcher were removed. The repeated evaluation.agent_iteration command was removed; the main live evaluator already runs those scenarios. Old raw reports were grouped under evaluation/results/. Generic ignore-template entries, unused CSS/imports, a duplicate schema type and an unused database alias were removed.
