"""Sentry gets every crash and each MCP call's timing, never the Steam key.

Origin: teable:coilyco/deploy#8409.
"""

from __future__ import annotations

import http.server
import json
import logging
import os
import socketserver
import subprocess
import sys
import threading

import anyio
import pytest
import requests
import sentry_sdk
from mcp.server.fastmcp import FastMCP
from mcp.shared.memory import create_connected_server_and_client_session
from sentry_sdk.transport import Transport
from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from steam_mcp import crash, server

DSN = "https://public@example.invalid/1"
# Built at runtime so source context can never be where a match comes from.
KEY = "-".join(["STEAMKEY", "9f8e7d6c"])
STEAMID = "".join(["7656", "1198000011111"])


class _Capture(Transport):
    def __init__(self) -> None:
        super().__init__()
        self.events: list[dict] = []
        self.transactions: list[dict] = []

    def capture_envelope(self, envelope) -> None:  # type: ignore[no-untyped-def]
        event = envelope.get_event()
        if event is not None:
            self.events.append(event)
        transaction = envelope.get_transaction_event()
        if transaction is not None:
            self.transactions.append(transaction)


class _Ok(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *_args: object) -> None:
        return


@pytest.fixture
def steam_api(monkeypatch):
    httpd = socketserver.TCPServer(("127.0.0.1", 0), _Ok)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    monkeypatch.setattr(server, "API_BASE", f"http://127.0.0.1:{httpd.server_address[1]}")
    monkeypatch.setenv("STEAM_WEB_API_KEY", KEY)
    monkeypatch.setenv("STEAM_STEAMID64", STEAMID)
    yield
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def captured(monkeypatch):
    transport = _Capture()
    real_init = sentry_sdk.init
    monkeypatch.setattr(
        crash.sentry_sdk, "init", lambda **kwargs: real_init(transport=transport, **kwargs)
    )
    monkeypatch.setattr(crash, "_secrets", set())
    monkeypatch.setenv("SENTRY_DSN", DSN)
    assert crash.init_crash_reporting() is True
    yield transport
    real_init()


def _app() -> Starlette:
    async def crashed(_request):
        route_name = "GetOwnedGames"  # noqa: F841 - a harmless local that must stay readable
        url = server._api_url("IPlayerService/GetOwnedGames/v1/", {"include_appinfo": 1})
        requests.get(url, timeout=5)
        raise RuntimeError(f"Steam call failed for {url}")

    async def handled(_request):
        logging.getLogger("steam_mcp.test").error("Steam API returned 503, returning a tool error")
        return PlainTextResponse("ok")

    async def refused(_request):
        raise HTTPException(status_code=503, detail="deliberate")

    return Starlette(
        routes=[Route("/crash", crashed), Route("/handled", handled), Route("/refused", refused)]
    )


# A fresh interpreter, so the server is built in the order production builds it.
_SERVE_ONE_CALL = """
import json
import sentry_sdk
from sentry_sdk.transport import Transport

sent = []


class Capture(Transport):
    def capture_envelope(self, envelope):
        transaction = envelope.get_transaction_event()
        if transaction is not None:
            sent.append(transaction)


real_init = sentry_sdk.init
sentry_sdk.init = lambda **kwargs: real_init(transport=Capture(), **kwargs)

from starlette.testclient import TestClient

from steam_mcp import server


def drive(**_kwargs):
    accept = {"Accept": "application/json, text/event-stream"}
    params = {"protocolVersion": "2025-03-26", "capabilities": {}}
    params["clientInfo"] = {"name": "t", "version": "1"}
    init = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": params}
    call = {"jsonrpc": "2.0", "id": 2, "method": "tools/call"}
    call["params"] = {"name": "get_recently_played", "arguments": {}}
    with TestClient(server.mcp.streamable_http_app()) as client:
        opened = client.post("/mcp", json=init, headers=accept)
        session = {**accept, "mcp-session-id": opened.headers["mcp-session-id"]}
        ready = {"jsonrpc": "2.0", "method": "notifications/initialized"}
        client.post("/mcp", json=ready, headers=session)
        client.post("/mcp", json=call, headers=session).raise_for_status()
    sentry_sdk.flush()


server.API_BASE = "http://127.0.0.1:9"
server.mcp.run = drive
server.main()
print(json.dumps(sent, default=str))
"""


def test_the_served_tools_are_traced_as_production_starts_them():
    env = {**os.environ, "SENTRY_DSN": DSN}
    env["STEAM_WEB_API_KEY"] = KEY
    env["STEAM_STEAMID64"] = STEAMID
    command = [sys.executable, "-c", _SERVE_ONE_CALL]
    run = subprocess.run(command, env=env, capture_output=True, text=True, check=True, timeout=60)
    traces = json.loads(run.stdout.splitlines()[-1])
    tools = [span["data"]["mcp.tool.name"] for trace in traces for span in trace["spans"]]
    assert tools == ["get_recently_played"]
    assert KEY not in run.stdout and STEAMID not in run.stdout


def test_a_raising_tool_is_reported_without_its_user_data_arguments(captured):
    traced = FastMCP("raising")

    @traced.tool()
    def broken(steamid: str, genre: str) -> str:
        raise ValueError("upstream refused")

    async def call() -> None:
        async with create_connected_server_and_client_session(traced._mcp_server) as session:
            await session.call_tool("broken", {"steamid": "other-player", "genre": "strategy"})

    anyio.run(call)
    sentry_sdk.flush()
    (event,) = captured.events
    data = event["contexts"]["trace"]["data"]
    assert data["mcp.request.argument.steamid"] == "[redacted]"
    assert "strategy" in data["mcp.request.argument.genre"]


