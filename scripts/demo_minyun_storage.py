"""VS Code showcase: persist sample Pawgress rows and inspect them with SQL.

Run from the repository root:

    python3 scripts/demo_minyun_storage.py --reset
    python3 scripts/demo_minyun_storage.py --show

Only the dedicated data/local/minyun_showcase.sqlite3 file is reset. The
normal app database, data/local/pawgress.sqlite3, is never used by this demo.
No model, third-party library, or VS Code SQLite extension is required.
"""

from __future__ import annotations

import argparse
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import sqlite3
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from db import PawgressDB  # noqa: E402
from progress import check_schedule  # noqa: E402


DEMO_DB = ROOT / "data" / "local" / "minyun_showcase.sqlite3"


def create_sample(*, reset: bool) -> None:
    if DEMO_DB.exists():
        if not reset:
            raise SystemExit(
                "The demo database already exists. Use --show to inspect it "
                "or --reset to replace this demo file."
            )
        DEMO_DB.unlink()

    today = date.today()
    first_due = today + timedelta(days=5)
    second_due = today + timedelta(days=10)
    with PawgressDB(DEMO_DB) as db:
        project_id = db.create_project_with_plan(
            goal="Create a five-minute campus documentary",
            deadline=today + timedelta(days=16),
            milestones=[{
                "title": "Research and first edit",
                "due_date": today + timedelta(days=12),
                "tasks": [
                    {"title": "Interview students", "due_date": first_due},
                    {"title": "Edit footage", "due_date": second_due},
                ],
            }],
        )
        interview, editing = db.list_tasks(project_id)
        db.update_task_status(project_id, interview["id"], "done")
        db.update_task_status(project_id, editing["id"], "blocked")

        # Synthetic focus time illustrates that a session does not complete a task.
        end = datetime.now(timezone.utc).replace(microsecond=0)
        db.record_focus_session(
            project_id, editing["id"], end - timedelta(minutes=25), end
        )

    print("Created synthetic sample; the writing connection is now closed.")
    show_saved_values()


def show_saved_values() -> None:
    if not DEMO_DB.is_file():
        raise SystemExit("No demo database yet. Run this script with --reset first.")

    print(f"\nSQLite file: {DEMO_DB}")
    print("Actual saved rows, queried after reopening the file:")
    queries = (
        ("projects", "SELECT id, goal, deadline FROM projects ORDER BY id"),
        ("milestones", "SELECT id, project_id, title, due_date FROM milestones ORDER BY id"),
        ("tasks", "SELECT id, project_id, title, due_date, status, completed_at FROM tasks ORDER BY id"),
        ("focus_sessions", "SELECT id, project_id, task_id, duration_seconds FROM focus_sessions ORDER BY id"),
    )
    # A read-only connection proves these values really exist in the SQLite file.
    with closing(sqlite3.connect(f"{DEMO_DB.resolve().as_uri()}?mode=ro", uri=True)) as sql:
        sql.row_factory = sqlite3.Row
        for name, statement in queries:
            print(f"\n{name}:")
            for row in sql.execute(statement):
                print(" ", dict(row))

    with PawgressDB(DEMO_DB) as db:
        projects = db.list_projects()
        if len(projects) != 1:
            raise RuntimeError("Expected exactly one project in the dedicated demo file")
        result = check_schedule(db, projects[0]["id"], as_of=date.today())
    print(
        f"\nprogress.py result: {result['status']} | "
        f"{result['percent_complete']}% complete"
    )
    print("Reason:", result["reason"])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--reset", action="store_true", help="recreate only the dedicated showcase database")
    mode.add_argument("--show", action="store_true", help="reopen and print stored SQLite rows")
    args = parser.parse_args()
    if args.reset:
        create_sample(reset=True)
    else:
        show_saved_values()


if __name__ == "__main__":
    main()
