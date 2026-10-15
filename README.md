# Pawgress
A customizable AI PM product that turns goals into plans and adapts them as work changes.

Complete Process
Ente a goal → Get an AI plan → Work with the pet during a focus session → Check basic progress


# Function
- Input project ids, goals, and deadlines
- Call the local Ollama model to generate milestones and tasks
- Review the AI-generated plan on the interface, confirm and save it
- Save the plan to the local SQLite database, and it will remain after restarting the application
- Display a timeline and allow updating the task status
- Start/End focused sessions, and the pet's status will change accordingly
- Calculate progress based on the saved date and task status: on track / at risk / behind


# Document Instruction
schemas.py: Define the shared fields for Project, Milestone, Task, and FocusSession. Agree on this before parallel feature work.
db.py: Create local SQLite tables; save and read projects, tasks, and focus sessions.
planner.py: Send goal/deadline to Ollama; receive structured tasks and milestones; reject invalid dates.
app.py: Goal form, plan review, saved timeline, task controls, and focus buttons.
assets.py: Simple original pet states: idle, focusing, and session finished.
progress.py: Calculate and explain basic “on track / at risk / behind” status from saved tasks and dates.
agent.py: Let the model request one read-only schedule-checking Python tool.
data/fixtures/tests/: Synthetic project examples, expected outcomes, and measured results.


# Data Format

All field definitions can be found in 'schemas.py'.
## Project
- "id": Identifier, set to 'None' when a new record is created
- "goal": Project objective
- "deadline": Project deadline, in the format "YYYY-MM-DD"

## Milestone
- "id": Identifier, set to 'None' when creating a new one
- "project_id": To which project it belongs
- "title": Milestone title
- "due_date": Milestone deadline, in format "YYYY-MM-DD"

## Task
- "id": Identifier, set to 'None' when creating a new entry
- "milestone_id": Which milestone it belongs to
- "title": Task title
- "due_date": Task deadline, in format "YYYY-MM-DD"
- "status": Task status, can only be "not_started", "in_progress", or "completed"

## FocusSession
- "id": Identifier, set to 'None' when newly created
- "task_id": Associated with which task
- "duration_time": Concentration duration (in minutes)

## ProgressAssessment
- "project_id": Identify which project
- "status": Progress status, can only be "on_track" / "at_risk" / "behind"
- "reason": The reason for this status

## Relationship
- A Project has multiple Milestones.
- A Milestone has multiple Tasks.
- A Task have multiple FocusSessions.
- A Project has one ProgressAssessment.
- "Milestone.project_id" points to "Project.id"
- "Task.milestone_id" points to "Milestone.id"
- "FocusSession.task_id" points to "Task.id"
- "ProgressAssessment.project_id" points to "Project.id"

## 
- The task status can only be "not_started", "in_progress", or "completed"
- The progress status can only be "on_track", "at_risk", or "behind"
- Dates should be uniformly in the format "YYYY-MM-DD"
- The "id" is not passed when creating a new record; it is assigned by the database after the record is saved to the database.