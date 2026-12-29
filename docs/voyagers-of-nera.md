# Voyagers of Nera dedicated server

The Sirens Voyagers of Nera server runs on kai-tower-3026 beside Enshrouded, natively on
Windows (COI-6333). The scripts live in `scripts/voyagers-of-nera/`.

## Facts

Each fact was read from its source on 2026-12-29.

* **App** - SteamCMD app `3937860`, anonymous login, Windows only. One depot, 7.45 GiB
  ([SteamDB depots](https://steamdb.info/app/3937860/depots/)).
* **Binary** - `BoatGame\Binaries\Win64\BoatGameServer-Win64-Shipping.exe`. `-log` opens a
  console. `-LoggingInShippingEnabled=true` writes `BoatGame\Saved\Logs`.
  `-LogCmds` is accepted but ignored: LogNet stayed at 0 verbose lines with a client on.
* **Ports** - UDP 7777 and 7778 by default. `-port=N` moves them to N and N+1.
* **Startup** - needs internet and the Epic Online Services root CAs.
  `EOS_OVERRIDE_HOST_IP` changes the advertised IP. Set machine-wide it redirects every EOS
  game on the host, so `start-server.ps1 -AdvertiseIp` sets it for the server process only.
  Pass it only to test from the tailnet. Players omit it, so the WAN IP is advertised.
* **Saves and config** - `BoatGame\Saved\PersistedData`. The INI files are in its
  `CustomConfig\`, and the server writes them on first run.

Source for everything after the first bullet: Treehouse Games,
[How to Host Dedicated Servers](https://treehousegames.notion.site/How-to-Host-Dedicated-Servers-1debc50b8edb803b9d5bd4dbfdb32c2c).

## Scripts

* `update-server.ps1` - SteamCMD update into `X:\voyagers-of-nera`, with three attempts.
* `backup-savegame.ps1` - copies the stopped world to `X:\voyagers-of-nera-backups\<stamp>-until-<date>`
  and deletes copies past their date. The default is 7 days, the on-device ceiling.
* `check_config.py` - the boot gate. It refuses a blank or non-alphanumeric password, a bad
  display name, out-of-range numbers, a BOM, and duplicate keys. The rules come from
  Treehouse's settings table.
* `set-password.ps1` - writes `HostServerPassword` from SSM SecureString
  `/coilysiren/voyagers-of-nera/server-password` while the server is stopped. `-FromStdin`
  takes it piped from a host that can read SSM, for when the tower's AWS SSO has lapsed.
* `start-server.ps1` - update, backup, gate, then a WMI launch. It refuses to start when
  the gate finds anything.

First deployment steps: [voyagers-of-nera-deploy.md](voyagers-of-nera-deploy.md).
