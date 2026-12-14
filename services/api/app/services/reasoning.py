"""The hosted-model call for advisory explanations (ADR-008 step 4).

Only derived values leave the host. `build_prompt` accepts exactly the owner-approved fields for a
condition and refuses anything else, so a free-text value cannot reach the model by accident. The
model returns `{explanation, urgency}` only; code builds every suggestion.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from app.config import Settings

logger = logging.getLogger("app.advisory.model")

PROMPT_VERSION = 1
MAX_EXPLANATION_CHARS = 500
URGENCIES = ("low", "normal", "high")
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_DATE_VS_KM = {"km_to_limit": int, "days_to_expiry": int, "projected_limit_date": str}
ALLOWED_FIELDS: dict[str, dict[str, type]] = {
    "date_vs_km_warranty": _DATE_VS_KM,
    "date_vs_km_service": _DATE_VS_KM,
    "charging_cost_drift": {
        "latest_cost_per_kwh_sen": int,
        "average_cost_per_kwh_sen": int,
        "latest_date": str,
    },
}
_DATE_FIELDS = ("projected_limit_date", "latest_date")

SYSTEM_PROMPT = (
    "You help the owner of an electric car understand a maintenance or cost observation. "
    "You are given a few numbers only. Write a short, plain explanation (at most 500 characters) "
    "and rate the urgency as low, normal or high. Do not invent facts about the car. "
    'Reply with raw JSON only, exactly {"explanation": "...", "urgency": "low|normal|high"}.'
)


@dataclass(frozen=True)
class Explanation:
    explanation: str
    urgency: Literal["low", "normal", "high"]


@dataclass(frozen=True)
class ModelResult:
    """One call, ready to audit. `explanation` is None unless the reply was valid."""

    request_text: str
    response_text: str | None
    input_tokens: int | None
    output_tokens: int | None
    outcome: Literal["ok", "error", "invalid_output"]
    explanation: Explanation | None
    trace_id: str | None = None
    span_ids: tuple[str, ...] = ()


class ReasoningModel(Protocol):
    model_id: str

    def explain(self, condition: str, inputs: dict[str, int | str]) -> ModelResult: ...

    def flush(self) -> bool: ...


def build_prompt(condition: str, inputs: dict[str, int | str]) -> str:
    allowed = ALLOWED_FIELDS.get(condition)
    if allowed is None:
        raise ValueError("unknown condition")
    if set(inputs) != set(allowed):
        raise ValueError("inputs do not match the approved fields")
    lines = [f"condition: {condition}"]
    for name, kind in allowed.items():
        value = inputs[name]
        if isinstance(value, bool) or not isinstance(value, kind):
            raise ValueError("input has the wrong type")
        if name in _DATE_FIELDS and not _ISO_DATE.match(str(value)):
            raise ValueError("date input is not an ISO date")
        lines.append(f"{name}: {value}")
    return "\n".join(lines)


def parse_reply(text: str) -> Explanation | None:
    try:
        data = json.loads(text)
    except ValueError:
        return None
    if not isinstance(data, dict) or set(data) != {"explanation", "urgency"}:
        return None
    explanation, urgency = data["explanation"], data["urgency"]
    if not isinstance(explanation, str) or not isinstance(urgency, str):
        return None
    explanation = explanation.strip()
    if not explanation or len(explanation) > MAX_EXPLANATION_CHARS or urgency not in URGENCIES:
        return None
    return Explanation(explanation, urgency)  # type: ignore[arg-type]


def reply_text(content: Any) -> str:
    """Plain text of a reply: a string, or the text blocks of a list (thinking is ignored)."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, dict):
                kind, text = block.get("type"), block.get("text")
            else:
                kind, text = getattr(block, "type", None), getattr(block, "text", None)
            if kind == "text" and isinstance(text, str):
                parts.append(text)
        return "".join(parts)
    return ""


def make_otlp_exporter(endpoint: str, api_key: str) -> Any:
    """OTLP/HTTP protobuf exporter for Lens. The key is sent only as the bearer header."""
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

    return OTLPSpanExporter(endpoint=endpoint, headers={"Authorization": f"Bearer {api_key}"})


def make_tracer_provider(
    exporter: Any, agent_name: str, environment: str, *, batch: bool = True
) -> Any:
    """A private provider, so nothing else in the process is traced or exported. Owner decision
    2026-11-16 still holds: traces hold the prompt and the reply, and no host runtime details.
    `batch=False` exports each span as it ends (used by tests)."""
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor

    provider = TracerProvider(
        resource=Resource({"service.name": agent_name, "deployment.environment.name": environment})
    )
    processor = BatchSpanProcessor(exporter) if batch else SimpleSpanProcessor(exporter)
    provider.add_span_processor(processor)
    return provider


@dataclass(frozen=True)
class Tracing:
    provider: Any
    agent_name: str
    environment: str


@dataclass(frozen=True)
class _Reply:
    text: str
    input_tokens: int | None
    output_tokens: int | None


