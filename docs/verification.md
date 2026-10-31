# Verification evidence

Current automated checks: run `python -m pytest tests -q` from the root after installing `requirements-dev.txt`. This single command includes UI, planner, database, progress, model transport, agent protocol and evaluation checks. GitHub Actions runs the same suite on Python 3.11 and 3.12.

Current measurements and limitations have one home: [evaluation/REPORT.md](../evaluation/REPORT.md). [CHANGELOG.md](../CHANGELOG.md) records refactors. Historical raw evidence remains available, but is not a fresh certification of the current code:

| Evidence | Provenance |
| --- | --- |
| [October 16 model run](../evaluation/results/legacy-model-verification.json) | Qwen3:4b / Ollama 0.40.5 / Apple M4; planning 18.133 s, schedule chat 52.08 s |
| [Earlier browser run](../evaluation/results/legacy-browser-verification.json) | Planning 23.62 s, chat 61.03 s; sparse historical record |
| [Week 9 planning/agent comparison](../evaluation/results/week9-live-results.json) | Qwen3:0.6b CPU; before file/transport consolidation |
| [Next-task prompt iteration](../evaluation/results/week9-agent-iteration-results.json) | Same small model; follow-up to the initial completed-task recommendations |
| [Week 9 SQLite check](../evaluation/results/week9-e2e-results.json) | Real generated plan → temporary SQLite → live schedule agent |

Offline tests use scripted model clients and real temporary databases where relevant. Live evaluations call the actual model. Neither a valid schema nor a successful tool call establishes semantic answer quality. For a classroom demonstration, run a fresh goal through the UI using the presentation machine and selected model.

## Current chat and project controls

The new UI chat uses one streamed context-grounded model request; the original CLI tool evaluation remains available. [Live chat evidence and limitations](../evaluation/results/chat-speed-smoke.json) includes protocol success, latency and explicit status/language quality failures. See the [evaluation report](../evaluation/REPORT.md) before presenting these numbers. Offline coverage includes free-form UI typing, reply streaming/persistence, date consistency, completion/focus preservation and atomic deletion cleanup.

## Current output-limit handling

A completed chat stream with `done_reason=length` now retains nonempty text as explicitly partial and offers continuation. Empty limited replies get at most one concise retry. Disconnections and incomplete plan JSON remain rejected. Regression coverage includes the exact question `what is my next step`, old repeated history, real HTTP length frames, Streamlit partial-label/save/continue, and bounded recovery. Historical reports that counted truncated-chat rejection describe the earlier behavior.

## Current final-answer-only chat

The model transport streams privately into a final-answer envelope validator. Raw tokens, separate reasoning fields and detected drafting do not enter the public callback. The chat only shows validated final text and hides the diagnostic expander. Invalid or reasoning-only replies may be repaired once; malformed partial envelopes are never displayed. Tests cover the supplied untagged drafting pattern, split thought tags, separate reasoning fields, callbacks, storage/history filtering and Streamlit display. Existing live latency reports predate this output boundary; no new default-model quality claim is made.
