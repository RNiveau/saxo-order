import json
from typing import Any, Callable, Dict, List, Optional
from unittest.mock import MagicMock

import anthropic
import httpx2
import pytest

from client.anthropic_client import AnthropicClient
from utils.configuration import Configuration
from utils.exception import AnthropicException

SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {"summary": {"type": "string"}},
    "required": ["summary"],
    "additionalProperties": False,
}
TEXT_BLOCK = {"type": "text", "text": '{"summary": "ok"}'}


def _message(
    content: List[Dict[str, Any]],
    stop_reason: str = "end_turn",
    stop_details: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-sonnet-5-6",
        "content": content,
        "stop_reason": stop_reason,
        "stop_details": stop_details,
        "stop_sequence": None,
        "usage": {"input_tokens": 10, "output_tokens": 5},
    }


def _client(
    handler: Callable[[httpx2.Request], httpx2.Response],
) -> AnthropicClient:
    client = AnthropicClient(
        MagicMock(
            anthropic_model="claude-sonnet-5-6",
            anthropic_api_key="test",
            anthropic_timeout_seconds=120.0,
            anthropic_max_retries=1,
        )
    )
    client._client = anthropic.Anthropic(
        api_key="test",
        max_retries=0,
        http_client=anthropic.DefaultHttpxClient(
            transport=httpx2.MockTransport(handler)
        ),
    )
    return client


def _client_returning(message: Dict[str, Any]) -> AnthropicClient:
    return _client(lambda request: httpx2.Response(200, json=message))


def test_request_uses_low_effort_and_never_disables_thinking() -> None:
    bodies: List[Dict[str, Any]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        bodies.append(json.loads(request.content))
        return httpx2.Response(200, json=_message([TEXT_BLOCK]))

    _client(handler).complete_json("system", "payload", SCHEMA)

    assert "thinking" not in bodies[0]
    assert bodies[0]["output_config"] == {
        "effort": "low",
        "format": {"type": "json_schema", "schema": SCHEMA},
    }


def test_request_without_schema_sends_no_format() -> None:
    bodies: List[Dict[str, Any]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        bodies.append(json.loads(request.content))
        return httpx2.Response(200, json=_message([TEXT_BLOCK]))

    _client(handler).complete_json("system", "payload")

    assert bodies[0]["output_config"] == {"effort": "low"}


def test_thinking_block_before_the_text_is_skipped() -> None:
    thinking = {"type": "thinking", "thinking": "", "signature": "sig"}
    client = _client_returning(_message([thinking, TEXT_BLOCK]))

    assert client.complete_json("system", "payload") == {"summary": "ok"}


@pytest.mark.parametrize(
    "stop_reason, stop_details, expected",
    [
        ("max_tokens", None, "truncated"),
        ("schema_enforcement_failed", None, "does not match"),
        (
            "refusal",
            {"type": "refusal", "category": "cyber", "explanation": None},
            "category: cyber",
        ),
        ("refusal", None, "category: None"),
    ],
)
def test_unusable_stop_reasons_raise_even_with_valid_json(
    stop_reason: str,
    stop_details: Optional[Dict[str, Any]],
    expected: str,
) -> None:
    client = _client_returning(
        _message([TEXT_BLOCK], stop_reason, stop_details)
    )

    with pytest.raises(AnthropicException, match=expected):
        client.complete_json("system", "payload", SCHEMA)


def test_api_error_is_wrapped() -> None:
    error = {
        "type": "error",
        "error": {"type": "invalid_request_error", "message": "bad"},
    }
    client = _client(lambda request: httpx2.Response(400, json=error))

    with pytest.raises(AnthropicException, match="API call failed"):
        client.complete_json("system", "payload")


@pytest.mark.parametrize(
    "response",
    [
        httpx2.Response(
            200, content=b"", headers={"content-type": "application/json"}
        ),
        httpx2.Response(
            200,
            content=b'{"id": "msg_1", "content": [',
            headers={"content-type": "application/json"},
        ),
        httpx2.Response(200, html="<html>gateway</html>"),
        httpx2.Response(200, json={**_message([TEXT_BLOCK]), "usage": None}),
        httpx2.Response(200, json={**_message([]), "content": None}),
    ],
    ids=["empty", "truncated", "html", "no-usage", "no-content"],
)
def test_malformed_success_response_is_wrapped(
    response: httpx2.Response,
) -> None:
    client = _client(lambda request: response)

    with pytest.raises(AnthropicException):
        client.complete_json("system", "payload", SCHEMA)


@pytest.mark.parametrize("config_file", ["config.yml", "prod_config.yml"])
def test_configured_model_has_a_known_price(config_file: str) -> None:
    configuration = Configuration(config_file)
    configuration.secrets = {"anthropic_api_key": "test"}

    client = AnthropicClient(configuration)

    assert client._estimate_cost(1_000_000, 1_000_000) is not None


@pytest.mark.parametrize("config_file", ["config.yml", "prod_config.yml"])
def test_worst_case_wait_leaves_time_for_the_fallback(
    config_file: str,
) -> None:
    configuration = Configuration(config_file)
    configuration.secrets = {"anthropic_api_key": "test"}

    client = AnthropicClient(configuration)._client

    assert client.timeout == configuration.anthropic_timeout_seconds
    assert client.max_retries == configuration.anthropic_max_retries
    attempts = configuration.anthropic_max_retries + 1
    assert configuration.anthropic_timeout_seconds * attempts <= 300
