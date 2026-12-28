# Server deployments

This flake is the deployment entry point for Nero, Beelink, fish.foo, Kestrel for CDash,
Guix publish and the on-demand ARM Guix builder. Server configurations share a
pinned `nixos-unstable` and SOPS-Nix. Other service modules retain their existing
independent pins. Deployment commands are explicit per-host just recipes.

```sh
nix develop
just hosts
just --dry-run switch-all
just check
just build nero
just switch nero
just switch beelink
just switch all
just switch-remote nero
```

`switch` evaluates locally, builds on the target, and activates there with
`nixos-rebuild`. CDash on Kestrel uses `satoshi` with sudo; the other machines use root.
It does not synchronize or overwrite `/etc/nixos`. Run future deployments here.
SSH aliases and identities come from your SSH configuration, with Nero's port
2222 and the ARM identity path set in their just recipes. Kestrel uses the
`kestrel` SSH alias and its configured identity, with `satoshi` for updates.

Before either Nero switch, run `just deployment-status` to inspect worktrees
and unmerged branches here and in `~/src/nix`. The recipes show that status
before and after activation. They require a clean deployments `master` matching
the freshly fetched `origin/master`. They also fetch `origin/master` in
`~/src/nix` and check that its history contains the locked `nero-will-nix`
revision. An older landed pin is fine. Both repositories need Git remote access.

Both Nero commands use a Nix store snapshot of the verified Git commit.
`just switch nero` evaluates that snapshot locally. `just switch-remote nero`
syncs it to Nero for evaluation. Use `just build nero` for work in progress.
After verification, remove the task's merged worktrees and branches and run
`just deployment-status` again. Other worktrees are left alone.

`switch-remote HOST` rsyncs the source into `/var/lib/nixos-deployments`
and runs `nixos-rebuild` there over SSH. Evaluation, dependency downloads,
compilation and activation all happen on the server, reducing laptop traffic.
For other hosts the source is the working tree, including uncommitted edits.
The sync excludes `.git` and gitignored files, and
deletes stale files from that dedicated directory. It leaves `/etc/nixos` alone.
CDash uses sudo for both the sync and rebuild. No lock pins are updated.

`switch-remote all` covers Nero, Beelink, fish.foo, CDash and guix-publish-2.
Use `switch-remote guix-arm-builder` explicitly when ARM is running. Preview the
commands with `just --dry-run switch-remote-all` or a per-host recipe such as
`just --dry-run switch-remote-fish-foo`.

`switch all` updates the five always-on hosts sequentially and stops on the
first error. It does not roll back hosts already updated. The ARM builder is
normally powered off; update it explicitly with `just switch guix-arm-builder`
when it is running. `check` includes ARM. Local ARM builds
need an aarch64 builder or emulation.

`just --dry-run switch-nero` prints the command without connecting. Use the
per-host recipe name for previews; `just --dry-run switch nero` only prints the
call to that recipe. `check` checks the flake and evaluates system derivations
without building them. `build HOST` builds locally without activation.
Commands require a current lock file and do not update pins automatically.

Both Nero switch recipes acquire the same local lock before syncing or building.
Repeated invocations from this user on this workstation wait for the preceding
one, including across repository checkouts. They also wait for a remote activation
that survived an interrupted SSH connection or started before locking was added.
The lock is held through activation. Ralph's running reviews continue. Waiting
commands use the working tree as it exists when they acquire the lock.
Deployments from other workstations or direct nixos-rebuild commands are not
covered; coordinate those separately.


## Layout

- `flake.nix`, `flake.lock`: host construction and pinned dependencies.
- `hosts.nix`: host architectures and service input groups.
- `justfile`: deployment targets, SSH settings and commands.
- `hosts/<name>/`: hardware, networking and service configuration.
- `packages/`: shared package definitions, currently Caddy with Cloudflare DNS.
- `modules/common.nix`: shared defaults, overridable by host definitions.
- `public-keys/will.pub`: admin SSH public key shared by all hosts.
- `modules/dnsseed.nix`: Nero's DNS seed and Caddy configuration.
- `secrets/<host>/`: encrypted files and public signatures.
- `.sops.yaml`: recipient rules scoped to those paths.

The common module sets UTC, `en_GB.UTF-8`, SSH key authentication, flakes and
the shared tools: Git, htop, curl and Ghostty terminfo. It grants the admin key
root access by default. CDash instead grants that same key to `satoshi` with sudo
and disables root SSH. ARM retains its separate builder key as well.

