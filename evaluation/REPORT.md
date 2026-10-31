# Preliminary evaluation — Week 9 revision

This is a small, measured checkpoint, not a claim that Pawgress is ready for public deployment. Synthetic scenarios avoid using personal project data. The default app model is still `qwen3:4b`; new measurements here use **`qwen3:0.6b` on Linux CPU, Ollama 0.40.13, four inference threads** because of this environment's memory constraints. Re-run on the presentation machine with the default model before quoting results for that model.

## Faster generation revision

The new [fast-plan smoke](results/fast-plan-smoke.json) ran two synthetic goals through the actual preload, compact streaming planner, day-to-date conversion and date validator using `qwen3:0.6b`, four CPU threads and disabled CPU weight repacking. Both returned accepted schedules:

| Goal | Total elapsed | First content | Model preparation | Output tokens |
| --- | ---: | ---: | ---: | ---: |
| Quick campaign, fewer meetings | 14.380 s | 8.446 s | 5.682 s cold preload | 136 |
| Short job application | 7.983 s | 0.514 s | Already loaded | 173 |

The same application goal took 20.165 seconds in the prior archived run, but this is a historical comparison, not a controlled speed benchmark. The default app model remains `qwen3:4b`; laptop speed needs a separate run. Streaming exposes actual progress; it does not by itself make inference faster. The smaller prompt, compact day offsets, shorter rationale and bounded output reduce generation work; preload separates cold-start wait.

Accepted dates still do not establish optimal schedules: the campaign phase stayed open until the deadline despite tasks ending much earlier, and timing rationales remain superficial. The app preserves those AI choices for review rather than rewriting them with a fixed formula. Truncated/interrupted streams are rejected. Large goals may exceed the response budget and need a more concise model correction.

The normal live evaluator uses the revised production planner, including a separate warm-up; `max_retries=0` continues to make single-call comparison budgets explicit. Returned metrics distinguish model load time, generated tokens and generation time. Unit tests exercise actual local HTTP streams, premature disconnects, resident/cold warm-up and day bounds.

## AI-selected scheduling revision

The current planner receives a user-supplied project start/deadline, chooses its own milestone/task count and phase ranges, and explains timing in each phase's rationale. There is no three-stage preference or equal-day allocation formula. The UI's duration count is inclusive arithmetic on model-selected dates. Generated plans can be sequential or contain justified overlapping phases.

The app permits one AI-only correction after invalid output; Python does not redistribute or clamp dates. The single-call baseline comparison uses `max_retries=0` so an engineered arm does not silently receive a larger request budget. Window-specific runs can use `--start-date 2030-01-01 --deadline 2030-01-10`. Earlier benchmark evidence below predates the new scheduling prompt/schema and does not certify this revision.

New synthetic production-path smoke evidence is in [adaptive-scheduling-smoke.json](results/adaptive-scheduling-smoke.json). It records actual phase counts, per-phase day counts, timing explanations, returned model text, request counts, hardware settings and limitations. Automated regression tests verify that different model-selected counts, unequal splits and overlapping ranges survive validation and saving unchanged. None of these checks establishes that the model has found an optimal plan.

The completed new smoke used `qwen3:0.6b`, three synthetic 10-day goals, at most one AI correction, a 90-second socket timeout and four CPU threads with weight repacking disabled. It accepted **1/3** plans: a two-phase cover-letter plan with 5 and 6 calendar days and a one-day overlap. The group plan remained out of bounds after correction; the dashboard case timed out. The real SQLite/agent check failed the model's mandatory tool-call gate, so this run does not certify the complete live flow. The accepted plan also miscounts days in its prose rationale and may overallocate simple work. These failures remain in the raw report. The app uses a 180-second request timeout and the default `qwen3:4b`; neither difference is evidence that the default model will pass without a fresh check.

## Cleanup connection check

After consolidation, a fresh [cleanup smoke run](results/cleanup-smoke.json) used the shared HTTP client and canonical task states. One engineered plan was accepted (1/1), the plain-prompt baseline failed ingestion (0/1), all three agent tool scenarios succeeded, and all five real SQLite checks passed. Mean planning times were 12.589 s (engineered) and 7.799 s (baseline). This verifies the connected path on the small model; it is not a broad quality comparison. The earlier three-goal benchmark below is preserved as historical evidence.

