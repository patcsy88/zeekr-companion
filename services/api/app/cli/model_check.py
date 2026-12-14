"""Make one real model call with made-up numbers, to prove the host settings work (ADR-008).

Usage (inside the api container):  python -m app.cli.model_check
It uses the same settings and the same code path as the advisory run, but reads no records, writes
nothing to the database and does not count towards the monthly limit. The numbers are invented,
so no owner data is sent. It prints the outcome, token counts and the reply, never a key.
Exit code 0 means a valid reply came back.
"""

from __future__ import annotations

import datetime as dt
import sys

from app.clock import today_kl
from app.config import Settings
from app.services.reasoning import build_reasoning_model

_CONDITION = "date_vs_km_warranty"
_DAYS_TO_EXPIRY = 90
_DAYS_TO_LIMIT = 45  # a real finding always projects the km limit before the date limit


def sample_inputs(today: dt.date) -> dict[str, int | str]:
    return {
        "km_to_limit": 1200,
        "days_to_expiry": _DAYS_TO_EXPIRY,
        "projected_limit_date": (today + dt.timedelta(days=_DAYS_TO_LIMIT)).isoformat(),
    }


def tracing_on(settings: Settings) -> bool:
    """True when a trace is sent for each call: the switch is on and the key is set."""
    return settings.advisory_tracing_enabled and settings.litellm_tracing_key is not None


def main() -> int:
    settings = Settings()
    if not settings.advisory_model_enabled:
        print("ADVISORY_MODEL_ENABLED is not true. Nothing was sent.", file=sys.stderr)
        return 2
    model = build_reasoning_model(settings)
    if model is None:
        print("The key or model id is not set. Nothing was sent.", file=sys.stderr)
        return 2
    where = settings.advisory_model_base_url or "the default Anthropic endpoint"
    traced = tracing_on(settings)
    print(f"Model: {model.model_id}. Endpoint: {where}. Sending made-up numbers only.")
    print(f"Tracing: {'on' if traced else 'off'}.")
    result = model.explain(_CONDITION, sample_inputs(today_kl()))
    flushed = model.flush()
    print(f"Outcome: {result.outcome}")
    print(f"Tokens: in={result.input_tokens} out={result.output_tokens}")
    if result.response_text is not None:
        print(f"Reply: {result.response_text}")
    if result.explanation is not None:
        print(f"Parsed urgency: {result.explanation.urgency}")
    if traced:
        # One trace per call, on success or failure. No address or key is printed.
        print(f"Trace flushed to Lens: {'yes' if flushed else 'no'}.")
        print(f"trace_id={result.trace_id}")
        print(f"span_ids={','.join(result.span_ids)}")
    return 0 if result.outcome == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
