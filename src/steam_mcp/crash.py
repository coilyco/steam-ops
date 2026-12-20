"""Send crashes and MCP request traces to Sentry when SENTRY_DSN is set.

Handled errors stay out. A crash carries everything the integrations attach:
frame locals, source context, breadcrumbs, request data, MCP context. The Steam
key rides in request URLs, so it is scrubbed twice: by variable name, and by
value wherever a string still carries it. A trace is cut to timing: the MCP
integration records tool arguments with PII off, and HTTP spans name Steam URLs.
"""

from __future__ import annotations

import logging
import os
import re
from typing import TYPE_CHECKING, Any

import sentry_sdk
from sentry_sdk.integrations.logging import LoggingIntegration
from sentry_sdk.integrations.starlette import StarletteIntegration
from sentry_sdk.scrubber import DEFAULT_DENYLIST, EventScrubber

if TYPE_CHECKING:
    from sentry_sdk.types import Breadcrumb, Event

TRACES_SAMPLE_RATE_ENV = "STEAM_SENTRY_TRACES_SAMPLE_RATE"
DEFAULT_TRACES_SAMPLE_RATE = 1.0
# What a span may say about an MCP call. An allowlist, so a new SDK field stays out.
_SPAN_DATA_KEYS = frozenset(
    {"mcp.method.name", "mcp.tool.name", "mcp.transport", "network.transport"}
)
# Names that hold the Steam key, the account id, or a client token.
USER_DATA_KEYS = [
    "key",
    "api_key",
    "steam_key",
    "steamid",
    "steam_id",
    "steamid64",
    "access_token",
    "refresh_token",
    "client_refresh_token",
    "params",
]
_REDACTED = "[redacted]"
_MCP_ARGUMENT = "mcp.request.argument."
_log = logging.getLogger(__name__)
_secrets: set[str] = set()
_SECRET_PARAM = re.compile(r"((?:key|steamid|access_token)=)[^&\s'\"]+", re.IGNORECASE)


def register_secret(value: str | None) -> None:
    """Remember a resolved secret so any string that still carries it is redacted."""
    if value and len(value) >= 6:
        _secrets.add(value)


def traces_sample_rate() -> float:
    """The share of requests traced. A value outside 0 to 1 falls back to the default."""
    raw = os.environ.get(TRACES_SAMPLE_RATE_ENV, "").strip()
    try:
        rate = float(raw) if raw else DEFAULT_TRACES_SAMPLE_RATE
    except ValueError:
        rate = -1.0
    if not 0.0 <= rate <= 1.0:
        _log.warning("%s is not a number from 0 to 1; using the default", TRACES_SAMPLE_RATE_ENV)
        return DEFAULT_TRACES_SAMPLE_RATE
    return rate


def _redact_text(text: str) -> str:
    text = _SECRET_PARAM.sub(r"\1" + _REDACTED, text)
    for secret in _secrets:
        text = text.replace(secret, _REDACTED)
    return text


def _redact(value: Any) -> Any:
    if isinstance(value, str):
        return _redact_text(value)
    if isinstance(value, dict):
        return {key: _redact(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_redact(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_redact(item) for item in value)
    return value


def _before_send(event: Event, _hint: dict[str, Any]) -> Event | None:
    # The MCP integration puts tool arguments on the trace context, which the
    # EventScrubber never visits.
    data = event.get("contexts", {}).get("trace", {}).get("data")
    if isinstance(data, dict):
        for key in data:
            if key.startswith(_MCP_ARGUMENT) and key[len(_MCP_ARGUMENT) :] in USER_DATA_KEYS:
                data[key] = _REDACTED
    return _redact(event)


def _timing_only(span: dict[str, Any]) -> dict[str, Any]:
    data = span.get("data") or {}
    return {**span, "data": {k: v for k, v in data.items() if k in _SPAN_DATA_KEYS}}


def _before_send_transaction(event: Event, _hint: dict[str, Any]) -> Event | None:
    """Keep MCP calls only, so health probes send nothing, and cut them to timing."""
    sent: dict[str, Any] = dict(event)
    spans = [s for s in sent.get("spans") or [] if str(s.get("op", "")).startswith("mcp.")]
    contexts = sent.get("contexts") or {}
    trace = contexts.get("trace") or {}
    if not spans and not str(trace.get("op", "")).startswith("mcp."):
        return None
    sent["spans"] = [_timing_only(s) for s in spans]
    sent["contexts"] = {"trace": _timing_only(trace)}
    for key in ("breadcrumbs", "extra", "user"):
        sent.pop(key, None)
    request = sent.get("request")
    if isinstance(request, dict):
        sent["request"] = {key: request[key] for key in ("method", "url") if key in request}
    return _redact(sent)


def _before_breadcrumb(crumb: Breadcrumb, _hint: dict[str, Any]) -> Breadcrumb | None:
    return _redact(crumb)


def init_crash_reporting() -> bool:
    """Turn crash reporting and tracing on when SENTRY_DSN is set. Never fails the start."""
    dsn = os.environ.get("SENTRY_DSN", "").strip()
    if not dsn:
        return False
    try:
        sentry_sdk.init(
            dsn=dsn,
            traces_sample_rate=traces_sample_rate(),
            before_send_transaction=_before_send_transaction,
            # No sentry-trace headers on calls to Steam.
            trace_propagation_targets=[],
            environment=os.environ.get("SENTRY_ENVIRONMENT", "homelab"),
            send_default_pii=False,
            before_send=_before_send,
            before_breadcrumb=_before_breadcrumb,
            event_scrubber=EventScrubber(
                denylist=DEFAULT_DENYLIST + USER_DATA_KEYS, recursive=True
            ),
            # Every integration stays on for annotation. These two only stop a
            # handled error or a deliberate 5xx from becoming an event.
            integrations=[
                LoggingIntegration(event_level=None),
                StarletteIntegration(failed_request_status_codes=set()),
            ],
        )
    except Exception as exc:
        # The class only: a BadDsn message can carry the DSN itself.
        _log.warning("Sentry initialization failed (%s); continuing", type(exc).__name__)
        return False
    return True