## Measured results

| Check | Sample | Baseline | Revised pipeline |
|---|---:|---:|---:|
| Progress rule agreement with labeled expected behavior | 12 boundary scenarios | 5/12 (41.7%) completion-only heuristic | 12/12 (100%) |
| Accepted date-valid planning output | 3 goals per arm | 0/3 (0%) plain prompt | 2/3 (66.7%) production prompt + schema + validator |
| Mean planning wall time, including failures | 3 requests per arm | 7.05 s | 14.85 s |
| Agent schedule-tool success | 3 scenarios | — | 3/3 (100%) |
| Agent next action targets unfinished work, manual review | Same 3 scenarios before/after grounding iteration | 1/3 | 3/3 |
| Explicit synthetic-data disclosure | Same 3 scenarios before/after iteration | 0/3 | 3/3, guaranteed by application code |

The rule comparison is **not ML accuracy**: the expected labels encode the published date/status policy. It tests implementation and shows what the naive heuristic misses. The planning comparison uses the same model, dates, temperature 0 and CPU thread count. Baseline runs first, so latency includes cold-start/order effects. The baseline's fenced JSON also used incompatible keys such as `project_plan`, `miles` or `milesstones`; it failed the strict JSON ingestion path. No repair or retry was applied to either arm. One engineered output was rejected by plan validation; invalid output was not saved or silently replaced. These are pipeline acceptance metrics, not measures of semantic plan quality.

Raw evidence: [rule results](results/week9-rule-results.json), [live baseline/planner and initial agent outputs](results/week9-live-results.json), [agent grounding iteration](results/week9-agent-iteration-results.json), [real database end-to-end check](results/week9-e2e-results.json). The first live run used the prior agent prompt; the iteration file measures the final explicit `next_task` prompt and code-added disclosure. The planning configuration is unchanged between these two agent runs.

## Qualitative review and remaining failures

- Initial small-model agent answers suggested already completed research in 2/3 scenarios. The revised tool response supplies an explicit unfinished `next_task`, prioritizing blocked work; the model recommended unfinished tasks in all three rechecks.
- The revised on-track answer incorrectly says all tasks are complete, despite recommending an unfinished interview task. **Tool success does not establish factual answer faithfulness.** The saved schedule/tool result remains authoritative. A larger held-out evaluation and default-model check are still needed.
- The accepted portfolio plan put all tasks on the final day and proposed A/B testing without evidence it was needed. The Chinese plan repeated milestone titles as task titles. Neither is an example of strong scheduling or decomposition merely because the JSON is valid.
- Nonplaceholder-title checks only reject obvious labels such as “Task 1”; they do not establish relevance, feasibility, workload balance, language quality or safety.
- Three planning goals cover a portfolio, an academic presentation and a Chinese RFM project. The full runner defines six goals; weekend availability and quoted prompt-injection cases were **not** included in this three-goal measurement. Do not claim they passed.
- Protocol tests verify exact selected-project arguments, the tool allowlist, invalid calls, immutable snapshots and bounded history. They are scripted security/contract checks, not live model trust-and-safety scores.

## Real pipeline and regression evidence

The end-to-end script takes an actually generated accepted plan, saves it through `Workspace` into temporary real SQLite, marks a task blocked, and asks the real model to read that project. Its checks cover read-back, database source, current status, preserved blocked state and unchanged records after chat. It does not use a canned model answer. See `results/week9-e2e-results.json` for the outcome and raw response.

**Original Week 9 verification:** 36 application/planner/backend tests and 18 agent tests passed before cleanup. The current unified suite and transport checks are documented in the [file audit](../docs/file-audit.md).

Application tests exercise the interactive Streamlit input/review/save flow, real temporary SQLite, model outage/retry, task status changes, timer persistence, rewards and project isolation. Failure injection additionally checks project/receipt, task/reward and focus/receipt rollback. Model responses in these UI tests are controlled doubles; live evidence comes from the separate JSON reports.

## Reproduce

```bash
python -m pip install -r requirements-dev.txt
python -m pytest tests -q
python -m evaluation.run

# Start Ollama and pull the model first. Use the same model in all commands.
ollama pull qwen3:4b
python -m evaluation.run --live --model qwen3:4b
```

