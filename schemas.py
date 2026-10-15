
class Project:
    def __init__(self, goal, deadline, id=None):
        self.id = id
        self.goal = goal
        self.deadline = deadline
    def __repr__(self):
        text = "Project("
        text = text + "id=" + str(self.id) + ", "
        text = text + "goal=" + repr(self.goal) + ", "
        text = text + "deadline=" + repr(self.deadline)
        text = text + ")"
        return text
        
class Milestone:
    def __init__(self, project_id, title, due_date, id=None):
        self.id = id
        self.project_id = project_id
        self.title = title
        self.due_date = due_date
    def __repr__(self):
        text = "Milestone("
        text = text + "id=" + str(self.id) + ", "
        text = text + "project_id=" + str(self.project_id) + ", "
        text = text + "title=" + repr(self.title) + ", "
        text = text + "due_date=" + repr(self.due_date)
        text = text + ")"
        return text
        
class Task:
    def __init__(self, milestone_id, title, due_date, status="not_started", id=None):
        self.id = id
        self.milestone_id = milestone_id
        self.title = title
        self.due_date = due_date
        self.status = status
    def __repr__(self):
        text = "Task("
        text = text + "id=" + str(self.id) + ", "
        text = text + "milestone_id=" + str(self.milestone_id) + ", "
        text = text + "title=" + repr(self.title) + ", "
        text = text + "due_date=" + repr(self.due_date) + ", "
        text = text + "status=" + repr(self.status)
        text = text + ")"
        return text
    
class FocusSession:
    def __init__(self, task_id, duration_time, id=None):
        self.id = id
        self.task_id = task_id
        self.duration_time = duration_time
    def __repr__(self):
        text = "FocusSession("
        text = text + "id=" + str(self.id) + ", "
        text = text + "task_id=" + str(self.task_id) + ", "
        text = text + "duration_time=" + str(self.duration_time)
        text = text + ")"
        return text
        
class ProgressAssessment:
    def __init__(self, project_id, status, reason):
        self.project_id = project_id
        self.status = status
        self.reason = reason
    def __repr__(self):
        text = "ProgressAssessment("
        text = text + "project_id=" + str(self.project_id) + ", "
        text = text + "status=" + repr(self.status) + ", "
        text = text + "reason=" + repr(self.reason)
        text = text + ")"
        return text


if __name__ == "__main__":
    project = Project(
        goal="Finish our class documentary by November 30",
        deadline="2025-11-30",
    )

    milestone = Milestone(
        project_id=1,
        title="Complete the first video draft",
        due_date="2025-11-15",
    )

    task = Task(
        milestone_id=1,
        title="Interview two students",
        due_date="2025-11-05",
        status="not_started",
    )

    session = FocusSession(
        task_id=1,
        duration_time=25,
    )

    assessment = ProgressAssessment(
        project_id=1,
        status="at_risk",
        reason="Interview task is due soon and still not started.",
    )

    print("Project:", project)
    print("Milestone:", milestone)
    print("Task:", task)
    print("FocusSession:", session)
    print("ProgressAssessment:", assessment)
