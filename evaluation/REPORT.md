# Preliminary evaluation — Week 9 revision

This is a small, measured checkpoint, not a claim that Pawgress is ready for public deployment. Synthetic scenarios avoid using personal project data. The default app model is still `qwen3:4b`; new measurements here use **`qwen3:0.6b` on Linux CPU, Ollama 0.40.13, four inference threads** because of this environment's memory constraints. Re-run on the presentation machine with the default model before quoting results for that model.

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

Raw evidence: [rule results](rule-results.json), [live baseline/planner and initial agent outputs](live-results.json), [agent grounding iteration](agent-iteration-results.json), [real database end-to-end check](e2e-results.json). The first live run used the prior agent prompt; the iteration file measures the final explicit `next_task` prompt and code-added disclosure. The planning configuration is unchanged between these two agent runs.

## Qualitative review and remaining failures

- Initial small-model agent answers suggested already completed research in 2/3 scenarios. The revised tool response supplies an explicit unfinished `next_task`, prioritizing blocked work; the model recommended unfinished tasks in all three rechecks.
- The revised on-track answer incorrectly says all tasks are complete, despite recommending an unfinished interview task. **Tool success does not establish factual answer faithfulness.** The saved schedule/tool result remains authoritative. A larger held-out evaluation and default-model check are still needed.
- The accepted portfolio plan put all tasks on the final day and proposed A/B testing without evidence it was needed. The Chinese plan repeated milestone titles as task titles. Neither is an example of strong scheduling or decomposition merely because the JSON is valid.
- Nonplaceholder-title checks only reject obvious labels such as “Task 1”; they do not establish relevance, feasibility, workload balance, language quality or safety.
- Three planning goals cover a portfolio, an academic presentation and a Chinese RFM project. The full runner defines six goals; weekend availability and quoted prompt-injection cases were **not** included in this three-goal measurement. Do not claim they passed.
- Protocol tests verify exact selected-project arguments, the tool allowlist, invalid calls, immutable snapshots and bounded history. They are scripted security/contract checks, not live model trust-and-safety scores.

## Real pipeline and regression evidence

The end-to-end script takes an actually generated accepted plan, saves it through `Workspace` into temporary real SQLite, marks a task blocked, and asks the real model to read that project. Its checks cover read-back, database source, current status, preserved blocked state and unchanged records after chat. It does not use a canned model answer. See `e2e-results.json` for the outcome and raw response.

**Verification:** 36 application/planner/backend tests and 18 agent protocol/context tests pass on Python 3.12 in this environment.

Application tests exercise the interactive Streamlit input/review/save flow, real temporary SQLite, model outage/retry, task status changes, timer persistence, rewards and project isolation. Failure injection additionally checks project/receipt, task/reward and focus/receipt rollback. Model responses in these UI tests are controlled doubles; live evidence comes from the separate JSON reports.

## Reproduce

```bash
python -m pip install -r requirements-dev.txt
python -m pytest tests -q
(cd agent_demo && python -m unittest discover -s tests -v)
python -m evaluation.run --output evaluation/rule-results.json

# Start Ollama and pull the model first. Use the same model in all commands.
ollama pull qwen3:4b
python -m evaluation.run --live --model qwen3:4b --output evaluation/live-results.json
python -m evaluation.agent_iteration --model qwen3:4b
python -m evaluation.e2e --model qwen3:4b
```

For the smaller measured run use `--model qwen3:0.6b`; add `--cases 3` to `evaluation.run`. Defaults run all six planning goals. Scripts never start/download a model implicitly. Each command overwrites its selected report; use `--output` to preserve comparisons. `agent_iteration` now runs the final prompt; the historical before/after comparison above is preserved in the committed raw reports.

Next evaluation: run the default model on the presentation machine, rate relevance/feasibility and factual grounding independently, include time-constrained and adversarial requests, and collect informal user feedback with explicit sample counts. Historical October 16 default-model timings in `docs/live-model-verification.json` are provenance, not new benchmark results.
