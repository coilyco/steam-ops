# Voyagers of Nera: first deployment

**Sirens players join over the public internet only** (Kai, 2026-12-29). They are never on
Kai's tailnet. The tailnet address is for Kai and agents, so advertising it is a test state.

A first deployment on a shared host belongs to a sysadmin seat, and so does the firewall
rule.

1. Install SteamCMD's app into `X:\voyagers-of-nera` with `update-server.ps1`.
2. Run the binary once by hand until `CustomConfig\` appears, then stop it.
3. Set `HostServerDisplayName` (letters and digits, 30 at most), then run `set-password.ps1`.
4. Add an inbound rule scoped to `BoatGameServer-Win64-Shipping.exe`, UDP 7777-7778, on
   the Enshrouded pattern (COI-1514). Public since 2026-12-29 (COI-6333): the router
   forwards UDP 7777-7778 to the tower, and the password still gates entry.
5. Launch with `start-server.ps1` and no `-AdvertiseIp`, then join from the browser with the password.
6. Run `install-daily-backup.ps1` elevated, for a 03:30 backup with no restart (COI-6335).

## Troubleshooting a refused join

**The client says "password" for failures that are not password failures** (Kai, 2026-12-29).
A refusal with no packet at the server means the client never reached it, so look elsewhere first:

1. The route. Is the advertised address reachable from the client: the forward for a public
   join, or Tailscale up for a tailnet test?
2. Then the exact typed value, letters and digits only, in the stored case.

In `BoatGame\Saved\Logs`, `NotifyAcceptingConnection accepted from` means a packet arrived,
and `Join succeeded:` means a complete join. A refusal with neither was decided client-side.

The server's lines for Kai's first successful join, 2026-12-29, are in
[this COI-6333 comment](https://linear.app/coilyco/issue/COI-6333#comment-8b882eb8).

Facts and scripts: [voyagers-of-nera.md](voyagers-of-nera.md). How players join: [voyagers-of-nera-joining.md](voyagers-of-nera-joining.md).
