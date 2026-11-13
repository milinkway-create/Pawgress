# Pawgress workflow and implementation

## Entry and project isolation

Every new browser session starts at Welcome. Its three routes are Create New Project, Active Projects and Archived Projects. Opening a project establishes its ID for navigation and chat. Switching projects never moves a running focus session to another task. No accounts or individual/group collaboration modes are introduced.

New projects choose a dog or cat and a name before generation. Suggested names come from a small curated list (`SAFE_PET_NAMES`); names can be regenerated or replaced. Each approved draft saves its companion with the project. Legacy workspaces are upgraded additively: absent companion metadata is populated from the previous name/room preference, while canonical records remain untouched. Existing SQLite data is never reset.

## Four sections

### Overview

Read-only summary: project goal, deadline, today's local date, task completion percentage/count, milestone completion, earliest unfinished milestone, overdue/upcoming tasks, recent recorded task updates and saved focus sessions. No task status controls or project date editors are included. Project records are re-read on navigation/rerun. The side chat remains available.

### Timeline & Focus

The focus timer is above task execution. A session stores its project/task IDs, original start, current running interval, accumulated active seconds and paused flag. Pause freezes accumulated work; resume starts a new interval. Ending stores wall-clock start/end plus active duration excluding pauses. Countdown zero is a target, not an automatic end. Refreshing or navigating preserves the session. One session per local workspace is supported.

After saving, the user explicitly chooses Completed, In Progress, or Keep Current Status. Ending focus never silently completes a task. Repeated save attempts reuse a completion receipt rather than creating duplicate sessions. Subsecond sessions are rejected.

Task changes use a form callback inside an execution fragment, avoiding a forced full-page rerun for each individual status update. Only the clock refreshes each second; task forms and pet artwork do not re-render on every tick. Bulk updates and milestone completion still rerun the page to synchronize all panels.

Filters: status, milestone, Today/Next 7 days/Overdue/Any date. Sort: deadline, saved priority or completion state. Bulk updates show selected count and require explicit confirmation. Completing a milestone is a confirmed bulk completion of all its tasks; there is no contradictory independent milestone status.

Tasks have no enforced prerequisite locks. Completing later work does not complete earlier work. Blocked is a manual unfinished state. Progress is computed from saved states and dates, not from focus minutes.

### Pet's House

The navigation title uses the saved name. Dog artwork reuses the existing assets; the cat is an inline vector companion. Idle, focusing and celebration/interaction states have accessible labels. Feeding and play produce a temporary happy reaction. Reduce motion disables focusing movement; system reduced-motion preferences also disable CSS celebration movement.

Each distinct task's first completion earns one treat point. Reopening and recompleting cannot duplicate the reward. Two distinct task achievements unlock the ball. Completing every task in a nonempty milestone unlocks the cozy bed. Milestone achievements advance the outside house through three stages. Earned achievements persist after reopening or deleting records; current dashboard completion can decrease while historical unlocks stay earned. New task/milestone IDs are allocated above retained reward IDs to avoid confusing new records with deleted achievements.

Treat points can be spent on feeding (1), toy upgrades (2), house upgrades (3), and decorations (1). Each upgrade has three levels and visible persisted indicators. These are virtual rewards, with no payments. Inside/Outside environment choice, companion name/type, upgrades and reward records are project-specific. The cozy bed is a visible unlock, not an implemented sleeping simulation. Motion is intentionally lightweight rather than a full game animation engine.

### Project Settings

The existing editor preserves IDs/history while editing name, goal, start/deadline, milestone text/dates/reason and task titles/dates. A separate expandable record manager adds/deletes milestones and tasks, reassigns tasks, and stores priorities. New milestones can initially be empty, but a project with an empty milestone is not considered fully complete. Generated plans still require a task in every milestone.

Deletion requires an explicit confirmation explaining that affected focus rows are removed by foreign-key cascades. Deleting a milestone deletes its tasks and their focus records. A record with an active focus session cannot be deleted until the session ends. Whole-project deletion also clears its metadata/receipts/timer and leaves other projects intact. Historical pet achievements remain after task/milestone deletion; deleting the entire project removes its pet state.

