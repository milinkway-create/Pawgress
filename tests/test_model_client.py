"""Exercise the actual shared HTTP transport against a local test server."""

import json
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from model_client import ModelError, OllamaClient, normalize_host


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
