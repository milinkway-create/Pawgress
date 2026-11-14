"""Exercise the actual shared HTTP transport against a local test server."""

import json
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from pawgress.agent import ask_project_agent
from pawgress.model_client import ModelError, OllamaClient, normalize_host


@contextmanager
def endpoint(body, status=200):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(status)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", requests
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_shared_transport_handles_format_tools_and_cpu_options_without_mutating_input():
    response = {"message": {"role": "assistant", "content": '{"milestones": []}'}}
    options = {"temperature": 0}
    with endpoint(json.dumps(response).encode()) as (host, requests):
        client = OllamaClient(host=host, num_thread=4)
        actual = client.chat(
            model="test",
            messages=[],
            format={"type": "object"},
            tools=[{"type": "function"}],
            options=options,
        )
    assert actual == response["message"]
    assert options == {"temperature": 0}
    assert requests[0]["format"] == {"type": "object"}
    assert requests[0]["tools"] == [{"type": "function"}]
    assert requests[0]["options"] == {"temperature": 0, "num_thread": 4}
    assert requests[0]["think"] is False
    assert requests[0]["stream"] is False


@pytest.mark.parametrize(
    "body,status,code",
    [
        (b"private response data", 404, "model_http_error"),
        (b"not json", 200, "invalid_model_response"),
        (b'{"message":{"role":"user"}}', 200, "invalid_model_response"),
    ],
)
def test_transport_failures_are_actionable_and_hide_server_body(body, status, code):
    with endpoint(body, status) as (host, _), pytest.raises(ModelError) as caught:
        OllamaClient(host=host).chat(model="test", messages=[])
    assert caught.value.code == code
    assert "private response data" not in str(caught.value)


@pytest.mark.parametrize(
    "host", ["", "http://", "ftp://localhost", "http://local host", "http://localhost:bad"]
)
def test_invalid_hosts_rejected_before_network_request(host):
    with pytest.raises(ValueError):
        normalize_host(host)


def test_streamed_chat_joins_complete_json_and_reports_real_progress():
    frames = [
        {"message": {"role": "assistant", "content": '{"milestones":'}, "done": False},
        {"message": {"role": "assistant", "content": "[]}"}, "done": False},
        {
            "message": {"role": "assistant", "content": ""},
            "done": True,
            "done_reason": "stop",
            "eval_count": 15,
            "load_duration": 1000,
        },
    ]
    body = b"\n".join(json.dumps(f).encode() for f in frames) + b"\n"
    updates = []
    with endpoint(body) as (host, requests):
        client = OllamaClient(host=host)
        result = client.chat(model="test", messages=[], stream=True, on_progress=updates.append)
    assert result["content"] == '{"milestones":[]}'
    assert requests[0]["stream"] is True
    assert requests[0]["keep_alive"] == "15m"
    assert updates[-1]["characters"] == len(result["content"])
    assert client.last_metrics["eval_count"] == 15


def test_actual_length_finished_http_stream_preserves_labeled_chat_content():
    frames = [
        {
            "message": {
                "role": "assistant",
                "content": json.dumps({"answer": "**Next step**\nWrite your draft."}),
            },
            "done": False,
        },
        {
            "message": {"role": "assistant", "content": ""},
            "done": True,
            "done_reason": "length",
            "eval_count": 768,
        },
    ]
    body = b"\n".join(json.dumps(frame).encode() for frame in frames) + b"\n"
    with endpoint(body) as (host, requests):
        result = ask_project_agent(
            "at-risk", "what is my next step", client=OllamaClient(host=host)
        )
    assert "Write your draft." in result["answer"]
    assert result["truncated"] is True and result["model_requests"] == 1
    assert len(requests) == 1
    assert requests[0]["options"]["num_predict"] == 768
    assert requests[0]["think"] is False and requests[0]["stream"] is True


def test_interrupted_stream_never_becomes_an_accepted_partial_answer():
    frame = {"message": {"role": "assistant", "content": '{"milestones":[]}'}, "done": False}
    with (
        endpoint(json.dumps(frame).encode() + b"\n") as (host, _),
        pytest.raises(ModelError) as caught,
    ):
        OllamaClient(host=host).chat(model="test", messages=[], stream=True)
    assert caught.value.code == "incomplete_model_response"


def test_warm_model_skips_loading_and_cold_model_is_preloaded_separately():
    class LoadingClient(OllamaClient):
        def __init__(self, resident):
            super().__init__()
            self.resident = resident
            self.calls = []

        def request(self, path, payload=None):
            self.calls.append((path, payload))
            if path == "/api/ps":
                return {"models": [{"name": "test:latest"}] if self.resident else []}
            return {"done": True}

    warm = LoadingClient(True)
    assert warm.warm_up("test")["already_loaded"]
    assert len(warm.calls) == 1
    cold = LoadingClient(False)
    assert cold.warm_up("test")["already_loaded"] is False
    assert cold.calls[1] == (
        "/api/generate",
        {"model": "test", "prompt": "", "stream": False, "keep_alive": "15m"},
    )