Workspace preferences are accessible only here: response tone, default focus target, reduced motion, time zone and local model connection. Focus target is disabled while a timer is active. Model/host/time-zone environment variables retain precedence. The project-specific pet rename is separate from workspace preferences.

## Deadline editing and AI replanning

Manual deadline edits do not silently move tasks. Extending a deadline can keep the current schedule. Shortening it requires adjusting conflicting milestone/task dates before save; invalid changes roll back together.

AI-assisted replanning is a separate opt-in preview:

1. Read a fresh canonical snapshot and capture its signature.
2. Send existing IDs, task states, completed dates and new deadline to the model.
3. Request new dates for all unfinished tasks and every milestone, retaining completed task dates and membership.
4. Validate the proposed dates. No equal-day algorithm or fallback schedule is substituted.
5. Show task before/after dates, proposed milestone ranges, new deadline and explanation.
6. User explicitly approves and applies, or rejects.
7. Applying verifies the snapshot signature; if tasks/dates/focus records changed since preview, require a new proposal.
8. Apply dates atomically without replacing tasks, statuses or completion/focus history.

The proposal may be rejected as infeasible/invalid. The validator does not establish semantic feasibility, dependency correctness, daily capacity, budget or medical appropriateness. Users must review the dates. Replanning changes dates, not the list of deliverables.

## Completion and archiving

A nonempty task set, with every task done and no empty milestone, enables View completion summary. It does not interrupt the user with repeated automatic celebration popups. The summary shows the selected pet, a light celebration, 100%, task/milestone totals, total recorded focus time and start/completion dates. Older completed projects without a recorded completion timestamp are labelled accordingly rather than given an invented date.

Archiving requires confirmation and no active session for that project. Archive is metadata, not deletion: tasks, milestones, focus history, chat, pet and upgrades remain. Archived projects are displayed read-only; mutation methods reject task/project/record/pet edits. The saved celebration can be revisited without reissuing rewards. No unarchive control is introduced in this revision.

## Progress rules

Priority order: no tasks → insufficient data; all tasks done → on track/all complete; unfinished overdue task → behind; passed project deadline with unfinished work → behind; blocked task → at risk; unfinished task due today through three days ahead → at risk; project deadline in that window with unfinished work → at risk; otherwise on track. Percent complete is an unweighted task count. This does not assess whether completed work was on time.

Milestone dates and project durations use inclusive calendar days, including weekends. Deadline is an upper bound; finishing early is explicitly allowed. Milestone detail ranges are Auto (AI decides), Low (3–5), Medium (5–9), High (10+), and As many as useful. More detail receives a larger output budget and may take longer.

## Persistent chat

Chat is on the side throughout the four sections. Desktop layout uses a sticky expandable panel; narrow screens stack it below the content. Archived conversations are display-only.

Every query reads fresh project/task/milestone/focus records with the current local reference date. Recent conversation is bounded. Focus questions have actual saved durations, not just a target countdown. Instructions distinguish zero recorded time from unknown actual work. Repeated historical answers receive one retry without history. Only validated public answer text reaches display/storage; thinking/drafting output stays hidden. There are no write tools, and advice does not update the database.

These measures address observed failure modes but do not prove live qwen3:4b accuracy. Retest old-state answers, follow-ups, missing data and relative dates on the actual demonstration machine.

## Validation and release checks

Run `python -m ruff check .`, `python -m ruff format --check .`, and `python -m pytest tests -q`. Automated tests use temporary databases and explicitly stub model calls. They cover welcome/project creation and review, project-specific pet persistence, readonly Overview, status updates, focus pause/resume/end/post-session confirmation, bulk rollback/isolation, task/milestone CRUD, date rollback, reward reuse prevention, completion/archive guards and AI replan preview/application/stale-state rejection. Historical transport, planner, final-answer and transaction checks remain included.

Browser access from this execution environment could not reach the local preview, so visual screenshot verification and a live local-model demonstration remain manual release checks. Automated Streamlit interaction tests are not a substitute for those checks. No new model latency or accuracy figures are claimed.
