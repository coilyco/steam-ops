# Voyagers of Nera: how players join

Players join the Sirens server over the public internet, never Kai's tailnet (COI-6333).
The password gates every route below. It lives in SSM at
`/coilysiren/voyagers-of-nera/server-password` and is never written here.

## Invite code (the route to hand players)

In the game: **Join Game**, then **Invite Code**, then the code, and the password when asked.

* **The code changes on every server start**, scheduled restarts included. So a code in
  chat goes stale silently, and this file never holds one.
* **Read the current code** from `X:\voyagers-of-nera\BoatGame\Saved\DedicatedServerMagicJoinCode.txt`
  on kai-tower-3026. The server writes it a few seconds after it starts. It is 7 characters,
  uppercase letters and digits.
* After any restart, the seat that restarted the server reads the file again and sends the new
  code to the director seat, never into a tracked file.

## Direct Connect

In the game: **Browse Servers**, then **Direct Connect**, then `IP:PORT` and the password.

* The address is the tower's public IP, which is SSM `/coilysiren/kai-tower-3026/public-ip`,
  never written here. The port is `7777`, and the router forwards UDP 7777-7778.
* **Use an IP address, not a hostname.** Every hosting guide asks for `IP:PORT`, and
  MintServers says subdomains don't work for this game. `enshrouded.coilysiren.me` points at
  the tower, but nobody has tried `enshrouded.coilysiren.me:7777` in Direct Connect yet.

## Server browser

**Browse Games**, then search for `Sirens`. Hosts warn the list is short and needs several
refreshes, so the invite code is the steadier route.

Sources, read 2026-12-30: the join guides from
[Nodecraft](https://nodecraft.com/support/games/voyagers-of-nera/how-to-join-your-voyagers-of-nera-server),
[MintServers](https://mintservers.com/knowledgebase/join-voyagers-of-nera-server) and
[XGamingServer](https://xgamingserver.com/docs/voyagers-of-nera/join-server). The code file was
checked on the tower by a sysadmin seat (COI-6440). A refused join: [deploy doc](voyagers-of-nera-deploy.md).
