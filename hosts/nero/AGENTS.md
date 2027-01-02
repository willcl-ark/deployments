# Operating Nero (Ralph & infrastructure)

Nero hosts the Ralph PR review service (`https://review.fish.foo`), Forgejo
mirror (`https://git.fish.foo`), Bitcoin Core Guix substitutes, Niks3 cache,
and Bitcoin DNS seeds. Update this guide whenever subscription tiers, model
allocation policy, or operational conventions change.

## Ralph provider subscriptions and tier-based model router

Ralph routes stages through `~/src/nix/pkgs/ralph/agents/tiers.toml` (5 tiers:
`low`..`ultra`, no low-effort tiers) and dispatches HTTP + `agy` uniformly through `ralph/dispatch.py`.
Live review jobs (`job_runner.py`) randomize across eligible providers using
baseline weights (**OpenAI 50 / Gemini 40 / Claude 10**) and read
`/var/lib/forgejo-review-bot/stats/subscriptions.json` (updated every 5 minutes
by `ralph-stats`) to linearly taper any provider's weight from `65%` → `95%`
utilization (`max(5-hour, weekly)`):

| Provider | Subscription | Backend | Base weight & role |
| --- | --- | --- | --- |
| **OpenAI (Codex)** | **Pro ($200/mo)** | CLIProxyAPI (`127.0.0.1:8317`) | Weight `50`; eligible across all 5 tiers (`gpt-6.1-sol`, `gpt-6.2-sol`, `gpt-6.3-astra`), carries HTTP-only stages (`router`, `historical_context`, `tests`, `commit_flow`, `judge`), shares discovery/verification load, and acts as last-resort failover on `verifier` |
| **Gemini (Google)** | **$200/mo** | Antigravity CLI (`agy`) | Weight `40`; eligible across all 5 tiers (`gemini-helium-high`, `gemini-4-neon-*`, `gemini-4-carbon-high`), shares `agy`-compatible discovery/concept/no-tool stages and multi-pass roles (`adversarial` `passes=3`, `design` `passes=2`, `alternatives` `passes=2`), `archaeologist`, `formal` pass 1, Neon refusal rephrasing (`gemini-4-neon-medium`), per-role deduplicated Hydrogen fallback (`gemini-4-hydrogen-xhigh` on `adversarial`, `design`, `crypto`, `script`), and `ralph-daily-audit` |
| **Claude (Anthropic)** | **Minimal Opus footprint** | CLIProxyAPI (`127.0.0.1:8317`) | Weight `10`; `high`+ tiers only (`claude-opus-5-6`), pinned on `verifier` (+ `concept_verifier`/`backport_assessment`) and `formal` pass 2; guaranteed 1 of 3 `adversarial` passes; secondary weight/failover on `challenger`, `reconciliation`, `write_verifier`, and last-resort refusal/error failover on OpenAI-only HTTP stages (`judge`, `historical_context`, `tests`, `commit_flow`, `router`) |

Guidelines when adjusting Ralph models (in `~/src/nix/pkgs/ralph/agents/tiers.toml`,
`~/src/nix/pkgs/ralph/agents/*/config.toml`, or `hosts/nero/ralph-audit.nix`):

- **Upgrade models centrally in `tiers.toml`** rather than per-stage configs.
- **Check live utilization before tuning weights:** review
  `https://review.fish.foo/stats/usage/` and `https://review.fish.foo/stats/tokens/`
  (plus `subscriptions.json` and `model_routing` in stage traces).
- **Keep Claude minimal:** leave Claude omitted below `high` unless a specific
  stage requires Opus cross-family isolation.

## Useful commands

Run from the repository root:

```sh
just nero logs-ralph
just nero logs-ralph-debug
just nero logs-formal
just nero logs-audit
just nero audit-ralph
just nero test-agy
```

See [ralph-backup.md](ralph-backup.md) for backup and restore procedures, and
`~/src/nix/pkgs/ralph/CONTRIBUTING.md` for agent configuration and validation.
