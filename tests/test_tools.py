"""Behavioural tests for the steam-mcp tools.

The tools are registered with FastMCP without rebinding their names, so the
plain callables stay directly invokable here. The focus mirrors reddit-mcp's:
the read-only + credential-custody envelope. The key + steamid64 resolve
env-first then SSM, an unconfigured secret fails loud, the request carries the
right IPlayerService params, the normalization is scrape-faithful, and there is
no write tool.
"""

from __future__ import annotations

import asyncio
import base64
import importlib
import logging
import subprocess
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
import steam
from steam.manifest import AppInfo

_SECRET_ENV = [
    "STEAM_WEB_API_KEY",
    "STEAM_STEAMID64",
    "STEAM_CLIENT_REFRESH_TOKEN",
]


def _load(monkeypatch: pytest.MonkeyPatch, env: dict[str, str] | None = None) -> ModuleType:
    """Reimport the server module with a clean secret env applied."""
    for var in _SECRET_ENV:
        monkeypatch.delenv(var, raising=False)
    for k, v in (env or {}).items():
        monkeypatch.setenv(k, v)
    import steam_mcp.server as server

    return importlib.reload(server)


def _creds() -> dict[str, str]:
    return {"STEAM_WEB_API_KEY": "test-key", "STEAM_STEAMID64": "7656119800000000"}


_OWNED_PAYLOAD = {
    "response": {
        "game_count": 1,
        "games": [
            {
                "appid": 440,
                "name": "  Team Fortress 2  ",
                "playtime_forever": 150,  # minutes -> 2.5 hours
                "playtime_2weeks": 30,
                "rtime_last_played": 1_700_000_000,
                "img_icon_url": "abc",
            }
        ],
    }
}

_RECENT_PAYLOAD = {
    "response": {
        "total_count": 1,
        "games": [
            {"appid": 570, "name": "Dota 2", "playtime_forever": 6000, "playtime_2weeks": 120},
        ],
    }
}


def test_steamio_runtime_imports_are_compatible() -> None:
    """Exercise the lazy import that the interactive bootstrap requires."""
    importlib.import_module("steam.manifest")


def test_owned_games_normalizes(monkeypatch: pytest.MonkeyPatch) -> None:
    server = _load(monkeypatch, _creds())
    monkeypatch.setattr(server, "_fetch_json", lambda url: _OWNED_PAYLOAD)
    got = server.get_owned_games()
    assert got["source"] == "owned_games"
    assert got["count"] == 1
    game = got["items"][0]
    assert game["appid"] == 440
    assert game["name"] == "Team Fortress 2"  # stripped
    assert game["playtime_forever_minutes"] == 150
    assert game["playtime_forever_hours"] == 2.5  # minutes converted to hours
    assert game["last_played_unix"] == 1_700_000_000


def test_recently_played_normalizes(monkeypatch: pytest.MonkeyPatch) -> None:
    server = _load(monkeypatch, _creds())
    monkeypatch.setattr(server, "_fetch_json", lambda url: _RECENT_PAYLOAD)
    got = server.get_recently_played()
    assert got["source"] == "recently_played"
    assert got["count"] == 1
    game = got["items"][0]
    assert game["appid"] == 570
    assert game["playtime_forever_hours"] == 100.0
    # No rtime_last_played in the recent payload -> None, not epoch 0.
    assert game["last_played_unix"] is None


def test_owned_games_url_carries_required_params(monkeypatch: pytest.MonkeyPatch) -> None:
    """GetOwnedGames must request app info + free games, keyed by the steamid."""
    server = _load(monkeypatch, _creds())
    seen: dict[str, str] = {}

    def _capture(url: str) -> dict:
        seen["url"] = url
        return {"response": {"games": []}}

    monkeypatch.setattr(server, "_fetch_json", _capture)
    server.get_owned_games()
    url = seen["url"]
    assert "IPlayerService/GetOwnedGames" in url
    assert "include_appinfo=1" in url
    assert "include_played_free_games=1" in url
    assert "key=test-key" in url
    assert "steamid=7656119800000000" in url