def _token_count(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


class AnthropicReasoningModel:
    def __init__(
        self,
        api_key: str,
        model_id: str,
        *,
        tracing: Tracing | None = None,
        client_factory: Callable[[], Any] | None = None,
        base_url: str | None = None,
    ) -> None:
        self.model_id = model_id
        self._tracing = tracing
        if client_factory is not None:
            self._client = client_factory()
        else:
            from anthropic import Anthropic

            # The SDK's own spans stay off: the only trace is the one built in `_invoke`.
            self._client = Anthropic(
                api_key=api_key,
                base_url=base_url or None,
                timeout=30,
                max_retries=1,
                open_telemetry=False,
            )

    def _chat_invoke(self, system: str, user: str) -> _Reply:
        message = self._client.messages.create(
            model=self.model_id,
            max_tokens=1024,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        usage = getattr(message, "usage", None)
        return _Reply(
            reply_text(message.content),
            _token_count(getattr(usage, "input_tokens", None)),
            _token_count(getattr(usage, "output_tokens", None)),
        )

    def _invoke(
        self, system: str, user: str
    ) -> tuple[_Reply | None, Exception | None, tuple[str, tuple[str, ...]] | None]:
        """The reply, the failure if any, and the trace and span IDs when tracing is on. A failure
        is recorded by its type only, since a connection error message can name the endpoint."""
        t = self._tracing
        if t is None:
            try:
                return self._chat_invoke(system, user), None, None
            except Exception as exc:
                return None, exc, None
        from opentelemetry.trace import Status, StatusCode

        tracer = t.provider.get_tracer("zeekr-companion.advisory")
        reply: _Reply | None = None
        failure: Exception | None = None
        with (
            tracer.start_as_current_span(
                f"invoke_agent {t.agent_name}",
                attributes={
                    "gen_ai.operation.name": "invoke_agent",
                    "gen_ai.agent.name": t.agent_name,
                },
            ) as root,
            tracer.start_as_current_span(
                f"chat {self.model_id}",
                attributes={
                    "gen_ai.operation.name": "chat",
                    "gen_ai.provider.name": "anthropic",
                    "gen_ai.request.model": self.model_id,
                    "gen_ai.system_instructions": json.dumps([{"type": "text", "content": system}]),
                    "gen_ai.input.messages": json.dumps(
                        [{"role": "user", "parts": [{"type": "text", "content": user}]}]
                    ),
                },
                record_exception=False,
                set_status_on_exception=False,
            ) as chat,
        ):
            try:
                reply = self._chat_invoke(system, user)
            except Exception as exc:
                failure = exc
                name = type(exc).__name__
                chat.set_attribute("error.type", name)
                chat.set_status(Status(StatusCode.ERROR, name))
                root.set_status(Status(StatusCode.ERROR, name))
            else:
                chat.set_attribute(
                    "gen_ai.output.messages",
                    json.dumps(
                        [
                            {
                                "role": "assistant",
                                "parts": [{"type": "text", "content": reply.text}],
                                "finish_reason": "stop",
                            }
                        ]
                    ),
                )
                if reply.input_tokens is not None:
                    chat.set_attribute("gen_ai.usage.input_tokens", reply.input_tokens)
                if reply.output_tokens is not None:
                    chat.set_attribute("gen_ai.usage.output_tokens", reply.output_tokens)
        root_ctx, chat_ctx = root.get_span_context(), chat.get_span_context()
        ids = (
            format(root_ctx.trace_id, "032x"),
            (format(root_ctx.span_id, "016x"), format(chat_ctx.span_id, "016x")),
        )
        return reply, failure, ids

    def flush(self) -> bool:
        """Send any spans still queued. True when tracing is off or everything was sent."""
        if self._tracing is None:
            return True
        return bool(self._tracing.provider.force_flush(timeout_millis=10_000))

    def explain(self, condition: str, inputs: dict[str, int | str]) -> ModelResult:
        user = build_prompt(condition, inputs)
        request_text = f"{SYSTEM_PROMPT}\n\n{user}"
        logger.info("advisory model request: %s", request_text)
        reply, failure, ids = self._invoke(SYSTEM_PROMPT, user)
        trace_id, span_ids = (ids[0], ids[1]) if ids else (None, ())
        if failure is not None or reply is None:
            name = type(failure).__name__ if failure is not None else "NoReply"
            logger.warning("advisory model call failed: %s", name)
            return ModelResult(request_text, None, None, None, "error", None, trace_id, span_ids)
        logger.info("advisory model reply: %s", reply.text)
        parsed = parse_reply(reply.text)
        return ModelResult(
            request_text,
            reply.text,
            reply.input_tokens,
            reply.output_tokens,
            "ok" if parsed else "invalid_output",
            parsed,
            trace_id,
            span_ids,
        )


def build_reasoning_model(settings: Settings) -> ReasoningModel | None:
    """None unless the switch is on and the key and model id are set (host `.env` only)."""
    if not settings.advisory_model_enabled:
        return None
    if settings.anthropic_api_key is None or not settings.advisory_model_id:
        return None
    tracing = None
    if settings.advisory_tracing_enabled and settings.litellm_tracing_key is not None:
        tracing = Tracing(
            make_tracer_provider(
                make_otlp_exporter(
                    settings.lens_traces_endpoint,
                    settings.litellm_tracing_key.get_secret_value(),
                ),
                settings.advisory_agent_name,
                settings.advisory_agent_environment,
            ),
            settings.advisory_agent_name,
            settings.advisory_agent_environment,
        )
    return AnthropicReasoningModel(
        settings.anthropic_api_key.get_secret_value(),
        settings.advisory_model_id,
        tracing=tracing,
        base_url=settings.advisory_model_base_url,
    )
