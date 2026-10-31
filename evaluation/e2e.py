"""Verify measured live planning output → SQLite → blocked task → real agent.

Run after evaluation.run --live. Uses a temporary workspace, never user data.
"""
import argparse
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from agent_demo.agent import OllamaClient, ask_project_agent
from ui_backend import Workspace
from evaluation.run import DEADLINE, START


def verify(report_path, model, host):
    report = json.loads(Path(report_path).read_text())
    if report['live']['model'] != model:
        raise ValueError('Use the same model as the planning report.')
    plan = next(row['plan'] for row in report['live']['planning_cases']
                if row['arm'] == 'engineered' and row['metrics']['no_past_dates'])
    with TemporaryDirectory() as folder:
        ws = Workspace(Path(folder) / 'e2e.sqlite3')
        pid = ws.save_plan('Live evaluated project', DEADLINE, plan, draft_token='e2e', source='ai')
        tid = ws.snapshot(pid)['tasks'][0]['id']
        ws.update_task(pid, tid, 'blocked')
        before = ws.snapshot(pid)
        expected = ws.assessment(pid, as_of=START)['status']
        result = ask_project_agent(str(pid), 'Which task is blocked? Explain my current status and suggest one next action.',
                                   schedule_reader=lambda value: ws.schedule_reader(value, as_of=START),
                                   client=OllamaClient(host=host, timeout=180, num_thread=4), model=model)
        checks = {
            'plan_saved_and_read_back': before['project']['plan_source'] == 'ai' and bool(before['tasks']),
            'tool_used_real_database': result['schedule']['data_source'] == 'team_database',
            'status_matches_saved_facts': result['schedule']['status'] == expected,
            'blocked_task_preserved': any(t['task_id'] == str(tid) and t['status'] == 'blocked' for t in result['schedule']['tasks']),
            'project_unchanged_after_chat': before == ws.snapshot(pid),
        }
        return {'checks': checks, 'all_passed': all(checks.values()), 'result': result,
                'limits': 'Synthetic goal in a temporary real SQLite workspace. Human answer-quality review still required.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', default='evaluation/live-results.json')
    parser.add_argument('--model', default='qwen3:4b')
    parser.add_argument('--host', default='http://127.0.0.1:11434')
    parser.add_argument('--output', default='evaluation/e2e-results.json')
    args = parser.parse_args()
    result = verify(args.input, args.model, args.host)
    Path(args.output).write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n')
    print(json.dumps(result['checks']))
    if not result['all_passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