def test_private_or_failed_read_is_null_not_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    server = _load(monkeypatch, _creds())
    payloads: tuple[dict | None, ...] = ({"response": {}}, None)
    for payload in payloads:
        monkeypatch.setattr(server, "_fetch_json", lambda url, payload=payload: payload)
        got = server.get_owned_games()
        assert got["count"] is None
        assert got["items"] is None
        assert "not an empty library" in got["warning"]


def test_real_zero_stays_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    server = _load(monkeypatch, _creds())
    monkeypatch.setattr(server, "_fetch_json", lambda url: {"response": {"total_count": 0}})
    got = server.get_recently_played()
    assert (got["total"], got["count"], got["items"]) == (0, 0, [])
    assert "warning" not in got


def test_owned_games_pages_with_coverage_ahead_of_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _load(monkeypatch, _creds())
    games = [{"appid": n, "name": f"Game {n}"} for n in range(250)]
    monkeypatch.setattr(server, "_fetch_json", lambda url: {"response": {"games": games}})

    first = server.get_owned_games()
    assert (first["total"], first["count"]) == (250, 100)
    assert "100 of 250" in first["warning"]
    assert list(first)[-1] == "items"

    last = server.get_owned_games(offset=200)
    assert [g["appid"] for g in last["items"]] == list(range(200, 250))

    named = server.get_owned_games(name_contains="game 24")
    assert named["total"] == 11
    assert "warning" not in named

    for bad in ({"limit": 0}, {"limit": 501}, {"offset": -1}):
        with pytest.raises(ValueError):
            server.get_owned_games(**bad)


def test_unconfigured_secret_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    server = _load(monkeypatch)  # no env
    monkeypatch.setattr(server, "_ssm", lambda name: None)  # no SSM either
    with pytest.raises(ValueError, match="not configured"):
        server.get_owned_games()


def test_env_takes_precedence_over_ssm(monkeypatch: pytest.MonkeyPatch) -> None:
    server = _load(monkeypatch, _creds())
    # If SSM were consulted it would fail the test; env must win and be used verbatim.
    monkeypatch.setattr(server, "_ssm", lambda name: pytest.fail("SSM must not be read"))
    seen: dict[str, str] = {}

    def _capture(url: str) -> dict:
        seen["url"] = url
        return {"response": {"games": []}}

    monkeypatch.setattr(server, "_fetch_json", _capture)
    server.get_owned_games()
    assert "key=test-key" in seen["url"]
    assert "steamid=7656119800000000" in seen["url"]


