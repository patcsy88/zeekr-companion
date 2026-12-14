"""The model_check command: no network, no database. The chat model is a fake."""

from __future__ import annotations

import json
from typing import Any

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import SecretStr

from app.cli import model_check
from app.services.reasoning import AnthropicReasoningModel, Tracing, make_tracer_provider
from tests.conftest import make_settings
from tests.test_reasoning import GOOD, FakeChat


def patch_settings(monkeypatch: pytest.MonkeyPatch, database_url: str, **over: Any) -> None:
    monkeypatch.setattr(model_check, "Settings", lambda: make_settings(database_url, **over))


def test_sample_is_a_case_the_app_could_produce() -> None:
    import datetime as dt

    from app.services.reasoning import build_prompt

    today = dt.date(2026, 10, 30)
    inputs = model_check.sample_inputs(today)
    build_prompt("date_vs_km_warranty", inputs)  # approved fields only
    projected = dt.date.fromisoformat(str(inputs["projected_limit_date"]))
    assert projected > today
    assert (projected - today).days < int(inputs["days_to_expiry"])


def test_off_sends_nothing(
    monkeypatch: pytest.MonkeyPatch, database_url: str, capsys: pytest.CaptureFixture[str]
) -> None:
    patch_settings(monkeypatch, database_url)
    assert model_check.main() == 2
    assert "Nothing was sent" in capsys.readouterr().err


def test_missing_key_sends_nothing(
    monkeypatch: pytest.MonkeyPatch, database_url: str, capsys: pytest.CaptureFixture[str]
) -> None:
    patch_settings(monkeypatch, database_url, advisory_model_enabled=True)
    assert model_check.main() == 2
    assert "not set" in capsys.readouterr().err


@pytest.mark.parametrize(("reply", "code"), [(GOOD, 0), ("junk", 1)])
def test_reports_the_outcome_and_never_the_key(
    monkeypatch: pytest.MonkeyPatch,
    database_url: str,
    capsys: pytest.CaptureFixture[str],
    reply: str,
    code: int,
) -> None:
    chat = FakeChat(reply)
    patch_settings(
        monkeypatch,
        database_url,
        advisory_model_enabled=True,
        anthropic_api_key=SecretStr("sk-fake-key-value"),
        advisory_model_id="model-x",
        advisory_model_base_url="http://proxy.invalid:1",
    )
    monkeypatch.setattr(
        model_check,
        "build_reasoning_model",
        lambda _s: AnthropicReasoningModel("k", "model-x", chat_factory=lambda: chat),
    )
    assert model_check.main() == code
    out = capsys.readouterr().out
    assert "sk-fake-key-value" not in out
    assert "Tokens: in=12 out=7" in out
    assert "Tracing: off." in out
    assert "Trace sent" not in out
    sent = json.dumps([[m.content for m in call] for call in chat.calls])
    assert "km_to_limit: 1200" in sent


def test_reports_tracing_on_and_never_the_endpoint(
    monkeypatch: pytest.MonkeyPatch,
    database_url: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    chat = FakeChat(GOOD)
    patch_settings(
        monkeypatch,
        database_url,
        advisory_model_enabled=True,
        anthropic_api_key=SecretStr("sk-fake-key-value"),
        advisory_model_id="model-x",
        advisory_model_base_url="http://proxy.invalid:1",
        advisory_tracing_enabled=True,
        litellm_tracing_key=SecretStr("lens_fake_key"),
        lens_traces_endpoint="http://lens.invalid:4318/v1/traces",
    )
    exporter = InMemorySpanExporter()
    provider = make_tracer_provider(exporter, "zeekr-companion", "production", batch=False)
    monkeypatch.setattr(
        model_check,
        "build_reasoning_model",
        lambda _s: AnthropicReasoningModel(
            "k",
            "model-x",
            chat_factory=lambda: chat,
            tracing=Tracing(provider, "zeekr-companion", "production"),
        ),
    )
    assert model_check.main() == 0
    out = capsys.readouterr().out
    assert "Tracing: on." in out
    assert "Trace flushed to Lens: yes." in out
    root = next(s for s in exporter.get_finished_spans() if s.parent is None)
    assert f"trace_id={format(root.context.trace_id, '032x')}" in out
    assert format(root.context.span_id, "016x") in out
    # The trace lines name no address, key or proxy.
    for secret in ("proxy.invalid", "lens_fake_key", "lens.invalid"):
        assert secret not in out.split("Trace flushed")[1]
