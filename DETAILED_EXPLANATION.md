# Detailed explanation

## Python files

### Application package

- `app.py` (repository root): minimal Streamlit launcher that invokes `pawgress.app.main`.
- `pawgress/__init__.py`: identifies the application package and describes its responsibility.
- `pawgress/app.py`: Streamlit screens and callbacks for onboarding, plan review, projects, tasks, focus sessions, chat, pet house, completion, and archiving.
- `pawgress/focus_ui.py`: task-linked focus controls, live timer, saved-session history, and the companion panel beside the timer.
- `pawgress/agent.py`: read-only project assistant, schedule context handling, and grounded response generation.
- `pawgress/db.py`: SQLite schema, project/task/milestone persistence, focus-session records, and database operations.
- `pawgress/model_client.py`: local Ollama HTTP client, connection configuration, and model errors.
- `pawgress/planner.py`: plan generation, constraint validation, feasibility checks, and deadline-replan proposals.
- `pawgress/progress.py`: progress calculations and schedule-status assessment.
- `pawgress/public_reply.py`: final-answer extraction and removal of model reasoning from displayed replies.
- `pawgress/schemas.py`: shared typed records and task-status definitions.
- `pawgress/ui_backend.py`: persistence adapter for UI state, project operations, reward claims, focus lifecycle, and archive rules.
- `pawgress/validation.py`: shared date, text, schedule, and timestamp validation.
- `pawgress/task_ui.py`: searchable task list with deadline/status sorting, status selection in the Status column, and expanded per-task edit/delete controls.
- `assets/logo.png`: the original Pawgress mark used unchanged in the sidebar, browser tab, and assistant avatar.
- `assets/cat_companion.webp`: generated cat artwork rendered in the same room and reward scene as the dog.
- `assets/pet-toys-sprite.svg`: transparent cartoon plush bone, catnip fish, and paw-print yarn ball unlocked together by the one-time toy collection purchase.

### Evaluation files

- `evaluation/e2e.py`: verifies an accepted plan through temporary SQLite storage and a read-only agent query without touching user data.
- `evaluation/run.py`: runs deterministic planning/agent checks and optionally evaluates configured live models, writing reports under `evaluation/results/`.

### Test files

- `tests/helpers.py`: shared Streamlit `AppTest` setup and navigation helpers.
- `tests/test_agent.py`: schedule-agent validation, context, and answer behavior.
- `tests/test_ai_scheduling.py`: model-selected milestone detail and date-range generation, approval, and persistence.
- `tests/test_app.py`: project, task, pet, focus, completion, archive, and end-to-end UI/database workflow tests.
- `tests/test_chat_and_project_controls.py`: chat, project editing, deadline changes, and saved-state behavior.
- `tests/test_model_client.py`: local model client request and error handling.
- `tests/test_onboarding.py`: welcome, plan review, companion selection, and archived-project UI tests.
- `tests/test_planner.py`: planner constraints, fixture validation, and evaluation metrics.
- `tests/test_public_reply.py`: public response parsing and reasoning suppression tests.
- `tests/test_reliability.py`: persistence and failure-recovery checks.
- `tests/test_ui_backend.py`: SQLite lifecycle, task/reward idempotence, focus-session, and project-isolation tests.

## Meaningful changes and bug fixes

- Project completion now counts completed required tasks explicitly, so skipped work is not incorrectly included in the “Tasks complete” total.
- Completion celebration is claimed once in persistent project state and is triggered on the transition from incomplete to complete, avoiding duplicate screens when a task is reopened and completed again.
- The completion screen reports completed tasks out of required tasks alongside milestones and recorded focus duration.
- Archived projects remain outside the active-project list and retain their saved project history, focus sessions, conversations, and pet rewards.
- Product Python modules now live in the `pawgress/` package; the root launcher, database path, fixture path, imports, and tests were updated to match.
- The original logo is displayed unchanged; the generated cat shares the dog scene, reward overlays, reactions, and reduced-motion behavior, while house levels style the pet panel and a one-time decoration purchase reveals the full cartoon toy set.
- Toy ball and house upgrade costs rise by level; the toy collection is a single purchase that reveals all three toys together, with old saved decoration levels still treated as unlocked.
- The pet-house panel now shows the live treat balance, earned/spent totals, reward rules, unlock progress, and visual previews/costs for room upgrades; house levels add a shelf, bunting, and wall lamp to the scene.
- The sidebar spacing, project selector, section navigation, and chat panel follow the supplied pre-PR16 layout reference.
- Task controls were simplified to individual edit/delete actions, four status choices, task search, and sorting by due date or status; the bulk-selection interface was removed.
- Task status can now be changed directly in the row; only task detail editing and deletion are inside the expandable task section.
- Focus controls and timer sit beside the named pet, with inline descriptions and tooltips explaining task selection, recorded duration, and status choices.
- Task and focus presentation are separated into `task_ui.py` and `focus_ui.py`; the app module retains shared callbacks and page routing.
- The welcome screen shows its getting-started steps as a permanent announcement beside dog and cat artwork instead of hiding instructions in a dropdown.
- Active and archived projects appear in compact two-column cards with colored project headings and distinct active/archive labels.
- The model selects milestone count and content while the application assigns milestone dates by evenly dividing the full inclusive project date range; remainder days go to the earliest milestones, and the last milestone ends on the deadline.
- Tasks shifted to fit an evenly assigned milestone keep their estimated durations; the complete schedule is revalidated for dependencies and constraints before review or saving.
- The separate availability/resource expander was removed from project creation; the planner still validates structured constraints supplied by other callers.
- Ordinary plans no longer request verbose per-day work allocations; those allocations remain required when availability or daily-capacity constraints need validation, reducing output size and generation time for typical plans.
- If Ollama reports that a plan was truncated by its output-token limit, the retry raises that limit for the retry only; successful first responses keep their original token budget.
- Task-span repair prompts now state the inclusive start-date formula explicitly, and repeated task/milestone boundary failures report relevant date and duration fixes instead of unrelated capacity or budget alternatives.
- If a generated task falls outside its evenly assigned milestone, generation shifts its due date only enough to fit the existing duration, adjusts its daily work dates by the same amount when present, revalidates, and discloses corrections before saving.
- Dependency-linked tasks are date-ordered after milestone fitting; prerequisites can move earlier only as needed to leave room for dependent work, and schedules that cannot fit are rejected before saving.
- A focus-session status choice now updates both the saved task and the matching status control in the task list.
- Generated Python/test caches and local SQLite files are excluded from Git; no saved database or project data was deleted or migrated.

## Testing outcomes

- Full regression suite: **208 passed**, with **10 subtests passed**.
- The end-to-end flow covers project creation, companion selection, focus recording, task completion, treat rewards, one-time celebration, archive confirmation, and removal from the active list.
- `ruff check .`: passed.
- `ruff format --check .`: passed.
- `python -m compileall -q app.py pawgress evaluation`: passed.
- `assets/logo.png` matches the existing GitHub blob byte-for-byte; UI tests verify cat reactions/decorations, task row selection and completion, and the pet beside an active focus session.

## Remaining known issues

- Cat and dog reactions share CSS motion rather than separate pose artwork for each interaction.
- Creating an AI-generated plan or using live project chat still requires a running, configured Ollama service; the example plan is available offline.
