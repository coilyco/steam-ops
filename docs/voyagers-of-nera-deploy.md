# Voyagers of Nera: first deployment

A first deployment on a shared host belongs to a sysadmin seat, and so does the firewall
rule.

1. Install SteamCMD's app into `X:\voyagers-of-nera` with `update-server.ps1`.
2. Run the binary once by hand until `CustomConfig\` appears, then stop it.
3. Set `HostServerDisplayName` (letters and digits, 30 at most), then run `set-password.ps1`.
4. Add an inbound rule scoped to `BoatGameServer-Win64-Shipping.exe`, UDP 7777-7778, on
   the Enshrouded pattern (COI-1514). It stays private, so no router forward.
5. Launch with `start-server.ps1`, then join from a client on the LAN with the password.

Facts and scripts: [voyagers-of-nera.md](voyagers-of-nera.md).
