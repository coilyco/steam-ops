# steam-mcp features

Living inventory of what ships here. One image, one process: a FastMCP server
on port 9112, streamable-HTTP at `/mcp`. The repo is `steam-ops`, the image is
`steam-mcp`.

## Tools (all read-only, lists bounded, a failed read is `null`)

- **get_owned_games**, **get_recently_played** - the owned library and the last
  two weeks, replacing the superseded clipboard scrape.
- **get_store_app_details**, **get_store_search_results** - public storefront
  metadata and search, deliberately unauthenticated.
- **get_pics_product_info**, **get_account_licenses** - authenticated
  client-protocol and license surfaces.

## Envelope and extras

- **Security** - read-only by construction, credentials never in the image,
  network-gated reach.
- **Crash and trace reporting** - `SENTRY_DSN` sends every crash to Sentry, fully
  annotated, with the Steam key scrubbed by name and by value, plus a timing-only
  trace of each MCP tool call.
- **Steam brand icon** - `initialize` advertises `serverInfo.icons`, so a client
  that renders server icons shows Valve's mark.
- **Ops helpers** - `sunshine-sync-steam.ps1`, `steam-airgap.ps1`, and the
  [Voyagers of Nera server](voyagers-of-nera.md) run on a host, never in the service.
- **Superseded** - `steam_games_to_yaml.py` and `games.yaml` are the old
  clipboard scrape, kept as historical data, getting no new work.

## Deploy

GitHub CI publishes and verifies the image at a full source SHA on
`ghcr.io/coilyco/steam-mcp` (COI-3102). Rollout lives in [deploy](https://github.com/coilyco/deploy).

## See also

- [../README.md](../README.md) - human-facing intro.
- [../AGENTS.md](../AGENTS.md) - agent operating context.

Cross-reference convention from [coilysiren/agentic-os#59](https://github.com/coilyco-flight-deck/agentic-os/issues/59).