Add settings or tools in `modules/common.nix` to apply them everywhere. Host
package lists add to the shared list. Ordinary host settings override the
common `lib.mkDefault` values, for example `time.timeZone = "Europe/London";`.
Editors, service packages, users, network configuration and SSH port exceptions
remain in host files. Keep `system.stateVersion` at its existing value when
changing nixpkgs.

Beelink is a dedicated Bitcoin Core benchmark machine. Its operator workspace
is `/srv/bench` on the new OS SSD. The original disk holds read-only benchmark
inputs under `/mnt/data`. The local operator guide covers building with
bix, preparing inputs, collecting measurements and publishing results.
See [the benchmark guide](hosts/beelink/AGENTS.md).

Nero runs the Ralph PR review service alongside Forgejo, Guix substitutes,
Niks3, and DNS seeds. See [Nero's operator guide](hosts/nero/AGENTS.md) for
Ralph's provider subscription tiers and model-balance conventions.

Fish.foo is self-contained in this repository. Its rendezvous server, availability watchdog, Telegram command
handler and application tests live in `hosts/fish-foo/app/`; the Nix modules
reference those files directly. Edit and deploy fish.foo here with
`just switch-remote fish-foo`. The old `/home/will/src/fish.foo` checkout is no
longer an input or deployment entry point. Other reusable services come from
pinned module repositories.

Run fish.foo's application tests without contacting Telegram or live services:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s hosts/fish-foo/app -p 'test_*.py'
```

The next fish.foo switch from this repository also moves the host from its
legacy NixOS 25.11 configuration to this flake's pinned 26.11 configuration.

## Host operations

Host-specific commands live in `hosts/<name>/justfile`, loaded as native just
modules. The root justfile only declares their namespaces:

```sh
just nero                         # List Nero commands
just nero logs signet
just nero guix-queue
just nero guix-submit COMMIT
just beelink status
just beelink ssh
just guix-arm-builder status
just fish-foo ssh
```

These recipes manage the configured hosts over SSH. Nero's former `arm-status`
and `arm-poweroff` are now `just guix-arm-builder status` and
`just guix-arm-builder poweroff`. Use `just switch guix-arm-builder` to update
that host. Deployment recipes remain at the top level.

Nero's Python-backed `review-pr` remains in `/home/will/src/nero`.
Update pinned inputs with `nix flake update INPUT`.

## First installation

`deploy` uses nixos-anywhere and erases the disks declared by the host's Disko
configuration. It targets the same hardware described in the host directory.
Check disk identifiers and the installation SSH target in `justfile` before
using it. Rescue SSH is usually port 22, including Nero.

```sh
just --yes --dry-run deploy-nero
just deploy nero
```

The per-host recipe uses just's built-in confirmation before installation.
There is no `deploy-all` recipe. `just deploy beelink` erases both SSDs in
[Beelink's Disko layout](hosts/beelink/disko.nix). The Samsung 990 PRO 2 TB
holds EFI and root. The Crucial 1 TB holds the reference corpus. Check the
models and serials with `lsblk -d -o NAME,MODEL,SERIAL,SIZE` before installation.

For a fresh identity, generate Beelink's new Ed25519 SSH host key off-host,
add its age recipient to the Beelink rule in `.sops.yaml` and run
`sops updatekeys secrets/beelink/secrets.yaml` with an authorized identity.
Stage the new key pair as described below. This restores access to the
encrypted tunnel token after the wipe. Keep the current Beelink tunnel route
pointing at `http://127.0.0.1:8080`. Authenticate agent CLIs as `will`
after installation. Check the two mounts, dashboard and tunnel, then run the
workspace smoke test before starting a new baseline.

Before installing, prepare `$HOME/.config/deployments/HOST/` as a directory
tree matching the destination filesystem. nixos-anywhere copies it with
`--extra-files`. Place the host's existing private identity at:

| Host | Path inside that directory |
| --- | --- |
| nero | `var/lib/sops-nix/key.txt` |
| beelink | `etc/ssh/ssh_host_ed25519_key` and its `.pub` |
| fish-foo | `root/.config/sops/age/keys.txt` |
| kestrel | `etc/ssh/ssh_host_ed25519_key` |
| guix-publish-2 | `var/lib/sops-nix/key.txt` |

For example, prepare Nero's files once using its existing age identity:

```sh
umask 077
install -Dm600 /path/to/existing/nero.txt \
  "$HOME/.config/deployments/nero/var/lib/sops-nix/key.txt"
```

Use identities that match the recipients in `.sops.yaml`. CDash needs its
existing SSH host private key, not your login key. Include its public companion
at `etc/ssh/ssh_host_ed25519_key.pub`. The ARM builder needs no extra files.
These directories persist for reuse; the recipes do not generate or check keys.

Keep private keys outside this Git repository. Existing Nero and Guix private
identities remain in their old repositories' ignored `keys/` directories until
you place them in your private key storage. A switch uses keys already installed
on each host and needs no local SOPS identity.

## Secrets

Edit from the repository root, for example:

```sh
sops secrets/beelink/secrets.yaml
sops secrets/nero/secrets.yaml
```

Ciphertext was copied unchanged. The SOPS recipient sets and runtime key paths
remain as before. Nero retains a recipient shared with the excluded old DNS
seed host. Its DNSSEC and Guix files remain separate encrypted files. The Guix
`.asc` files are public detached signatures and are excluded from SOPS rules.

After intentionally changing a recipient rule, run `sops updatekeys` on the
specific affected encrypted file. Moving these files did not require a rekey.
Never add private age or SSH identities to the flake: tracked sources enter the
Nix store. The shared flake contains all hosts' ciphertext, while recipient
rules continue to control which identities can decrypt each file.

## Updates and verification

```sh
nix flake update nixpkgs
just check
just build nero
just switch nero
```

Update a service input separately, for example `nix flake update nero-will-nix`.
The group prefixes preserve old service revisions; they do not imply different
server nixpkgs versions. Review `flake.lock` before switching. Build and inspect
one host at a time for the first unstable rollout.

Use `just --dry-run switch-all` to inspect routing, `just check` for evaluation,
and `just build HOST` to verify builds without activation.
[Migration notes](docs/migration.md) record the source inventory and comparison
checks. `implementation.md` records local design decisions and is not committed.

## Kestrel CDash host

`kestrel` replaces the former `cdash-server` host name. It serves
`https://cdash.fish.foo` on the existing machine at `46.225.46.115`.
Use `just build kestrel` to build without activation. Future updates use
`just switch kestrel` or `just switch-remote kestrel`.

The pinned `cdash-src` input supplies the CDash 5.7.0 package and service module,
including the 192 MiB upload limit, 256 MiB request limit and 2000-second
submission timeouts. Host settings live in `hosts/kestrel/`. Keep the existing
database, `/var/lib/cdash`, and application key
when switching. The project's 5 GiB attachment quota is stored in its database.
Back up that database before upgrading; a NixOS rollback cannot undo migrations.

### Kestrel monitoring

Netdata monitors Kestrel with Telegram alerts to the same bot and chat as Nero.
It uses the default nixpkgs package without the bundled cloud UI, and its HTTP
API listens on localhost only. Root filesystem space and inode usage
warn above 80% and become critical above 90%. Estimated time until full warns
below eight hours and becomes critical below two hours. Each of Netdata's three
storage tiers has a 256 MiB retention limit.

Stock memory and swap alerts warn above 90% use and become critical above 98%.
Explicit service alerts cover PostgreSQL, Caddy, nginx, PHP-FPM and the CDash
worker when they remain non-active for a minute. These checks observe loaded
systemd units; they do not detect a removed unit or a stalled queue in an active
worker. They are not database query or backup-integrity checks.

Fish.foo checks Nero's existing public endpoints and `https://cdash.fish.foo/`
every minute. CDash must return HTTP 200 after at most five HTTPS redirects,
with normal TLS verification. Each
host has independent outage counters: three consecutive failing checks trigger
an alert, continuing outages repeat hourly, and recovery sends a notification.
The Telegram `/status` command runs fresh checks and groups results by host.
These availability checks do not exercise build submission or report disk usage.

The first switch to the two-host watchdog resets the old Nero outage counters.
The command poller's saved Telegram offset is retained. The existing
`nero-downtime` timer and `nero-telegram-commands` service names are unchanged.

The bot token is separately encrypted in `secrets/kestrel/telegram.sops.yaml`
for the existing Kestrel and operator identities. Token changes restart Netdata.
No new identity or bot is needed. Monitoring takes effect after switching
Kestrel, and the external checks after switching fish.foo. Switch Nero to remove
its duplicate CDash HTTP check. Neither activation nor
Telegram delivery is verified by a local build.
