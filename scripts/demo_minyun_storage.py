"""VS Code showcase: save a realistic Pawgress plan and export its SQL rows.

Run from the repository root:

    python3 -m scripts.demo_minyun_storage --reset
    python3 -m scripts.demo_minyun_storage --show

Only the dedicated data/local/minyun_showcase.sqlite3 file is reset. The
normal app database, data/local/pawgress.sqlite3, is never used by this demo.
No model, third-party library, or VS Code SQLite extension is required.
"""

from __future__ import annotations

import argparse
import csv
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from db import PawgressDB
from progress import check_schedule

ROOT = Path(__file__).resolve().parents[1]

DEMO_DB = ROOT / "data" / "local" / "minyun_showcase.sqlite3"
DEMO_CSV = ROOT / "data" / "local" / "minyun_showcase_tasks.csv"


def create_sample(*, reset: bool) -> None:
    if DEMO_DB.exists():
        if not reset:
            raise SystemExit(
                "The demo database already exists. Use --show to inspect it "
                "or --reset to replace this demo file."
            )
        DEMO_DB.unlink()

    today = date.today()
    with PawgressDB(DEMO_DB) as db:
        project_id = db.create_project_with_plan(
            goal="Create a five-minute campus documentary",
            deadline=today + timedelta(days=21),
            milestones=[
                {
                    "title": "Research and interviews",
                    "due_date": today + timedelta(days=7),
                    "tasks": [
                        {
                            "title": "Define story angle",
                            "due_date": today + timedelta(days=2),
                            "estimated_minutes": 45,
                        },
                        {
                            "title": "Interview students",
                            "due_date": today + timedelta(days=4),
                            "estimated_minutes": 90,
                        },
                        {
                            "title": "Collect filming permissions",
                            "due_date": today + timedelta(days=6),
                            "estimated_minutes": 60,
                        },
                    ],
                },
                {
                    "title": "Production and edit",
                    "due_date": today + timedelta(days=14),
                    "tasks": [
                        {
                            "title": "Record campus footage",
                            "due_date": today + timedelta(days=9),
                            "estimated_minutes": 120,
                        },
                        {
                            "title": "Edit footage",
                            "due_date": today + timedelta(days=11),
                            "estimated_minutes": 180,
                        },
                        {
                            "title": "Create captions",
                            "due_date": today + timedelta(days=13),
                            "estimated_minutes": 75,
                        },
                    ],
                },
                {
                    "title": "Review and submit",
                    "due_date": today + timedelta(days=21),
                    "tasks": [
                        {
                            "title": "Get class feedback",
                            "due_date": today + timedelta(days=17),
                            "estimated_minutes": 60,
                        },
                        {
                            "title": "Export final video",
                            "due_date": today + timedelta(days=20),
                            "estimated_minutes": 45,
                        },
                    ],
                },
            ],
        )
        tasks_by_title = {task["title"]: task["id"] for task in db.list_tasks(project_id)}
        for title in ("Define story angle", "Interview students", "Collect filming permissions"):
            db.update_task_status(project_id, tasks_by_title[title], "done")
        db.update_task_status(project_id, tasks_by_title["Record campus footage"], "in_progress")

        before_block = check_schedule(db, project_id, as_of=today)
        db.update_task_status(project_id, tasks_by_title["Edit footage"], "blocked")

        # Synthetic focus time illustrates that sessions do not complete tasks.
        end = datetime.now(timezone.utc).replace(microsecond=0)
        for title, minutes in (
            ("Define story angle", 20),
            ("Record campus footage", 45),
            ("Edit footage", 35),
        ):
            db.record_focus_session(
                project_id, tasks_by_title[title], end - timedelta(minutes=minutes), end
            )

    print("Created synthetic sample; the writing connection is now closed.")
    print(
        f"Before blocking a task: {before_block['status']} | "
        f"{before_block['percent_complete']}% complete"
    )
    show_saved_values()


def show_saved_values() -> None:
    if not DEMO_DB.is_file():
        raise SystemExit("No demo database yet. Run this script with --reset first.")

    with PawgressDB(DEMO_DB) as db:
        projects = db.list_projects()
        if len(projects) != 1:
            raise RuntimeError("Expected exactly one project in the dedicated demo file")
        today = date.today()
        result = check_schedule(db, projects[0]["id"], as_of=today)
        future = check_schedule(db, projects[0]["id"], as_of=today + timedelta(days=12))

    print(f"\nSQLite file: {DEMO_DB}")
    print("Actual saved rows, queried after reopening the file:")
    queries = (
        ("projects", "SELECT id, goal, deadline FROM projects ORDER BY id"),
        ("milestones", "SELECT id, project_id, title, due_date FROM milestones ORDER BY id"),
        (
            "tasks",
            "SELECT id, project_id, title, due_date, status, completed_at FROM tasks ORDER BY id",
        ),
        (
            "focus_sessions",
            "SELECT id, project_id, task_id, duration_seconds FROM focus_sessions ORDER BY id",
        ),
    )
    # A read-only connection proves these values really exist in the SQLite file.
    with closing(sqlite3.connect(f"{DEMO_DB.resolve().as_uri()}?mode=ro", uri=True)) as sql:
        sql.row_factory = sqlite3.Row
        for name, statement in queries:
            print(f"\n{name}:")
            for row in sql.execute(statement):
                print(" ", dict(row))
        export_tasks_csv(sql, result)
    print(f"\nprogress.py result: {result['status']} | {result['percent_complete']}% complete")
    print("Reason:", result["reason"])
    print(f"Simulated 12 days later: {future['status']} | {future['percent_complete']}% complete")
    print("Reason:", future["reason"])
    print(f"CSV export from these stored rows: {DEMO_CSV}")


def export_tasks_csv(sql: sqlite3.Connection, progress: dict) -> None:
    """Flatten saved project, milestone, task and focus rows into one sheet."""
    rows = sql.execute(
        """SELECT p.goal AS project_goal, p.deadline AS project_deadline,
                  m.title AS milestone, m.due_date AS milestone_due,
                  t.id AS task_id, t.title AS task, t.due_date AS task_due,
                  t.status AS task_status, t.estimated_minutes,
                  t.completed_at AS completed_at_utc,
                  COALESCE(f.duration_seconds, 0) / 60.0 AS focus_minutes
           FROM tasks AS t
           JOIN projects AS p ON p.id = t.project_id
           JOIN milestones AS m ON m.id = t.milestone_id
           LEFT JOIN (
               SELECT task_id, SUM(duration_seconds) AS duration_seconds
               FROM focus_sessions GROUP BY task_id
           ) AS f ON f.task_id = t.id
           ORDER BY m.position, t.position, t.id"""
    ).fetchall()
    if not rows:
        raise RuntimeError("The showcase database contains no saved tasks")
    # The CSV is a view of SQLite values. It is regenerated on each --show.
    fieldnames = [
        *rows[0].keys(),
        "assessment_as_of",
        "progress_status",
        "percent_complete",
        "status_reason",
    ]
    with DEMO_CSV.open("w", encoding="utf-8-sig", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    **dict(row),
                    "assessment_as_of": progress["as_of"],
                    "progress_status": progress["status"],
                    "percent_complete": progress["percent_complete"],
                    "status_reason": progress["reason"],
                }
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--reset", action="store_true", help="recreate only the dedicated showcase database"
    )
    mode.add_argument("--show", action="store_true", help="reopen and print stored SQLite rows")
    args = parser.parse_args()
    if args.reset:
        create_sample(reset=True)
    else:
        show_saved_values()


if __name__ == "__main__":
    main()