def test_no_dsn_leaves_sentry_off(monkeypatch):
    monkeypatch.delenv("SENTRY_DSN", raising=False)
    assert crash.init_crash_reporting() is False


def test_a_crash_is_fully_annotated_and_carries_no_key(captured, steam_api):
    client = TestClient(_app(), raise_server_exceptions=False)
    assert client.get("/crash").status_code == 500
    sentry_sdk.flush()
    (event,) = captured.events
    dump = json.dumps(event, default=str)
    # The key reached three places before value redaction: the httplib
    # breadcrumb's query, the `url` local, and the exception message.
    assert KEY not in dump
    assert STEAMID not in dump
    frames = event["exception"]["values"][-1]["stacktrace"]["frames"]
    assert "GetOwnedGames" in frames[-1]["vars"]["route_name"]
    assert frames[-1].get("context_line")
    categories = [crumb.get("category") for crumb in event["breadcrumbs"]["values"]]
    assert "httplib" in categories
    assert event["request"]["method"] == "GET"
    assert event["request"]["url"].endswith("/crash")


def test_a_registered_secret_is_redacted_from_any_string(captured):
    crash.register_secret(KEY)
    try:
        value = f"resolved {KEY}"  # noqa: F841 - a generic name no key scrubber would mask
        raise RuntimeError("boom")
    except RuntimeError as exc:
        sentry_sdk.capture_exception(exc)
    sentry_sdk.flush()
    assert KEY not in json.dumps(captured.events, default=str)


def test_a_key_held_under_a_known_name_is_scrubbed(captured):
    try:
        # Built inline: a separate local would hold it under an unscrubbed name.
        params = {"key": "".join(["UNREGISTERED", "123456"])}  # noqa: F841
        raise RuntimeError("boom")
    except RuntimeError as exc:
        sentry_sdk.capture_exception(exc)
    sentry_sdk.flush()
    assert "".join(["UNREGISTERED", "123456"]) not in json.dumps(captured.events, default=str)


def test_handled_errors_stay_out_of_sentry(captured):
    client = TestClient(_app(), raise_server_exceptions=False)
    assert client.get("/handled").status_code == 200
    assert client.get("/refused").status_code == 503
    sentry_sdk.flush()
    assert captured.events == []


def test_the_mcp_integration_is_on_without_pii(captured):
    client = sentry_sdk.get_client()
    assert client.get_integration("mcp") is not None
    # Tool arguments and results are recorded only with PII on.
    assert client.options["send_default_pii"] is False


def test_every_crash_is_sent_with_no_per_minute_cap(captured):
    client = TestClient(_app(), raise_server_exceptions=False)
    for _ in range(60):
        client.get("/refused")
        try:
            raise RuntimeError("boom")
        except RuntimeError as exc:
            sentry_sdk.capture_exception(exc)
    sentry_sdk.flush()
    assert len(captured.events) == 60


def test_a_traced_tool_call_is_sent_as_timing_only(captured, steam_api):
    traced = FastMCP("traced", host="0.0.0.0")

    @traced.tool()
    def owned_games(steamid: str, genre: str) -> str:
        requests.get(server._api_url("IPlayerService/GetOwnedGames/v1/", {}), timeout=5)
        logging.getLogger("steam_mcp.test").warning("log-line-marker")
        return "result-marker"

    accept = {"Accept": "application/json, text/event-stream"}
    init = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "t", "version": "1"},
        },
    }
    call = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {
            "name": "owned_games",
            "arguments": {"steamid": STEAMID, "genre": "argument-marker"},
        },
    }
    with TestClient(traced.streamable_http_app()) as client:
        opened = client.post("/mcp", json=init, headers=accept)
        session = {**accept, "mcp-session-id": opened.headers["mcp-session-id"]}
        ready = {"jsonrpc": "2.0", "method": "notifications/initialized"}
        client.post("/mcp", json=ready, headers=session)
        assert "result-marker" in client.post("/mcp", json=call, headers=session).text
    sentry_sdk.flush()

    (trace,) = captured.transactions
    (span,) = trace["spans"]
    assert span["data"]["mcp.tool.name"] == "owned_games"
    sent = json.dumps(trace, default=str)
    for marker in (KEY, STEAMID, "argument-marker", "log-line-marker", "result-marker"):
        assert marker not in sent


@pytest.mark.parametrize(("raw", "rate"), [("", 1.0), ("0.2", 0.2), ("2", 1.0), ("x", 1.0)])
def test_the_trace_rate_stays_between_zero_and_one(raw, rate, monkeypatch):
    monkeypatch.setenv(crash.TRACES_SAMPLE_RATE_ENV, raw)
    assert crash.traces_sample_rate() == rate


def test_init_failure_logs_the_class_and_never_the_dsn(monkeypatch, caplog):
    def refuse(**_kwargs):
        raise ValueError("https://secret-key@o0.ingest.example/1")

    monkeypatch.setattr(crash.sentry_sdk, "init", refuse)
    monkeypatch.setenv("SENTRY_DSN", "https://secret-key@o0.ingest.example/1")
    with caplog.at_level(logging.WARNING, logger="steam_mcp.crash"):
        assert crash.init_crash_reporting() is False
    assert "ValueError" in caplog.text
    assert "secret-key" not in caplog.text
