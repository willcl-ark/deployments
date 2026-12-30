# Operating Nero (Ralph & infrastructure)

Nero hosts the Ralph PR review service (`https://review.fish.foo`), Forgejo
mirror (`https://git.fish.foo`), Bitcoin Core Guix substitutes, Niks3 cache,
and Bitcoin DNS seeds. Update this guide whenever subscription tiers, model
allocation policy, or operational conventions change.

## Ralph provider subscriptions and model balance

Ralph runs primarily on **OpenAI (Codex Pro)** and **Gemini (Antigravity)**
with a minimal, Opus-only **Claude (Anthropic)** footprint for key
verification and paired adversarial stages:

| Provider | Subscription | Backend | Primary Ralph responsibilities |
| --- | --- | --- | --- |
| **OpenAI (Codex)** | **Pro ($200/mo)** | CLIProxyAPI (`127.0.0.1:8317`) | Core `gpt-6.2-sol` stages (`router`, `historical_context`, `independent`, `judge`, `adversarial`, `script`, `crypto`, `design`, `alternatives`, `tests`, `commit_flow`, `challenger`, `reconciliation`), `gpt-6.3-astra` flagship/high-profile passes (`write_verifier`, `adversarial`/`challenger`/`design` high, post-mortem confirmation), `gpt-6.1-sol` (`followup`, post-mortem triage), and `gpt-6-luna` (`feedback`) |
| **Gemini (Google)** | **$200/mo** | Antigravity CLI (`agy`) | Parallel diversity passes (`adversarial_agy` on `gemini-4-neon-xhigh`, `design_agy`, `alternatives_agy`), `formal` pass 1, refusal rephrasing, `archaeologist`, `agy` specialist audits (`state`, `concurrency`, `public_contract`, `gui`, `build`, `symbol_usage`), and `ralph-daily-audit` |
| **Claude (Anthropic)** | **Minimal Opus footprint** | CLIProxyAPI (`127.0.0.1:8317`) | `verifier` (+ `concept_verifier`/`backport_assessment`), `adversarial_claude`, and `formal` pass 2 |

Guidelines when adjusting Ralph models (in `~/src/nix/pkgs/ralph/agents/*/config.toml`
or `hosts/nero/ralph-audit.nix`):

- **Keep Claude minimal:** avoid adding new Claude stages unless cross-family
  isolation or paired adversarial diversity specifically justifies Opus.
- **Keep Gemini (`agy`) pulling its weight** on its $200 pool for
  `agy`-compatible discovery/concept audits rather than putting everything on
  OpenAI.
- **Check live utilization before rebalancing:** review
  `https://review.fish.foo/stats/usage/` and `https://review.fish.foo/stats/tokens/`
  (plus subscription quota status in `stats.json`). If OpenAI ever runs hot,
  the lowest-impact levers are dropping `router` / `historical_context` from
  `gpt-6.2-sol` `high` to `medium`, or moving another `focused` specialist onto
  Gemini Neon.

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
