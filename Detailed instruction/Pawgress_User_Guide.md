# Pawgress: Detailed User Guide

# Welcome to Pawgress

Pawgress is a local-first project planner that helps you turn a goal into milestones and tasks. You can work with a focus timer, ask a project assistant questions about saved project information, and care for a virtual dog or cat as you make progress.

Pawgress uses Streamlit for its interface, Qwen3:4b through Ollama for AI planning and chat, and a local SQLite database to save project information. Generated plans and assistant answers can contain errors. Review dates, dependencies, and advice before relying on them.

# Installation and launch

For full setup and troubleshooting, see the [repository README](../README.md#installation-and-launch).

1. Install Python 3.11 or newer, Git, and Ollama.
2. Clone the repository and open its directory. Access to the private repository requires GitHub permission.
3. Create and activate a Python virtual environment, then install the application dependencies:

~~~bash
python -m pip install -r requirements.txt
~~~

4. Start Ollama and download the model:

~~~bash
ollama pull qwen3:4b
ollama list
~~~

5. From the repository root, launch the application:

~~~bash
streamlit run app.py
~~~

6. Open the local URL printed in the terminal, usually http://localhost:8501. Keep Ollama running while using AI planning and chat.

The built-in example plan lets you explore the interface without generating a plan through the model. A model connection is required for live AI features.

# Welcome and project selection

The welcome page provides getting-started guidance and access to projects.

- Start a new project to create a plan and choose a companion.
- Open an active project to continue working.
- Open an archived project to view its saved history. Archived projects are read-only.
- Use the project selector or return to the welcome screen to switch projects.

Each project has its own saved tasks, focus history, conversation, pet, and rewards. Check the project name before making changes.

# Create and review a project plan

1. Choose the option to start a new project.
2. Select a dog or cat and enter a pet name. You can also ask the application to suggest another name.
3. Enter a project name and describe your goal.
4. Select the project start date and final deadline.
5. Choose a milestone detail preference. Provide any other information requested by the form.
6. Generate the plan and wait for the local model to respond. The first request can take longer while the model loads.
7. Review the project name, milestone windows, tasks, and dates. Check that the tasks make sense for your goal and that prerequisite work is scheduled appropriately.
8. Make any changes available on the review screen, confirm that you have reviewed the plan, and save it. Use **Discard draft** if you do not want to continue.

A generated plan is a proposal. It is saved only after you approve it. Pawgress validates scheduling rules, but validation cannot guarantee that every task is useful or realistic. If a plan cannot be validated, review the error and try adjusting the goal, dates, or milestone preference.

# Navigate an active project

The project sidebar offers these sections:

| Section | What you can do |
|---|---|
| **Overview** | Read the project summary, progress, current milestone, and task information. |
| **Timeline & Focus** | Manage tasks and use the focus timer. |
| **[Pet name]'s House** | View your companion, treats, unlocks, and decorations. |
| **Project Settings** | Edit project information and planning details and access preferences. |

The project assistant is available alongside the project interface. Use the project selector to switch between saved projects.

# Overview and progress

Open **Overview** to see a read-only summary of the project. It includes the current milestone, upcoming or overdue tasks, recently updated tasks, and progress information.

The schedule assessment describes whether work appears on track, at risk, or behind according to the application's saved schedule and task information. Use it as a guide and review the underlying tasks and dates. To make changes, go to **Timeline & Focus** or **Project Settings**.

# Manage tasks

1. Open **Timeline & Focus** and find the task list.
2. Use search or sorting to locate a task by name, deadline, or status.
3. Change a task's status using the control in its row.
4. Expand a task to edit its name or deadline, or to delete it. Follow the on-screen confirmation before deleting.
5. Review the updated list and project overview to check that the change is reflected.

Complete tasks when the work is actually finished. Reopening a completed task lets you change its status, but does not earn another first-completion treat.

# Use the focus timer

1. In **Timeline & Focus**, select the task you want to work on.
2. Set or select the focus target using the available controls.
3. Start the timer. Your pet appears alongside the focus panel.
4. Pause or resume the session as needed, or end the session when you finish.
5. Choose the available task-status option after ending the session, if you want to update progress.
6. Review the recorded session in the focus history.

Focus history records time spent on work; it does not itself complete a task. Recorded duration excludes pauses and can differ from the timer target. The application indicates an active session and provides a way to return to it when navigating.

# Care for your pet

Open **[Pet name]'s House** to see the companion, treat balance, unlock progress, and available items.

- Completing a task for the first time earns one treat.
- Feeding costs a treat; the application displays the current balance.
- You can play with the pet and review the items available for its room.
- House and toy upgrades show their costs in the application. The cozy bed becomes available for redemption after completing a milestone.
- A one-time toy collection unlocks the displayed collection together.
- The pet has baby, youth, and grown stages. Progress toward growth is connected to completed project work; focus sessions record effort but do not automatically complete tasks.

Check the displayed unlock conditions and costs before redeeming an item. Earned rewards are associated with the selected project.

# Ask the project assistant

1. Open an active project and locate the chat panel.
2. Ask a question about the saved project. For example:
   - “What should I work on next?”
   - “Which tasks are overdue?”
   - “How much focus time have I recorded?”
3. Read the response and compare important details against the project overview, task list, or focus history.
4. If a reply is incomplete and the app offers **Continue reply**, use it to request the rest. If a request fails, use the available retry option.

The assistant uses selected-project information to answer questions. It can make mistakes and should not be treated as proof that a task or database record was changed. Use the application controls to manage saved work. Ollama and a configured model must be available for live chat.

# Edit project settings and dates

Open **Project Settings** to review and manage project information and planning details. Depending on the operation, the screen provides controls to edit saved content, task or milestone details, and project dates.

For deadline changes, review the proposed schedule and any changes to task and milestone dates. Approve a proposal only when you are satisfied; a preview does not save changes by itself. The app validates dates and dependencies and may reject schedules that cannot satisfy the rules.

Project deletion requires confirmation. Check the project name and confirmation message before deleting.

# Workspace preferences

Open **Workspace preferences** to adjust the settings shown by the application, including the focus target, motion preference, time zone, Ollama address, and model name.

To check AI availability:

1. Confirm that Ollama is running and the intended model has been downloaded.
2. Verify the Ollama address and model name in the preferences.
3. Select **Check model connection** and follow the result shown on screen.

Your time zone affects displayed session times and daily progress checks. Keep the model name set to `qwen3:4b` when using the project's default model.

# Complete and archive a project

When all required tasks are complete, Pawgress presents a completion summary with project progress and the companion. Review the summary and select the archive confirmation if you want to archive the project.

Archived projects no longer appear in the active-project list. You can open them from the archived-project list to review their saved records, focus history, conversation, and pet progress. They are read-only.

# Local storage and troubleshooting

Projects are saved locally in `data/local/pawgress.sqlite3`. The database is excluded from Git, so sharing the repository does not share saved project data. Back up the database separately if you need to preserve it.

| Problem | What to check |
|---|---|
| The app does not start | Activate the virtual environment, install the dependencies, and run the launch command from the repository root. |
| The model cannot connect | Start Ollama, check the configured address and model name, and run `ollama list` to confirm the model is installed. |
| Planning takes a long time | The model runs locally; the first request may include model loading. Processing time depends on the computer and request. |
| A plan is rejected | Read the validation message; reconsider the deadline, task requirements, and milestone preference before retrying. |
| Chat gives an incorrect answer | Check the selected project and verify claims against saved tasks, dates, and focus history. |
| A project is missing | Check whether it is archived and whether the app is using the expected local database. |

# Application workflow video

**Video link:** To be added by the project team.

The video can demonstrate project creation, plan review and saving, task updates, a focus session, pet rewards, project chat, and the completion or archive workflow.
