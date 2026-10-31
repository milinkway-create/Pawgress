"""One Ollama HTTP client for planning, schedule chat, CLI and evaluation."""

from __future__ import annotations

import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from validation import required_text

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

    def request(self, path, payload=None):
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        request = Request(self.host + path, data=data, headers={"Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=self.timeout) as response:
                result = json.load(response)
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
        if not isinstance(result, dict) or result.get("error"):
            raise ModelError(
                "invalid_model_response", "Ollama returned an error or unexpected response."
            )
        return result

    def chat(self, *, model, messages, tools=None, format=None, options=None, think=False):
        settings = {"temperature": 0, **(options or {})}
        if self.num_thread is not None:
            settings["num_thread"] = self.num_thread
        payload = {
            "model": model,
            "messages": messages,
            "stream": False,
            "think": think,
            "options": settings,
        }
        if tools:
            payload["tools"] = tools
        if format is not None:
            payload["format"] = format
        response = self.request("/api/chat", payload)
        message = response.get("message")
        if not isinstance(message, dict) or message.get("role") != "assistant":
            raise ModelError(
                "invalid_model_response", "Ollama did not return an assistant message."
            )
        return message
