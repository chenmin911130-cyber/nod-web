"""Regression tests for the openai / httpx2 timeout TypeError.

openai 3.x passes ``timeout=`` to its own ``httpx2`` package, which rejects
``httpx.Timeout`` instances (httpx2 >= 2.17). A fresh install crashed every
``/ws`` in ``Session`` -> ``Pipeline.__init__`` -> ``_make_client``.
"""

from __future__ import annotations

import json
from unittest import mock

import httpx
import pytest
from starlette.testclient import TestClient

from server import uplink
from server.app import CFG, KEYS, Pipeline, app
from openai import OpenAI


@pytest.fixture(autouse=True)
def _reset_uplink() -> None:
    uplink.reset()
    yield
    uplink.reset()


def _pipeline(keys: dict[str, str] | None = None) -> Pipeline:
    return Pipeline(json.loads(json.dumps(CFG)), dict(keys or {"DEEPSEEK_API_KEY": "test-llm"}), lambda _ev: None)


def _assert_sdk_timeout(value) -> None:
    assert not isinstance(value, httpx.Timeout), f"httpx.Timeout passed to OpenAI: {value!r}"
    try:
        import httpx2
    except ImportError:
        httpx2 = None  # type: ignore[assignment]
    if httpx2 is not None:
        assert isinstance(value, (int, float, tuple, httpx2.Timeout)) or value is None


def test_make_client_constructs() -> None:
    pipeline = _pipeline()
    assert isinstance(pipeline.client, OpenAI)
    _assert_sdk_timeout(pipeline.client.timeout)


def test_think_answer_client_constructs() -> None:
    pipeline = _pipeline({"DEEPSEEK_API_KEY": "test-llm"})
    client, _model, pinned = pipeline._think_answer_client()
    assert pinned is True
    assert isinstance(client, OpenAI)
    _assert_sdk_timeout(client.timeout)


def test_openai_never_receives_httpx_timeout() -> None:
    real_openai = OpenAI
    seen: list[dict] = []

    def _spy(**kwargs):
        seen.append(kwargs)
        return real_openai(**kwargs)

    with mock.patch("server.app.OpenAI", side_effect=_spy):
        pipeline = _pipeline({"DEEPSEEK_API_KEY": "test-llm"})
        pipeline._think_answer_client()

    assert len(seen) == 2
    for kwargs in seen:
        assert "timeout" in kwargs
        _assert_sdk_timeout(kwargs["timeout"])


def test_ws_session_start_constructs_pipeline() -> None:
    client = TestClient(app)
    with mock.patch("server.app.is_local_scope", return_value=True):
        with client.websocket_connect("/ws") as ws:
            ws.close(4000)
