"""Name every reason the Voyagers of Nera server config is unfit to boot (COI-6333).

start-server.ps1 refuses to launch on any finding, because the server reads its
INI files silently and a blank password opens the world to every player. Lines
name a cause, never a value that could be the password. Exit 1 on any finding.
Rules are Treehouse's settings table, see docs/voyagers-of-nera.md. Stdlib only,
so the tower runs it from any Python without a venv.
"""

from __future__ import annotations

import sys
from pathlib import Path

BOM = b"\xef\xbb\xbf"
HOST_FILE = "CustomHostServerUserSettings.ini"
GAME_FILE = "CustomGameUserSettings.ini"
HOST_SECTION = "[/Script/BoatGame.BGCustomHostServerSettings]"
GAME_SECTION = "[/Script/BoatGame.BGCustomGameSettings]"

PRESETS = ("Relaxed", "Standard", "Hardcore", "Custom")
FLOATS = ("GatheringRateMultiplier", "EnemyDamageMultiplier", "PlayerDamageMultiplier")
BOOLS = (
    "DisableEquipmentDurability",
    "DisableDropItemsOnDeath",
    "DisableEncumbrance",
    "DisableWeather",
    "DisableFogOfWar",
)
# (low, high) inclusive. MaxPlayers caps at 10, the game's own player limit.
INTS = {
    "MaxPlayers": (1, 10),
    "AutosaveTimerSeconds": (1, None),
    "MaxConcurrentMeleeAttackers": (0, 10),
    "MaxConcurrentRangedAttackers": (1, 10),
}


def parse(raw: bytes, name: str) -> tuple[dict[str, dict[str, str]], list[str]]:
    """Split an INI into {section: {key: value}}, plus problems found on the way."""
    found: list[str] = []
    if raw.startswith(BOM):
        found.append(f"{name} starts with a UTF-8 BOM, write it as plain UTF-8 or ASCII")
        raw = raw[len(BOM) :]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as failure:
        return {}, [*found, f"{name} is not UTF-8: {failure}"]
    sections: dict[str, dict[str, str]] = {}
    current: dict[str, str] | None = None
    for number, line in enumerate(text.splitlines(), start=1):
        line = line.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("["):
            current = sections.setdefault(line, {})
            continue
        if "=" not in line:
            found.append(f"{name} line {number} is neither a [section] nor key=value")
            continue
        if current is None:
            found.append(f"{name} line {number} sets a key before any [section]")
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key in current:
            found.append(f"{name} sets {key} twice, and only one of them will apply")
        current[key] = value.strip()
    return sections, found


def check_int(key: str, value: str) -> str | None:
    low, high = INTS[key]
    try:
        number = int(value)
    except ValueError:
        return f"{key} is not a whole number"
    if number < low or (high is not None and number > high):
        bound = f"{low}..{high}" if high is not None else f">= {low}"
        return f"{key}={number} is outside {bound}"
    return None


def host_problems(sections: dict[str, dict[str, str]]) -> list[str]:
    if HOST_SECTION not in sections:
        return [f"{HOST_FILE} has no {HOST_SECTION} section"]
    host = sections[HOST_SECTION]
    found: list[str] = []
    name = host.get("HostServerDisplayName", "")
    if not name:
        found.append("HostServerDisplayName is blank")
    elif not name.isascii() or not name.isalnum() or len(name) > 30:
        found.append("HostServerDisplayName must be 1-30 letters and digits only")
    password = host.get("HostServerPassword", "")
    if not password:
        found.append("HostServerPassword is blank, which lets any player join")
    elif not password.isascii() or not password.isalnum():
        found.append("HostServerPassword must be letters and digits only")
    for key in ("MaxPlayers", "AutosaveTimerSeconds"):
        if key in host and (why := check_int(key, host[key])):
            found.append(why)
    return found


def game_problems(sections: dict[str, dict[str, str]]) -> list[str]:
    if GAME_SECTION not in sections:
        return [f"{GAME_FILE} has no {GAME_SECTION} section"]
    game = sections[GAME_SECTION]
    found: list[str] = []
    preset = game.get("DifficultyPreset")
    if preset is not None and preset not in PRESETS:
        found.append(f"DifficultyPreset={preset} is not one of {', '.join(PRESETS)}")
    for key in FLOATS:
        if key not in game:
            continue
        try:
            number = float(game[key])
        except ValueError:
            found.append(f"{key} is not a number")
            continue
        if not 0.01 <= number <= 10.0:
            found.append(f"{key}={number} is outside 0.01..10.0")
    for key in BOOLS:
        if key in game and game[key].lower() not in ("true", "false"):
            found.append(f"{key} must be True or False")
    for key in ("MaxConcurrentMeleeAttackers", "MaxConcurrentRangedAttackers"):
        if key in game and (why := check_int(key, game[key])):
            found.append(why)
    return found


def problems(config_dir: Path) -> list[str]:
    found: list[str] = []
    for name, check in ((HOST_FILE, host_problems), (GAME_FILE, game_problems)):
        path = config_dir / name
        if not path.is_file():
            found.append(f"{name} is missing from {config_dir}")
            continue
        sections, parse_found = parse(path.read_bytes(), name)
        found.extend(parse_found)
        found.extend(check(sections))
    return found


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: check_config.py <CustomConfig dir>", file=sys.stderr)
        return 2
    found = problems(Path(argv[1]))
    for line in found:
        print(f"config: {line}")
    if not found:
        print("config: ok")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
