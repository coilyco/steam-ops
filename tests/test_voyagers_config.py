"""The Voyagers of Nera config gate refuses what would boot an open or broken world."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).parent.parent / "scripts" / "voyagers-of-nera" / "check_config.py"


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_config", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check = load()

HOST = """[/Script/BoatGame.BGCustomHostServerSettings]
HostServerDisplayName=SirensTest
HostServerPassword=abc123
MaxPlayers=10
AutosaveTimerSeconds=300
"""
GAME = """[/Script/BoatGame.BGCustomGameSettings]
DifficultyPreset=Standard
GatheringRateMultiplier=1.0
DisableWeather=False
MaxConcurrentMeleeAttackers=2
"""


def write(tmp: Path, host: str = HOST, game: str = GAME, bom: bool = False) -> Path:
    prefix = b"\xef\xbb\xbf" if bom else b""
    (tmp / check.HOST_FILE).write_bytes(prefix + host.encode())
    (tmp / check.GAME_FILE).write_bytes(game.encode())
    return tmp


def test_valid_config_passes(tmp_path: Path) -> None:
    assert check.problems(write(tmp_path)) == []


@pytest.mark.parametrize(
    ("old", "new", "expect"),
    [
        ("HostServerPassword=abc123", "HostServerPassword=", "blank"),
        ("HostServerPassword=abc123", "HostServerPassword=ab-12", "letters and digits"),
        ("HostServerDisplayName=SirensTest", "HostServerDisplayName=Sirens Test", "1-30"),
        ("HostServerDisplayName=SirensTest", "HostServerDisplayName=" + "a" * 31, "1-30"),
        ("MaxPlayers=10", "MaxPlayers=11", "outside"),
        ("MaxPlayers=10", "MaxPlayers=ten", "whole number"),
        ("AutosaveTimerSeconds=300", "AutosaveTimerSeconds=0", "outside"),
    ],
)
def test_host_findings(tmp_path: Path, old: str, new: str, expect: str) -> None:
    found = check.problems(write(tmp_path, host=HOST.replace(old, new)))
    assert any(expect in line for line in found), found


def test_findings_never_print_the_password(tmp_path: Path) -> None:
    host = HOST.replace("HostServerPassword=abc123", "HostServerPassword=s3cret-x")
    found = check.problems(write(tmp_path, host=host))
    assert found and not any("s3cret" in line for line in found)


@pytest.mark.parametrize(
    ("old", "new", "expect"),
    [
        ("DifficultyPreset=Standard", "DifficultyPreset=Easy", "not one of"),
        ("GatheringRateMultiplier=1.0", "GatheringRateMultiplier=20", "outside"),
        ("DisableWeather=False", "DisableWeather=yes", "True or False"),
        ("MaxConcurrentMeleeAttackers=2", "MaxConcurrentMeleeAttackers=11", "outside"),
    ],
)
def test_game_findings(tmp_path: Path, old: str, new: str, expect: str) -> None:
    found = check.problems(write(tmp_path, game=GAME.replace(old, new)))
    assert any(expect in line for line in found), found


def test_bom_missing_file_and_duplicate_key(tmp_path: Path) -> None:
    found = check.problems(write(tmp_path, host=HOST + "MaxPlayers=4\n", bom=True))
    assert any("BOM" in line for line in found)
    assert any("twice" in line for line in found)
    (tmp_path / check.GAME_FILE).unlink()
    assert any("missing" in line for line in check.problems(tmp_path))


def test_main_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert check.main(["check_config.py", str(write(tmp_path))]) == 0
    assert "config: ok" in capsys.readouterr().out
    (tmp_path / check.HOST_FILE).write_text(HOST.replace("abc123", ""))
    assert check.main(["check_config.py", str(tmp_path)]) == 1