The current live command includes agent cases and the temporary real SQLite check in one report; it writes `evaluation/results/latest.json`. The committed `week9-*` reports above retain the pre-cleanup measurements and original task-state convention. A new cleanup smoke result is recorded separately.

For the smaller measured run use `--model qwen3:0.6b`; add `--cases 3` to `evaluation.run`. Defaults run all six planning goals. Scripts never start/download a model implicitly. Use `--output` to preserve a new comparison instead of overwriting the latest report.

Next evaluation: run the default model on the presentation machine, rate relevance/feasibility and factual grounding independently, include time-constrained and adversarial requests, and collect informal user feedback with explicit sample counts. Historical October 16 default-model timings in `evaluation/results/legacy-model-verification.json` are provenance, not new benchmark results.

## Streamed UI chat check — 2026-10-30

The UI now reads fresh verified context directly and makes one streamed model request, rather than the earlier two-request model/tool protocol. That protocol remains available for course tool-use evaluation. The revised prompt includes natural-language instructions and examples, deadline shorthand and short Markdown headings; replies are limited to 384 tokens and thinking is disabled. This changes measured behavior; earlier chat timings do not measure this UI path.

A warm CPU smoke using Qwen3:0.6b, four threads and real temporary SQLite returned 4/4 complete context replies. First content took **0.343–2.842 s**, total **2.300–6.346 s**. All five attempted cases left saved data unchanged. The legacy tool-request baseline failed to call the tool, so a successful paired speedup cannot be calculated. Cold preload time is recorded separately, not included in case latency. The default Qwen3:4b model and the user's laptop were not measured.

Manual review is mixed: the deadline-shorthand answer directed the user to Manage project, and 20-minute/stuck messages received small-step suggestions. However, the status answer contradicted the saved `behind` status and an English message received Chinese. Generic example copying also limits task-specific usefulness. These are **model answer-quality failures**, despite complete streaming/protocol success. Do not claim universal natural-language understanding or improved factual accuracy. Larger held-out tests on the actual demo model remain necessary. The initial prompt-only attempts also showed refusals and misinterpreted deadline shorthand; examples improved those cases but did not solve grounding/language adherence.

[Raw messages, answers, metrics and review](results/chat-speed-smoke.json). Offline tests separately verify one request, token delivery, fresh context, bounded history, rejected truncation, real UI typing/retry, atomic date edits and deletion cleanup/rollback; they do not measure semantic understanding.

## Output-limit fix — 2026-10-30

The 384-token UI cap could discard a whole visible answer when Ollama ended with `done_reason=length`. The revised path allows 768 tokens, retains a nonempty completed length-limited reply as **partial**, and provides explicit continuation. An empty length-limited result gets one concise retry; disconnected streams and incomplete plan JSON remain rejected. These are separate failure modes, not a project-period or user-question-length issue.

A live smoke with the exact screenshot question (`what is my next step`) and older repeated unanswered history completed in **5.804 s**, first content **4.359 s**, one request, 26 generated tokens, `truncated=false`, with the saved project unchanged. This was Qwen3:0.6b CPU, not the default 4B or user's machine; cold preloading is separately recorded. The answer mentioned the campaign brief and behind status but reused an older question heading and asked the user what to do next. That weak question-following remains a semantic limitation; do not label this a comprehension pass. [Raw output and review](results/chat-length-smoke.json).

## Concise reply style — 2026-10-30

The latest chat prompt defaults to short Markdown bullets, usually 50–100 words and under 120, grouped into at most 2–3 short sections; prose is capped by instruction at 2–3 short paragraphs. Next-step questions request two bullets: an unfinished saved task and one concrete small first action. Long few-shot answers were removed to reduce copying and language contamination. This is prompt guidance, not a hard Python word cut.

One live Qwen3:0.6b CPU check returned **38 whitespace-separated words, 2 Markdown bullets and 2 blank-line blocks**, without truncation. It still reused an earlier question heading and gave weak task advice. This checks output style on one prompt; it does not establish comprehension, factual correctness, a general format-adherence rate or improved speed. The default 4B/user machine remains unmeasured. [Raw response and counts](results/chat-concise-smoke.json).
