"""Unit tests for QwenAPIClient (mocked httpx.Client, no live network required)."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from backend.app.config import Settings
from backend.app.model_client import QwenAPIClient

FAKE_URL = "https://private-qwen.example.internal"
FAKE_KEY = "sk-super-secret-do-not-leak-987654"


def _settings(stream: bool = False, json_mode: bool = True) -> Settings:
    return Settings(
        model_provider="qwen",
        qwen_base_url=FAKE_URL,
        qwen_api_key=FAKE_KEY,
        qwen_model="qwen2.5:1.5b",
        qwen_timeout_sec=5.0,
        qwen_stream=stream,
        qwen_json_mode=json_mode,
    )


def _mock_client_factory(handler):
    transport = httpx.MockTransport(handler)
    real_client = httpx.Client

    def _factory(*args, **kwargs):
        kwargs.pop("transport", None)
        return real_client(transport=transport, **kwargs)

    return _factory


def test_qwen_non_stream_success_and_tps(monkeypatch: pytest.MonkeyPatch) -> None:
    expected_json = json.dumps({"reason": "ok", "decision": "ask", "actions": []})

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("Authorization") == f"Bearer {FAKE_KEY}"
        assert request.url.path == "/v1/chat/completions"
        body = json.loads(request.content.decode("utf-8"))
        assert body["stream"] is False
        assert body["model"] == "qwen2.5:1.5b"
        assert body["response_format"] == {"type": "json_object"}
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": expected_json}}],
                "usage": {"prompt_tokens": 120, "completion_tokens": 25},
                "eval_count": 25,
                "eval_duration": 500_000_000,  # 0.5s -> 50 tok/s
            },
        )

    monkeypatch.setattr(httpx, "Client", _mock_client_factory(handler))
    client = QwenAPIClient(_settings(stream=False))
    res = client.generate(messages=[{"role": "user", "content": "hi"}], context={}, ticket={})
    assert res.error_code is None
    assert res.raw_output == expected_json
    assert res.input_tokens == 120
    assert res.output_tokens == 25
    assert res.tokens_per_second == 50.0
    assert res.ttft_ms is None


def test_qwen_stream_sse_collects_content_and_ttft(monkeypatch: pytest.MonkeyPatch) -> None:
    sse_body = "\n".join(
        [
            'data: {"choices":[{"delta":{"content":"{\\"reason\\":\\"ok\\","}}]}',
            'data: {"choices":[{"delta":{"content":"\\"decision\\":\\"ask\\",\\"actions\\":[]}"}}],"usage":{"prompt_tokens":80,"completion_tokens":18}}',
            "data: [DONE]",
            "",
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        assert body["stream"] is True
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=sse_body.encode("utf-8"),
        )

    monkeypatch.setattr(httpx, "Client", _mock_client_factory(handler))
    client = QwenAPIClient(_settings(stream=True))
    res = client.generate(messages=[{"role": "user", "content": "hi"}], context={}, ticket={})
    assert res.error_code is None
    assert res.raw_output == '{"reason":"ok","decision":"ask","actions":[]}'
    assert res.ttft_ms is not None and res.ttft_ms >= 0.0
    assert res.input_tokens == 80
    assert res.output_tokens == 18


@pytest.mark.parametrize(
    "health_resp,models_resp,expected",
    [
        (
            httpx.Response(200, json={"status": "ok", "ollama_connected": True}),
            httpx.Response(200, json={"data": [{"id": "qwen2.5:1.5b"}]}),
            "ok",
        ),
        (
            httpx.Response(200, json={"status": "ok", "ollama_connected": False}),
            httpx.Response(200, json={"data": [{"id": "qwen2.5:1.5b"}]}),
            "degraded",
        ),
        (
            httpx.Response(200, json={"status": "ok", "ollama_connected": True}),
            httpx.Response(200, json={"data": [{"id": "other-model"}]}),
            "degraded",
        ),
        (
            httpx.Response(503, json={"status": "down"}),
            httpx.Response(200, json={"data": []}),
            "down",
        ),
    ],
)
def test_qwen_check_health_states(
    monkeypatch: pytest.MonkeyPatch,
    health_resp: httpx.Response,
    models_resp: httpx.Response,
    expected: str,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return health_resp
        return models_resp

    monkeypatch.setattr(httpx, "Client", _mock_client_factory(handler))
    client = QwenAPIClient(_settings(stream=False))
    assert client.check_health() == expected


def test_qwen_timeout_maps_to_model_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    monkeypatch.setattr(httpx, "Client", _mock_client_factory(handler))
    client = QwenAPIClient(_settings(stream=False))
    res = client.generate(messages=[{"role": "user", "content": "hi"}], context={}, ticket={})
    assert res.error_code == "MODEL_TIMEOUT"
    assert res.is_timeout is True
    assert res.raw_output is None


@pytest.mark.parametrize("status_code", [401, 500])
def test_qwen_upstream_error_does_not_leak_secrets(
    monkeypatch: pytest.MonkeyPatch, status_code: int
) -> None:
    raw_secret_body = f"upstream error at {FAKE_URL} with key {FAKE_KEY}"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, text=raw_secret_body)

    monkeypatch.setattr(httpx, "Client", _mock_client_factory(handler))
    client = QwenAPIClient(_settings(stream=False))
    res = client.generate(messages=[{"role": "user", "content": "hi"}], context={}, ticket={})
    assert res.error_code == "MODEL_UPSTREAM_ERROR"
    assert res.is_timeout is False
    assert res.raw_output is None
    msg = res.error_message or ""
    assert FAKE_URL not in msg
    assert FAKE_KEY not in msg
    assert "upstream error at" not in msg
    assert str(status_code) in msg


def test_qwen_json_mode_disabled_omits_response_format(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        assert "response_format" not in body
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"reason":"ok","decision":"ask","actions":[]}'}}]},
        )

    monkeypatch.setattr(httpx, "Client", _mock_client_factory(handler))
    client = QwenAPIClient(_settings(stream=False, json_mode=False))
    res = client.generate(messages=[{"role": "user", "content": "hi"}], context={}, ticket={})
    assert res.error_code is None


@pytest.mark.parametrize("stream", [False, True])
def test_qwen_rejects_redirect_as_upstream_error(monkeypatch: pytest.MonkeyPatch, stream: bool) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://other.example/login"})

    monkeypatch.setattr(httpx, "Client", _mock_client_factory(handler))
    client = QwenAPIClient(_settings(stream=stream))
    res = client.generate(messages=[{"role": "user", "content": "hi"}], context={}, ticket={})
    assert res.error_code == "MODEL_UPSTREAM_ERROR"
    assert res.raw_output is None
    assert "302" in (res.error_message or "")


def test_qwen_stream_handles_empty_choices_usage_chunk(monkeypatch: pytest.MonkeyPatch) -> None:
    sse_body = "\n".join(
        [
            'data: {"choices":[{"delta":{"content":"{\\"reason\\":\\"ok\\",\\"decision\\":\\"ask\\",\\"actions\\":[]}"}}]}',
            'data: {"choices":[],"usage":{"prompt_tokens":55,"completion_tokens":14},"eval_count":14,"eval_duration":280000000}',
            "data: [DONE]",
            "",
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=sse_body.encode("utf-8"))

    monkeypatch.setattr(httpx, "Client", _mock_client_factory(handler))
    client = QwenAPIClient(_settings(stream=True))
    res = client.generate(messages=[{"role": "user", "content": "hi"}], context={}, ticket={})
    assert res.error_code is None
    assert res.input_tokens == 55
    assert res.output_tokens == 14
    assert res.tokens_per_second == 50.0


def test_qwen_non_stream_null_content_returns_upstream_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": None}}]})

    monkeypatch.setattr(httpx, "Client", _mock_client_factory(handler))
    client = QwenAPIClient(_settings(stream=False))
    res = client.generate(messages=[{"role": "user", "content": "hi"}], context={}, ticket={})
    assert res.error_code == "MODEL_UPSTREAM_ERROR"
    assert res.raw_output is None


def test_qwen_fetch_model_metadata_extracts_fp16_and_digest(monkeypatch: pytest.MonkeyPatch) -> None:
    digest_full = "sha256:abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/show":
            body = json.loads(request.content.decode("utf-8"))
            assert body == {"name": "qwen2.5:1.5b-instruct-fp16"}
            return httpx.Response(
                200,
                json={
                    "details": {
                        "family": "qwen2",
                        "parameter_size": "1.5B",
                        "quantization_level": "F16",
                        "format": "gguf",
                    }
                },
            )
        if request.url.path == "/api/tags":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "qwen2.5:1.5b-instruct-fp16",
                            "digest": digest_full,
                        }
                    ]
                },
            )
        return httpx.Response(404)

    monkeypatch.setattr(httpx, "Client", _mock_client_factory(handler))
    s = Settings(
        model_provider="qwen",
        qwen_base_url=FAKE_URL,
        qwen_api_key=FAKE_KEY,
        qwen_model="qwen2.5:1.5b-instruct-fp16",
    )
    client = QwenAPIClient(s)
    meta = client.fetch_model_metadata()
    assert meta["digest"] == digest_full
    assert meta["quantization_level"] == "F16"
    assert meta["family"] == "qwen2"
    assert meta["parameter_size"] == "1.5B"
    assert "F16" in client.model_version
    assert "sha256:abcdef012345" in client.model_version


def test_qwen_fetch_model_metadata_error_is_safe(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"failed {FAKE_URL} {FAKE_KEY}")

    monkeypatch.setattr(httpx, "Client", _mock_client_factory(handler))
    client = QwenAPIClient(_settings(stream=False))
    meta = client.fetch_model_metadata()
    assert meta["digest"] is None
    assert meta["quantization_level"] is None
    assert FAKE_KEY not in json.dumps(meta)
    assert FAKE_URL not in json.dumps(meta)