def test_storefront_tools_are_unauthenticated_and_provenanced(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _load(monkeypatch)
    seen: list[tuple[str, dict[str, object]]] = []

    def fake_get(path: str, params: dict[str, object]) -> dict:
        seen.append((path, params))
        if path == "/api/appdetails":
            return {
                "440": {
                    "success": True,
                    "data": {
                        "steam_appid": 440,
                        "name": "Team Fortress 2",
                        "type": "game",
                        "is_free": True,
                        "genres": [{"description": "Action"}],
                        "categories": [{"description": "Multi-player"}],
                    },
                }
            }
        return {"items": [{"id": 440, "name": "Team Fortress 2", "type": "app"}]}

    monkeypatch.setattr(server.storefront, "_get", fake_get)
    details = server.get_store_app_details(440)
    search = server.get_store_search_results("team fortress")
    assert details["provenance"]["plane"] == "storefront"
    assert details["item"]["genres"] == ["Action"]
    assert search["count"] == 1
    assert all("key" not in params and "steamid" not in params for _, params in seen)


def test_storefront_failure_and_input_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    server = _load(monkeypatch)
    monkeypatch.setattr(server.storefront, "_get", lambda path, params: None)
    details = server.get_store_app_details(440)
    assert details["item"] is None
    assert "request failed" in details["warning"]
    search = server.get_store_search_results("team fortress")
    assert search["count"] is None and search["items"] is None
    with pytest.raises(ValueError, match="positive"):
        server.get_store_app_details(0)
    with pytest.raises(ValueError, match="empty"):
        server.get_store_search_results(" ")


class _FakeSteamClient:
    def __init__(self) -> None:
        self.login_calls: list[tuple[tuple[object, ...], dict[str, object]]] = []
        self.wait_for_calls: list[str] = []
        self.wait_until_ready_calls = 0
        self.refresh_token: str | None = "rotated-token"
        self.closed = asyncio.Event()
        self._state = SimpleNamespace(handled_licenses=asyncio.Event())
        self.licenses = [
            SimpleNamespace(id=123, created_at=None, payment_method=SimpleNamespace(value="store"))
        ]

    async def __aenter__(self) -> _FakeSteamClient:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    async def login(self, *args: object, **kwargs: object) -> None:
        self.login_calls.append((args, kwargs))
        self._state.handled_licenses.set()
        await self.closed.wait()

    async def wait_until_ready(self) -> None:
        self.wait_until_ready_calls += 1
        return None

    async def wait_for(self, event: str) -> None:
        self.wait_for_calls.append(event)

    async def close(self) -> None:
        self.closed.set()

    def get_app(self, appid: int) -> object:
        return steam.PartialApp(self._state, id=appid)  # type: ignore[arg-type]

    async def fetch_product_info(self, *, apps: list[object]) -> list[object]:
        # steamio does `app.id for app in apps`; a bare int raised AttributeError in prod.
        ids = [app.id for app in apps]  # type: ignore[attr-defined]
        assert ids == [440]
        proto = SimpleNamespace(sha=b"\x01", size=10, change_number=7, appid=440)
        data = {
            "common": {"name": "Team Fortress 2", "type": "game", "oslist": "windows,linux"},
            "extended": {"isfreeapp": "1"},
        }
        return [AppInfo(self._state, data, proto)]  # type: ignore[arg-type]


def test_client_uses_refresh_token_rotates_and_never_returns_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from steam_mcp.client import ClientProtocolAdapter

    fake_client = _FakeSteamClient()
    persisted: list[str] = []
    adapter = ClientProtocolAdapter(
        lambda name: "old-token" if name == "client_refresh_token" else None,
        persisted.append,
    )
    monkeypatch.setitem(sys.modules, "steam", SimpleNamespace(Client=lambda: fake_client))
    got = asyncio.run(adapter.product_info(440))
    assert fake_client.login_calls == [((), {"refresh_token": "old-token"})]
    assert persisted == ["rotated-token"]
    assert got["provenance"]["plane"] == "client_pics"
    assert got["item"] == {
        "appid": 440,
        "name": "Team Fortress 2",
        "type": "Game",
        "oslist": ["windows", "linux"],
        "is_free": True,
        "change_number": 7,
        "public_buildid": None,
        "public_updated_at": None,
    }
    assert "old-token" not in repr(got)
    assert "rotated-token" not in repr(got)


def test_client_waits_only_for_account_licenses(monkeypatch: pytest.MonkeyPatch) -> None:
    from steam_mcp.client import ClientProtocolAdapter

    fake_client = _FakeSteamClient()
    adapter = ClientProtocolAdapter(
        lambda name: "refresh-token" if name == "client_refresh_token" else None,
        lambda token: None,
    )
    monkeypatch.setitem(sys.modules, "steam", SimpleNamespace(Client=lambda: fake_client))

    got = asyncio.run(adapter.licenses())

    assert got["count"] == 1
    assert got["items"][0]["packageid"] == 123
    assert got["total"] == 1 and list(got)[-1] == "items"
    assert fake_client.wait_until_ready_calls == 0


def test_bootstrap_session_stops_at_login_without_waiting_for_cache() -> None:
    from steam_mcp.client import run_authenticated_session

    fake_client = _FakeSteamClient()

    async def exercise() -> str:
        async def capture_token(client: _FakeSteamClient) -> str:
            return "captured-token"

        return await run_authenticated_session(
            fake_client,
            capture_token,
            ready_timeout=None,
            readiness="login",
            username="account",
            password="credential",
        )

    assert asyncio.run(exercise()) == "captured-token"
    assert fake_client.wait_for_calls == ["login"]
    assert fake_client.wait_until_ready_calls == 0


def test_bootstrap_session_captures_token_before_login_event() -> None:
    from steam_mcp.client import run_authenticated_session

    class TokenIssuingClient(_FakeSteamClient):
        def __init__(self) -> None:
            super().__init__()
            self.refresh_token = None

        async def login(self, *args: object, **kwargs: object) -> None:
            self.login_calls.append((args, kwargs))
            self.refresh_token = "issued-token"
            await self.closed.wait()

    fake_client = TokenIssuingClient()

    async def exercise() -> str:
        async def capture_token(client: TokenIssuingClient) -> str:
            assert client.refresh_token is not None
            return client.refresh_token

        return await run_authenticated_session(
            fake_client,
            capture_token,
            ready_timeout=None,
            readiness="refresh_token",
            username="account",
            password="credential",
        )

    assert asyncio.run(exercise()) == "issued-token"
    assert fake_client.wait_for_calls == []
    assert fake_client.wait_until_ready_calls == 0


def test_client_requires_operator_bootstrap_without_refresh_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from steam_mcp.client import ClientProtocolAdapter

    fake_client = _FakeSteamClient()
    adapter = ClientProtocolAdapter(lambda name: None, lambda token: None)
    monkeypatch.setitem(sys.modules, "steam", SimpleNamespace(Client=lambda: fake_client))
    with pytest.raises(RuntimeError, match="manual bootstrap"):
        asyncio.run(adapter.licenses())
    assert fake_client.login_calls == []


def test_client_rejects_an_invalid_refresh_token_without_leaking_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from steam_mcp.client import ClientProtocolAdapter

    class ExpiringClient(_FakeSteamClient):
        async def login(self, *args: object, **kwargs: object) -> None:
            self.login_calls.append((args, kwargs))
            if kwargs.get("refresh_token"):
                raise RuntimeError("expired token")

    fake_client = ExpiringClient()
    adapter = ClientProtocolAdapter(
        lambda name: "expired-token" if name == "client_refresh_token" else None,
        lambda token: pytest.fail("an invalid token must not be persisted"),
    )
    monkeypatch.setitem(sys.modules, "steam", SimpleNamespace(Client=lambda: fake_client))
    with pytest.raises(RuntimeError) as exc_info:
        asyncio.run(adapter.licenses())
    assert fake_client.login_calls == [((), {"refresh_token": "expired-token"})]
    assert "expired-token" not in str(exc_info.value)


def test_client_failure_does_not_surface_credential_material(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from steam_mcp.client import ClientProtocolAdapter

    class RejectingClient(_FakeSteamClient):
        async def login(self, *args: object, **kwargs: object) -> None:
            raise RuntimeError("password=super-secret")

    adapter = ClientProtocolAdapter(
        lambda name: "super-secret",
        lambda x: None,
    )
    monkeypatch.setitem(sys.modules, "steam", SimpleNamespace(Client=RejectingClient))
    with pytest.raises(RuntimeError) as exc_info:
        asyncio.run(adapter.licenses())
    assert "super-secret" not in str(exc_info.value)


def test_client_names_the_failure_inside_a_steamio_task_group(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import logging

    from steam_mcp.client import ClientProtocolAdapter

    class ConnectionClosed(Exception):  # noqa: N818 - steamio's own name
        pass

    class ClosingClient(_FakeSteamClient):
        async def login(self, *args: object, **kwargs: object) -> None:
            logging.getLogger("steam.gateway").debug(
                "Failed to login with result: %r", "<Result.AccessDenied: 15>"
            )
            raise ExceptionGroup(
                "unhandled errors in a TaskGroup",
                [ExceptionGroup("inner", [ConnectionClosed("wss://cm?token=live-token")])],
            )

    adapter = ClientProtocolAdapter(
        lambda name: "live-token" if name == "client_refresh_token" else None,
        lambda token: pytest.fail("a failed login must not persist a token"),
    )
    monkeypatch.setitem(sys.modules, "steam", SimpleNamespace(Client=ClosingClient))
    with pytest.raises(RuntimeError) as exc_info:
        asyncio.run(adapter.product_info(382310))
    message = str(exc_info.value)
    assert "ConnectionClosed" in message
    assert "TaskGroup" not in message
    assert "live-token" not in message


def test_client_failure_names_the_failing_frame_but_not_the_exception_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from steam_mcp.client import ClientProtocolAdapter

    class BuggyClient(_FakeSteamClient):
        async def login(self, *args: object, **kwargs: object) -> None:
            self.broken_adapter_code()

        def broken_adapter_code(self) -> None:
            raise ValueError("bad value for token=live-token at wss://cm.steam/live-token")

    adapter = ClientProtocolAdapter(
        lambda name: "live-token" if name == "client_refresh_token" else None,
        lambda token: None,
    )
    monkeypatch.setitem(sys.modules, "steam", SimpleNamespace(Client=BuggyClient))
    with pytest.raises(RuntimeError) as exc_info:
        asyncio.run(adapter.licenses())
    message = str(exc_info.value)
    assert "ValueError at tests/test_tools.py:" in message
    assert " in broken_adapter_code" in message
    assert "live-token" not in message
    assert "wss://" not in message


def test_client_failure_inside_a_task_group_names_the_leaf_frame(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from steam_mcp.client import ClientProtocolAdapter

    class GroupedClient(_FakeSteamClient):
        async def login(self, *args: object, **kwargs: object) -> None:
            try:
                self.raise_deep()
            except OSError as leaf:
                raise ExceptionGroup("unhandled errors in a TaskGroup", [leaf]) from None

        def raise_deep(self) -> None:
            raise OSError("wss://cm?token=live-token")

    adapter = ClientProtocolAdapter(lambda name: "live-token", lambda token: None)
    monkeypatch.setitem(sys.modules, "steam", SimpleNamespace(Client=GroupedClient))
    with pytest.raises(RuntimeError) as exc_info:
        asyncio.run(adapter.licenses())
    message = str(exc_info.value)
    assert "OSError at tests/test_tools.py:" in message
    assert " in raise_deep" in message
    assert "live-token" not in message


def test_close_reason_capture_keeps_steamio_result_and_restores_logger() -> None:
    import logging

    from steam_mcp.client import _capture_close_reason

    gateway = logging.getLogger("steam.gateway")
    before = (gateway.level, list(gateway.handlers))
    with _capture_close_reason() as reasons:
        gateway.debug("Failed to login with result: %r", "<Result.AccessDenied: 15>")
        gateway.debug("Received %d servers from WebAPI", 3)
    assert reasons.lines == ["Failed to login with result: '<Result.AccessDenied: 15>'"]
    assert (gateway.level, list(gateway.handlers)) == before


def _stalled_client(*, accepted: bool) -> type[_FakeSteamClient]:
    import logging

    class StalledClient(_FakeSteamClient):
        async def login(self, *args: object, **kwargs: object) -> None:
            gateway = logging.getLogger("steam.gateway")
            gateway.debug("Socket has received CMsgClientHello(secret_thing=1)")
            if accepted:
                gateway.debug(
                    "Socket has received CMsgClientLogonResponse(eresult=1, public_ip='9.9.9.9')"
                )
            gateway.debug("Socket has received CMsgClientIsLimitedAccount(bis_limited=False)")
            await self.closed.wait()

        async def wait_for(self, event: str) -> None:
            await asyncio.Event().wait()  # steamio never dispatches "login"

    return StalledClient


def test_login_stall_after_accepted_logon_does_not_blame_the_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from steam_mcp.client import ClientProtocolAdapter

    adapter = ClientProtocolAdapter(lambda name: "live-token", lambda token: None)
    monkeypatch.setattr("steam_mcp.client.LOGIN_READY_TIMEOUT", 0.05)
    monkeypatch.setitem(
        sys.modules, "steam", SimpleNamespace(Client=_stalled_client(accepted=True))
    )
    with pytest.raises(RuntimeError) as exc_info:
        asyncio.run(adapter.product_info(440))
    message = str(exc_info.value)
    assert "TimeoutError" in message
    assert "accepted the refresh token" in message
    assert "bootstrap" not in message
    assert "live-token" not in message
    assert (
        "last steam messages: CMsgClientHello, CMsgClientLogonResponse, "
        "CMsgClientIsLimitedAccount" in message
    )
    assert "9.9.9.9" not in message and "secret_thing" not in message
    assert "first session in this process" in message


def test_login_stall_before_logon_still_points_at_the_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from steam_mcp.client import ClientProtocolAdapter

    adapter = ClientProtocolAdapter(lambda name: "live-token", lambda token: None)
    monkeypatch.setattr("steam_mcp.client.LOGIN_READY_TIMEOUT", 0.05)
    monkeypatch.setitem(
        sys.modules, "steam", SimpleNamespace(Client=_stalled_client(accepted=False))
    )
    with pytest.raises(RuntimeError, match="refresh token or perform the documented"):
        asyncio.run(adapter.product_info(440))


def test_concurrent_calls_never_overlap_on_the_steam_account(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from steam_mcp.client import ClientProtocolAdapter

    active = 0
    peak = 0

    class CountingClient(_FakeSteamClient):
        async def __aenter__(self) -> CountingClient:
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            return self

        async def __aexit__(self, *args: object) -> None:
            nonlocal active
            active -= 1

        async def fetch_product_info(self, *, apps: list[object]) -> list[object]:
            await asyncio.sleep(0.01)  # let a second call try to start
            return await super().fetch_product_info(apps=apps)

    adapter = ClientProtocolAdapter(lambda name: "t", lambda token: None)
    monkeypatch.setitem(sys.modules, "steam", SimpleNamespace(Client=CountingClient))

    async def both() -> list[dict[str, object]]:
        return list(await asyncio.gather(adapter.product_info(440), adapter.product_info(440)))

    got = asyncio.run(both())
    assert [g["item"]["appid"] for g in got] == [440, 440]  # type: ignore[index]
    assert peak == 1


def test_second_session_waits_out_the_gap_and_reports_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import time

    from steam_mcp.client import ClientProtocolAdapter

    starts: list[float] = []

    class TimedClient(_FakeSteamClient):
        async def __aenter__(self) -> TimedClient:
            starts.append(time.monotonic())
            return self

    adapter = ClientProtocolAdapter(lambda name: "t", lambda token: None)
    monkeypatch.setattr("steam_mcp.client.MIN_SESSION_GAP", 0.2)
    monkeypatch.setitem(sys.modules, "steam", SimpleNamespace(Client=TimedClient))

    async def two() -> None:
        await adapter.product_info(440)
        await adapter.product_info(440)

    asyncio.run(two())
    assert starts[1] - starts[0] >= 0.2


def test_session_log_is_quiet_about_debug_but_passes_info_on(
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging

    from steam_mcp.client import _capture_close_reason

    gateway = logging.getLogger("steam.gateway")
    before = (gateway.level, gateway.propagate)
    with caplog.at_level(logging.DEBUG), _capture_close_reason():
        gateway.debug("Socket has received CMsgClientPersonaState(friends=...)")
        gateway.info("Attempting to create a websocket connection")
    assert [r.getMessage() for r in caplog.records] == [
        "Attempting to create a websocket connection"
    ]
    assert (gateway.level, gateway.propagate) == before


def test_refresh_token_persistence_keeps_value_out_of_argv(monkeypatch: pytest.MonkeyPatch) -> None:
    from steam_mcp.client import persist_refresh_token

    captured: dict[str, object] = {}

    def fake_run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        captured["args"] = args
        captured["input"] = kwargs["input"]
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr("steam_mcp.client.subprocess.run", fake_run)
    persist_refresh_token("/steam/client-refresh-token", "rotated-token")
    assert "rotated-token" not in repr(captured["args"])
    assert "rotated-token" in str(captured["input"])


def test_bootstrap_persistence_uses_aosguard_file_source_and_removes_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from steam_mcp.bootstrap import _write_refresh_token

    captured: dict[str, object] = {}

    def fake_run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        captured["args"] = args
        value_arg = args[args.index("--value") + 1]
        token_path = value_arg.removeprefix("file://")
        captured["token_path"] = token_path
        captured["value"] = Path(token_path).read_text(encoding="utf-8")
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr("steam_mcp.bootstrap.subprocess.run", fake_run)
    _write_refresh_token("bootstrap-token")
    args = captured["args"]
    assert isinstance(args, list)
    assert args[:5] == ["aosguard", "ops", "aws", "ssm", "put-parameter"]
    assert "bootstrap-token" not in repr(args)
    assert captured["value"] == "bootstrap-token"
    assert not Path(str(captured["token_path"])).exists()


def test_bootstrap_failure_reports_only_exception_class(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from steam_mcp import bootstrap

    async def reject() -> None:
        raise RuntimeError("password=credential-material")

    monkeypatch.setattr(bootstrap, "_bootstrap", reject)
    with pytest.raises(SystemExit) as exc_info:
        bootstrap.main()
    assert "RuntimeError" in str(exc_info.value)
    assert "credential-material" not in str(exc_info.value)
    assert "credential-material" not in capsys.readouterr().err


def test_bootstrap_import_failure_reports_only_module_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from steam_mcp import bootstrap

    async def reject() -> None:
        error = ImportError("credential-material")
        error.name = "safe_dependency"
        raise error

    monkeypatch.setattr(bootstrap, "_bootstrap", reject)
    with pytest.raises(SystemExit) as exc_info:
        bootstrap.main()
    assert "ImportError: safe_dependency" in str(exc_info.value)
    assert "credential-material" not in str(exc_info.value)


def test_bootstrap_input_ignores_completion_after_auth_method_is_cancelled() -> None:
    from steam_mcp.bootstrap import _set_result_if_pending

    async def exercise() -> None:
        future: asyncio.Future[str] = asyncio.get_running_loop().create_future()
        future.cancel()
        _set_result_if_pending(future, "unused-code")
        assert future.cancelled()

    asyncio.run(exercise())


def test_initialize_response_carries_steam_icon(monkeypatch: pytest.MonkeyPatch) -> None:
    """The server's `initialize` response advertises the Steam brand icon.

    Clients that render server icons (the claude.ai connector tile) read
    `serverInfo.icons` off the initialize result, which the low-level server
    builds verbatim from `create_initialization_options().icons`. Assert the
    Steam mark is there as a self-contained SVG data URI, so the tile renders the
    logo instead of a generic placeholder.
    """
    server = _load(monkeypatch)
    icons = server.mcp._mcp_server.create_initialization_options().icons
    assert icons, "expected serverInfo to advertise at least one icon"
    icon = icons[0]
    assert icon.mimeType == "image/svg+xml"
    assert icon.src.startswith("data:image/svg+xml;base64,")
    decoded = base64.b64decode(icon.src.split(",", 1)[1]).decode()
    assert "<title>Steam</title>" in decoded


def test_no_write_tools_registered(monkeypatch: pytest.MonkeyPatch) -> None:
    """The read-only invariant: every registered tool reads, none can act."""
    server = _load(monkeypatch)
    names = [t.name for t in server.mcp._tool_manager.list_tools()]
    assert names, "expected tools to be registered"
    # The action verb is the leading underscore-delimited token; every tool must
    # read (`get_`), never act. A write tool would lead with buy/trade/refund/...
    forbidden_verbs = {"buy", "trade", "refund", "post", "purchase", "delete", "send", "set"}
    for n in names:
        verb = n.split("_", 1)[0]
        assert verb == "get", f"non-read tool {n!r} registered"
        assert verb not in forbidden_verbs


def _pics_adapter(monkeypatch: pytest.MonkeyPatch, fake_client: _FakeSteamClient) -> object:
    from steam_mcp import client as client_module

    monkeypatch.setattr(client_module, "MIN_SESSION_GAP", 0.0)
    monkeypatch.setitem(sys.modules, "steam", SimpleNamespace(Client=lambda: fake_client))
    return client_module.ClientProtocolAdapter(lambda name: "live-token", lambda token: None)


def test_product_info_carries_the_public_branch_build(monkeypatch: pytest.MonkeyPatch) -> None:
    class _WithBranches(_FakeSteamClient):
        async def fetch_product_info(self, *, apps: list[object]) -> list[object]:
            proto = SimpleNamespace(sha=b"\x01", size=10, change_number=9, appid=382310)
            data = {
                "common": {"name": "Eco", "type": "game", "oslist": "windows"},
                "depots": {
                    "branches": {"public": {"buildid": "20577118", "timeupdated": "1764300000"}}
                },
            }
            return [AppInfo(self._state, data, proto)]  # type: ignore[arg-type]

    adapter = _pics_adapter(monkeypatch, _WithBranches())
    item = asyncio.run(adapter.product_info(382310))["item"]  # type: ignore[attr-defined]
    assert item["public_buildid"] == 20577118
    assert item["public_updated_at"] is not None


def test_a_stalled_pics_read_fails_within_the_bound_and_frees_the_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from steam_mcp import client as client_module

    class _Stalls(_FakeSteamClient):
        async def fetch_product_info(self, *, apps: list[object]) -> list[object]:
            logging.getLogger("steam.gateway").debug(
                "Socket has received "
                "CMsgClientPicsProductInfoResponse(apps=[], response_pending=True)"
            )
            await asyncio.Event().wait()
            return []

    monkeypatch.setattr(client_module, "OPERATION_TIMEOUT", 0.05)
    adapter = _pics_adapter(monkeypatch, _Stalls())

    async def twice() -> str:
        with pytest.raises(RuntimeError) as first:
            await asyncio.wait_for(adapter.product_info(382310), timeout=5)  # type: ignore[attr-defined]
        # The lock is free again, so the second call fails on its own bound.
        with pytest.raises(RuntimeError):
            await asyncio.wait_for(adapter.product_info(382310), timeout=5)  # type: ignore[attr-defined]
        return str(first.value)

    message = asyncio.run(twice())
    assert "TimeoutError" in message
    assert "pics responses: pending" in message
    assert "live-token" not in message


def test_a_close_that_never_returns_does_not_hang_the_call(monkeypatch: pytest.MonkeyPatch) -> None:
    from steam_mcp import client as client_module

    class _CloseHangs(_FakeSteamClient):
        async def close(self) -> None:
            await asyncio.Event().wait()

    monkeypatch.setattr(client_module, "CLOSE_TIMEOUT", 0.05)
    adapter = _pics_adapter(monkeypatch, _CloseHangs())
    got = asyncio.run(asyncio.wait_for(adapter.product_info(440), timeout=5))  # type: ignore[attr-defined]
    assert got["item"]["name"] == "Team Fortress 2"


class ConnectionClosed(Exception):  # noqa: N818 - matched by name, as steamio's is
    """Stands in for steam.gateway.ConnectionClosed, which the adapter matches by name."""


def test_a_close_after_the_read_keeps_the_result(monkeypatch: pytest.MonkeyPatch) -> None:
    for raised in (BaseExceptionGroup("teardown", [ConnectionClosed()]), ConnectionClosed()):

        class _ClosesOnExit(_FakeSteamClient):
            async def __aexit__(self, *args: object, _raised: BaseException = raised) -> None:
                raise _raised

        adapter = _pics_adapter(monkeypatch, _ClosesOnExit())
        got = asyncio.run(adapter.product_info(440))  # type: ignore[attr-defined]
        assert got["item"]["name"] == "Team Fortress 2"


def test_a_close_before_the_read_returns_is_still_a_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _ClosesMidRead(_FakeSteamClient):
        async def fetch_product_info(self, *, apps: list[object]) -> list[object]:
            raise ConnectionClosed()

    adapter = _pics_adapter(monkeypatch, _ClosesMidRead())
    with pytest.raises(RuntimeError) as failure:
        asyncio.run(adapter.product_info(440))  # type: ignore[attr-defined]
    assert "ConnectionClosed" in str(failure.value)


class _ExitHangs(_FakeSteamClient):
    """steamio's Client.__aexit__ waits on its own TaskGroup, which can never finish."""

    async def __aexit__(self, *args: object) -> None:
        await asyncio.Event().wait()


def test_a_teardown_that_never_ends_still_returns_the_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from steam_mcp import client as client_module

    monkeypatch.setattr(client_module, "CLOSE_TIMEOUT", 0.05)
    adapter = _pics_adapter(monkeypatch, _ExitHangs())
    got = asyncio.run(asyncio.wait_for(adapter.product_info(440), timeout=5))  # type: ignore[attr-defined]
    assert got["item"]["name"] == "Team Fortress 2"


def test_a_session_with_no_result_and_a_stuck_teardown_fails_at_the_deadline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from steam_mcp import client as client_module

    class _NoResult(_ExitHangs):
        async def fetch_product_info(self, *, apps: list[object]) -> list[object]:
            await asyncio.Event().wait()
            return []

    monkeypatch.setattr(client_module, "OPERATION_TIMEOUT", 0.05)
    monkeypatch.setattr(client_module, "SESSION_TIMEOUT", 0.2)
    adapter = _pics_adapter(monkeypatch, _NoResult())
    with pytest.raises(RuntimeError) as failure:
        asyncio.run(asyncio.wait_for(adapter.product_info(440), timeout=5))  # type: ignore[attr-defined]
    assert "TimeoutError" in str(failure.value)
