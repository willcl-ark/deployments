# Operating Nero (Ralph & infrastructure)

Nero hosts the Ralph PR review service (`https://review.fish.foo`), Forgejo
mirror (`https://git.fish.foo`), Bitcoin Core Guix substitutes, Niks3 cache,
and Bitcoin DNS seeds. Update this guide whenever subscription tiers, model
allocation policy, or operational conventions change.

## Ralph provider subscriptions and model balance

Ralph runs across three separate subscription pools with a target **2:2:1**
monthly budget split (**Claude : Gemini : OpenAI**):

| Provider | Subscription | Backend | Primary Ralph responsibilities |
| --- | --- | --- | --- |
| **Claude (Anthropic)** | **$200/mo** | CLIProxyAPI (`127.0.0.1:8317`) | Opus verification backbone (`challenger`, `verifier`, `reconciliation`, `write_verifier`, `adversarial_claude`, `commit_flow`, `public_contract`, `formal` pass 2) + Sonnet stages (`design`, `tests`, `archaeologist`, `alternatives`, `feedback`, follow-ups, post-mortem triage) |
| **Gemini (Google)** | **$200/mo** | Antigravity CLI (`agy`) | Parallel diversity passes (`adversarial_agy`, `design_agy`, `alternatives_agy`), `formal` pass 1, refusal rephrasing, `agy` specialist audits (`gui`, `build`, `symbol_usage`), and `ralph-daily-audit` |
| **OpenAI (Codex)** | **$100/mo** | CLIProxyAPI (`127.0.0.1:8317`) | High-efficiency `gpt-6.2-sol` core (`router`, `historical_context`, `independent`, `judge`, `adversarial`, `concurrency`, `state`, `script`, `crypto`) + `gpt-6.2-astra` / `gpt-6.3-astra` high-profile and post-mortem confirmation |

Guidelines when adjusting Ralph models (in `~/src/nix/pkgs/ralph/agents/*/config.toml`
or `hosts/nero/ralph-audit.nix`):

- **Do not shift extra load onto OpenAI** without verifying quota headroom
  first; it is half the size of the Claude and Gemini pools.
- **Keep Gemini (`agy`) pulling its weight** on its $200 pool rather than
  moving `agy` stages onto Claude/OpenAI unless cross-family diversity or
  HTTP-only tooling requires it.
- **Check live utilization before rebalancing:** review
  `https://review.fish.foo/stats/usage/` and `https://review.fish.foo/stats/tokens/`
  (plus subscription quota status in `stats.json`). If OpenAI ever runs hot,
  the lowest-impact levers are dropping `router` / `historical_context` (or
  `concurrency`/`state` default) from `gpt-6.2-sol` `high` to `medium`, or
  moving a Sol specialist onto Claude Sonnet or Gemini Neon.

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
