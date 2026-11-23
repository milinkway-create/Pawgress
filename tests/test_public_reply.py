"""Only validated final text may cross the model/UI/storage boundary."""

import json

import pytest

from pawgress.agent import AgentError, ask_project_agent
from pawgress.model_client import OllamaClient
from pawgress.public_reply import decode_answer, public_text
from tests.helpers import run_app, send_chat
from tests.test_chat_and_project_controls import saved_workspace as saved_workspace
from tests.test_model_client import endpoint

DRAFT = """We are given the user's questions:
1. What should I focus on next?
From the verified_context we have the next task.
Let's draft:
Proposed response:
- **Next step:** Research license requirements.

Check word count: 60 words.
"""


@pytest.mark.parametrize(
    "text,expected",
    [
        ("<think>hidden</think>- Do the task.", "- Do the task."),
        (
            "<analysis>hidden</analysis>**Next step**\nWrite a draft.",
            "**Next step**\nWrite a draft.",
        ),
        ("<reasoning><think>hidden</think>hidden</reasoning>Final text.", "Final text."),
        ("<think>unfinished secret", ""),
        ("hidden with missing opener</think>- Final response.", "- Final response."),
        (DRAFT, ""),
        ("We are given a question.\nFinal answer:\n- Write a draft.", "- Write a draft."),
        (
            "- Research license requirements.\n- Write a checklist.",
            "- Research license requirements.\n- Write a checklist.",
        ),
    ],
)
def test_legacy_text_hides_reasoning_without_guessing_a_final_answer(text, expected):
    assert public_text(text) == expected


def test_final_envelope_is_strict_and_strips_tagged_reasoning_inside_answer():
    assert (
        decode_answer(json.dumps({"answer": "<think>private</think>- Final only."}))
        == "- Final only."
    )
    for raw in [
        DRAFT,
        '{"answer":"unfinished',
        json.dumps({"answer": DRAFT}),
        json.dumps({"thinking": "private", "answer": "Public"}),
    ]:
        with pytest.raises(ValueError):
            decode_answer(raw)


def test_final_reply_hides_internal_task_id_annotation():
    raw = json.dumps(
        {
            "answer": "Your first task is to define project scope and deliverables "
            "(task_id: 245). It is due today."
        }
    )
    assert decode_answer(raw) == (
        "Your first task is to define project scope and deliverables. It is due today."
    )
    assert public_text("Start **Define scope** (task_id: 245) today.") == (
        "Start **Define scope** today."
    )


def test_raw_split_think_stream_and_separate_reasoning_field_never_reach_display():
    frames = [
        {
            "message": {
                "role": "assistant",
                "thinking": "private reasoning field",
                "content": "<thi",
            },
            "done": False,
        },
        {"message": {"role": "assistant", "content": "nk>hidden draft</think>"}, "done": False},
        {
            "message": {
                "role": "assistant",
                "content": json.dumps({"answer": "- Start the brief."}),
            },
            "done": False,
        },
        {"message": {"role": "assistant", "content": ""}, "done": True, "done_reason": "stop"},
    ]
    body = b"\n".join(json.dumps(frame).encode() for frame in frames) + b"\n"
    visible = []
    with endpoint(body) as (host, requests):
        result = ask_project_agent(
            "at-risk", "what next?", client=OllamaClient(host=host), on_token=visible.append
        )
    assert visible == [result["answer"]]
    assert "hidden" not in result["answer"] and "private" not in result["answer"]
    assert requests[0]["think"] is False
    assert requests[0]["format"]["required"] == ["answer"]
    assert requests[0]["format"]["additionalProperties"] is False


def test_unmarked_drafting_is_buffered_and_retried_before_any_display():
    visible, calls = [], []

    class Client:
        last_metrics = {"done_reason": "stop"}

        def chat(self, **kwargs):
            calls.append(kwargs)
            assert visible == []
            kwargs["on_progress"]({"text": DRAFT})
            assert visible == []
            return {
                "content": json.dumps(
                    {"answer": DRAFT if len(calls) == 1 else "- Start the brief."}
                )
            }

    result = ask_project_agent("at-risk", "what next?", client=Client(), on_token=visible.append)
    assert result["model_requests"] == 2
    assert visible == [result["answer"]]
    assert "Start the brief" in result["answer"]


def test_drafting_only_never_becomes_a_partial_answer():
    visible = []

    class Client:
        last_metrics = {"done_reason": "length"}

        def chat(self, **kwargs):
            kwargs["on_progress"]({"text": "<think>private unclosed"})
            return {"content": "<think>private unclosed"}

    with pytest.raises(AgentError, match="usable final answer"):
        ask_project_agent("at-risk", "what next?", client=Client(), on_token=visible.append)
    assert visible == []


def test_saved_legacy_drafting_is_hidden_and_new_storage_accepts_only_final_text(saved_workspace):
    ws, pid = saved_workspace
    with ws._write() as db:
        ws._put(
            db,
            f"project:{pid}:chat",
            [{"role": "assistant", "content": DRAFT, "activity": {"events": []}}],
        )
    assert ws.chat_history(pid)[0]["content"] == "- **Next step:** Research license requirements."
    with pytest.raises(ValueError, match="final assistant answer"):
        ws.append_chat(pid, "assistant", DRAFT)
    ws.append_chat(
        pid, "assistant", "<think>hidden</think>- Start your checklist.", activity={"events": []}
    )
    app = run_app()
    assert not app.exception
    rendered = "\n".join(m.value for m in app.markdown)
    assert "Start your checklist" in rendered
    assert "We are given" not in rendered and "hidden" not in rendered
    assert not any(e.label == "How this answer was checked" for e in app.expander)


def test_chat_ui_and_storage_only_receive_final_result(saved_workspace, monkeypatch):
    ws, pid = saved_workspace
    calls = []

    def chat(self, **kwargs):
        calls.append(kwargs)
        kwargs["on_progress"](
            {"text": "<think>We are given a question. Let's draft privately.</think>"}
        )
        content = json.dumps(
            {"answer": "- **Next step:** Identify license requirements.\n- Start a checklist."}
        )
        kwargs["on_progress"]({"text": content})
        return {"content": "<think>private drafting notes</think>" + content}

    monkeypatch.setattr(OllamaClient, "chat", chat)
    app = run_app()
    send_chat(app, "what is my next step")
    assert not app.exception
    assert len(calls) == 1
    reply = ws.chat_history(pid)[-1]["content"]
    assert reply.startswith("- **Next step:**")
    assert "think" not in reply and "private" not in reply and "answer" not in reply
    rendered = "\n".join(item.value for item in app.markdown)
    assert "Identify license requirements" in rendered
    assert "We are given" not in rendered and "drafting notes" not in rendered
