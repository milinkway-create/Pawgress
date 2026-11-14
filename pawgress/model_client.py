"""One Ollama HTTP client for planning, schedule chat, CLI and evaluation."""

from __future__ import annotations

import json
import os
import time
from contextlib import contextmanager
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from .validation import required_text

DEFAULT_MODEL = "qwen3:4b"
DEFAULT_HOST = "http://127.0.0.1:11434"


def normalize_host(value):
    host = required_text(value, "Ollama address")
    if "://" in host and not host.startswith(("http://", "https://")):
        raise ValueError("Ollama address must use http:// or https://.")
    if not host.startswith(("http://", "https://")):
        host = "http://" + host
    try:
        parts = urlsplit(host)
        port = parts.port
        valid = (
            parts.scheme in {"http", "https"}
            and parts.hostname
            and (port is None or 0 < port <= 65535)
            and not any(c.isspace() for c in host)
        )
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("Ollama address must be a valid http:// or https:// address.")
    return host.rstrip("/")


class ModelError(RuntimeError):
    """Actionable connection/protocol failure, optionally with tool evidence."""

    def __init__(self, code: str, message: str, activity=None):
        super().__init__(message)
        self.code = code
        self.activity = activity or []


class OllamaClient:
    def __init__(self, host=None, timeout=180, num_thread=None):
        self.host = normalize_host(
            host if host is not None else os.getenv("OLLAMA_HOST", DEFAULT_HOST)
        )
        self.timeout = timeout
        self.num_thread = num_thread
        self.last_metrics = {}
        self.warmup_metrics = {}

    @contextmanager
    def _response(self, path, payload=None):
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        request = Request(self.host + path, data=data, headers={"Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=self.timeout) as response:
                yield response
        except HTTPError as exc:
            hint = " Check the model name and run: ollama pull <model>." if exc.code == 404 else ""
            raise ModelError("model_http_error", f"Ollama returned HTTP {exc.code}.{hint}") from exc
        except TimeoutError as exc:
            raise ModelError(
                "model_timeout", "Ollama timed out. Load the model, retry, or increase the timeout."
            ) from exc
        except (URLError, OSError) as exc:
            raise ModelError(
                "model_unavailable",
                "Cannot connect to Ollama. Start ollama serve and check OLLAMA_HOST.",
            ) from exc
        except (ValueError, UnicodeError) as exc:
            raise ModelError("invalid_model_response", "Ollama returned invalid JSON.") from exc

    def request(self, path, payload=None):
        with self._response(path, payload) as response:
            result = json.load(response)
        if not isinstance(result, dict) or result.get("error"):
            raise ModelError(
                "invalid_model_response", "Ollama returned an error or unexpected response."
            )
        return result

    def warm_up(self, model, on_progress=None):
        """Load only when needed, separately from the plan's generation request."""
        started = time.monotonic()
        models = self.request("/api/ps").get("models", [])
        if not isinstance(models, list):
            raise ModelError(
                "invalid_model_response", "Ollama returned an invalid loaded-model list."
            )
        names = {item.get("name", item.get("model")) for item in models if isinstance(item, dict)}
        if model in names or (":" not in model and model + ":latest" in names):
            self.warmup_metrics = {"already_loaded": True, "elapsed_seconds": 0.0}
            return self.warmup_metrics
        if on_progress:
            on_progress({"stage": "loading", "elapsed_seconds": 0})
        try:
            result = self.request(
                "/api/generate",
                {
                    "model": model,
                    "prompt": "",
                    "stream": False,
                    "keep_alive": "15m",
                },
            )
        except ModelError as exc:
            if exc.code == "model_timeout":
                raise ModelError(
                    "model_load_timeout",
                    "The model did not finish loading. Open Ollama and load it first, or select a smaller installed model in Settings.",
                ) from exc
            raise
        if result.get("done") is not True:
            raise ModelError(
                "invalid_model_response", "Ollama did not confirm that the model loaded."
            )
        self.warmup_metrics = {
            "already_loaded": False,
            "elapsed_seconds": round(time.monotonic() - started, 3),
        }
        return self.warmup_metrics

    def _stream_chat(self, payload, on_progress=None):
        parts = []
        tool_calls = []
        count = 0
        done = False
        started = time.monotonic()
        self.last_metrics = {}
        with self._response("/api/chat", payload) as response:
            for line in response:
                if not line.strip():
                    continue
                event = json.loads(line)
                if not isinstance(event, dict) or event.get("error"):
                    raise ModelError(
                        "invalid_model_response", "Ollama returned an invalid streaming response."
                    )
                message = event.get("message", {})
                if not isinstance(message, dict) or message.get("role", "assistant") != "assistant":
                    raise ModelError(
                        "invalid_model_response", "Ollama did not return an assistant message."
                    )
                text = message.get("content", "")
                if not isinstance(text, str):
                    raise ModelError(
                        "invalid_model_response", "Ollama returned invalid text content."
                    )
                parts.append(text)
                count += len(text)
                tool_calls.extend(message.get("tool_calls") or [])
                if on_progress and text:
                    on_progress(
                        {
                            "stage": "generating",
                            "text": text,
                            "characters": count,
                            "elapsed_seconds": time.monotonic() - started,
                        }
                    )
                if event.get("done") is True:
                    self.last_metrics = {
                        key: event[key]
                        for key in (
                            "done_reason",
                            "load_duration",
                            "total_duration",
                            "eval_count",
                            "eval_duration",
                            "prompt_eval_count",
                        )
                        if key in event
                    }
                    done = True
                    break
        if not done:
            raise ModelError(
                "incomplete_model_response",
                "The model connection ended before the response was complete. Retry; no partial response was saved.",
            )
        result = {"role": "assistant", "content": "".join(parts)}
        if tool_calls:
            result["tool_calls"] = tool_calls
        return result

    def chat(
        self,
        *,
        model,
        messages,
        tools=None,
        format=None,
        options=None,
        think=False,
        stream=False,
        on_progress=None,
    ):
        settings = {"temperature": 0, **(options or {})}
        if self.num_thread is not None:
            settings["num_thread"] = self.num_thread
        payload = {
            "model": model,
            "messages": messages,
            "stream": stream,
            "keep_alive": "15m",
            "think": think,
            "options": settings,
        }
        if tools:
            payload["tools"] = tools
        if format is not None:
            payload["format"] = format
        if stream:
            return self._stream_chat(payload, on_progress=on_progress)
        response = self.request("/api/chat", payload)
        self.last_metrics = {
            key: response[key]
            for key in (
                "done_reason",
                "load_duration",
                "total_duration",
                "eval_count",
                "eval_duration",
                "prompt_eval_count",
            )
            if key in response
        }
        message = response.get("message")
        if not isinstance(message, dict) or message.get("role") != "assistant":
            raise ModelError(
                "invalid_model_response", "Ollama did not return an assistant message."
            )
        return message
