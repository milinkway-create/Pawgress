# Pawgress

Pawgress is a local project companion: turn a goal into an AI plan, review it before saving, track tasks and focus time, and ask a read-only agent about current progress. A dog companion earns persistent rewards from confirmed task completion.

**Flow:** goal + project start/deadline → AI-selected milestone count and time allocation → model-generated draft → review/approve → SQLite → task updates → grounded project chat. The labelled example mode works without a model and is never presented as live AI.

The AI chooses phase counts, start/end dates, task counts and timing explanations from the actual work and available period. Python does not split days equally or prescribe three stages. Review each phase's dates, calendar-day count and rationale before saving. If dates conflict, the model gets one correction attempt; no fallback schedule is calculated.

Planning uses a concise streamed response. The model chooses project-day ranges, which the app converts exactly to calendar dates. Cold model loading is a separate step; the loaded model is kept available for 15 minutes. There is no fixed stage count or equal-day allocation.

Choose milestone detail before generating: **Auto**, **Low (3–5)**, **Medium (5–9)**, **High (10+)**, or **As many as useful**. The AI chooses the actual breakdown and dates within that preference. More detail can take longer; detailed plans receive more response space.

Chat accepts everyday English/Chinese messages and shows only a validated final answer after reading fresh saved-project context. Raw model chunks, thinking and drafting notes are not streamed into the chat. Choose a saved project and click **Edit selected project** to edit its name, goal, start/deadline and existing milestone/task details, or confirm deletion. Edits preserve completion and focus history; chat itself does not change saved records.

## Run

Python 3.11+ is required. From the repository root:

```bash
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

For AI planning/chat, install [Ollama](https://ollama.com/download), start it, and run `ollama pull qwen3:4b`. Check the connection in Settings. Installation, Windows instructions, environment variables and troubleshooting have one home: [setup guide](docs/setup.md).

## Test and evaluate

```bash
python -m pip install -r requirements-dev.txt
python -m pytest tests -q
python -m evaluation.run
# With Ollama running: baseline comparison, agent scenarios and real SQLite check.
python -m evaluation.run --live --model qwen3:4b
```

The live command saves a new report under `evaluation/results/` and includes the generated-plan → real SQLite → agent check. Small-model measurements and their factual-quality limitations are in [evaluation/REPORT.md](evaluation/REPORT.md). Passing code tests or JSON validation does not establish AI answer quality.

## Find your way

| File or guide | Responsibility |
| --- | --- |
| `app.py` | Streamlit views and interaction |
| `ui_backend.py` | Workspace orchestration, receipts, rewards, focus and chat persistence |
| `planner.py` / `agent.py` | Structured planning / read-only schedule explanation |
| `model_client.py` | The shared Ollama HTTP transport |
| `validation.py` / `schemas.py` | Shared input rules / record and status types |
| `db.py` / `progress.py` | SQLite records / explainable progress rules |
| [Integration](docs/integration.md) | Module connections, data contracts and transaction ownership |
| [Week 9 demo](docs/week9-demo.md) | Rubric evidence and live presentation sequence |
| [Changelog](CHANGELOG.md) | Changes and known limitations |
| [File audit](docs/file-audit.md) | File-by-file cleanup decisions and retained evidence |
| [Asset provenance](assets/README.md) | Source artwork and optimized delivery files |

Original module contributions remain credited: Minyun Wang — storage and progress; Qi — UI, adapter and visuals; Yuri — schedule agent; team — planning. Refactors connect these modules without adding a second database or a second progress calculator.

This is a trusted local workspace: each clone has its own SQLite data. It has no account separation, public hosting or cross-device synchronization. Chat cannot change tasks or dates. Local data/model downloads are ignored by Git.
