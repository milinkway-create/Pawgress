"""Optional fixture demo: python -m scripts.agent_demo (run from repo root)."""

import argparse
import json
import sys

from agent import AgentError, OllamaClient, ask_project_agent, check_schedule


def main():
    parser = argparse.ArgumentParser(description="Pawgress read-only agent demo")
    parser.add_argument(
        "--project", default="at-risk", help="on-track, at-risk, behind, or a missing ID"
    )
    parser.add_argument(
        "--question", default="How is my project doing, and what should I focus on next?"
    )
    parser.add_argument("--model", default=None, help="Default: PAWGRESS_MODEL or qwen3:4b")
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument(
        "--inspect", action="store_true", help="Inspect synthetic fixture only; makes NO model call"
    )
    parser.add_argument(
        "--doctor", action="store_true", help="Check Ollama and list installed models"
    )
    parser.add_argument("--json", action="store_true", help="Output machine-readable result")
    parser.add_argument(
        "--tool-protocol",
        action="store_true",
        help="Explicitly evaluate the original two-request model/tool protocol",
    )
    args = parser.parse_args()
    client = OllamaClient(timeout=args.timeout)
    try:
        if args.doctor:
            tags = client.request("/api/tags")
            print(
                json.dumps(
                    {
                        "ollama_reachable": True,
                        "models": [m["name"] for m in tags.get("models", [])],
                    },
                    indent=2,
                )
            )
            return 0
        if args.inspect:
            result = {
                "mode": "fixture_inspection_only",
                "model_called": False,
                "result": check_schedule(args.project),
            }
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result["result"]["ok"] else 1
        if not args.json:
            print("Pawgress | REAL Ollama model + SYNTHETIC project snapshot", flush=True)
            print("Checking the selected project. No data will be changed.\n", flush=True)
        result = ask_project_agent(
            args.project,
            args.question,
            client=client,
            model=args.model,
            fast_context=not args.tool_protocol,
        )
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print("AGENT ACTIVITY")
            print(json.dumps(result["activity"], ensure_ascii=False, indent=2))
            print("\nANSWER\n" + result["answer"])
            if result.get("truncated"):
                print("\nPartial answer: the model reached its output limit.")
            print(f"\nModel: {result['model']} | Time: {result['elapsed_seconds']}s")
        return 0
    except AgentError as exc:
        print(
            json.dumps(
                {"error": exc.code, "message": str(exc), "activity": exc.activity},
                ensure_ascii=False,
                indent=2,
            ),
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
