set positional-arguments

# Nero operations.
mod nero 'hosts/nero/justfile'
# Benchmark host operations.
mod beelink 'hosts/beelink/justfile'
# ARM builder operations.
mod guix-arm-builder 'hosts/guix-arm-builder/justfile'
# fish.foo operations.
mod fish-foo 'hosts/fish-foo/justfile'

# List commands.
[private]
default:
    @just --list

# List configured hosts.
hosts:
    nix eval --json --no-update-lock-file .#nixosConfigurations --apply builtins.attrNames

# Evaluate all host configurations.
check:
    nix flake check --no-build --all-systems --no-update-lock-file

# Build a host locally without activation.
build host:
    nix build --no-update-lock-file --no-link ".#nixosConfigurations.$1.config.system.build.toplevel"

# Build and activate remotely; accepts all.
switch host:
    @just switch-"$1"

# Update the five always-on hosts.
[private]
switch-all: switch-nero switch-beelink switch-fish-foo switch-kestrel switch-guix-publish-2

# Show branches and worktrees that still need attention in both repositories.
deployment-status:
    #!/usr/bin/env bash
    set -euo pipefail
    for repo in . "$HOME/src/nix"; do
        git -C "$repo" worktree list
        git -C "$repo" branch -v --no-merged master
    done

# Return only the store path on stdout so both Nero recipes use the verified commit.
[private]
nero-switch-source:
    #!/usr/bin/env bash
    set -euo pipefail
    if [[ $(git branch --show-current) != master ]]; then
        echo 'Switch Nero from the deployments master branch.' >&2
        exit 1
    fi
    rev=$(git rev-parse HEAD)
    changes=$(git status --porcelain --untracked-files=normal)
    if [[ -n "$changes" ]]; then
        echo 'Commit or set aside local changes before switching Nero.' >&2
        echo "$changes" >&2
        exit 1
    fi
    git fetch --quiet origin refs/heads/master:refs/remotes/origin/master
    if [[ "$rev" != "$(git rev-parse origin/master)" ]]; then
        echo 'Deployments master must match origin/master before switching Nero.' >&2
        exit 1
    fi
    source=$(nix flake prefetch --json "git+file://$PWD?rev=$rev" | jq -er '.storePath')
    pin=$(jq -er '.nodes as $nodes | $nodes[$nodes[.root].inputs["nero-will-nix"]].locked
        | select(.type == "github" and .owner == "willcl-ark" and .repo == "nix")
        | .rev | select(test("^[0-9a-f]{40}$"))' "$source/flake.lock")
    git -C "$HOME/src/nix" fetch --quiet origin refs/heads/master:refs/remotes/origin/master
    if ! git -C "$HOME/src/nix" merge-base --is-ancestor "$pin" origin/master; then
        echo "Nero's Nix pin $pin must be on nix origin/master." >&2
        exit 1
    fi
    echo "Switching Nero with deployments $rev and nix $pin" >&2
    echo "$source"

# Update Nero.
[private]
switch-nero:
    #!/usr/bin/env bash
    set -euo pipefail
    mkdir -p "${XDG_CACHE_HOME:-$HOME/.cache}/deployments"
    exec 9>"${XDG_CACHE_HOME:-$HOME/.cache}/deployments/nero.lock"
    echo 'Waiting for the Nero deployment lock...'
    flock 9
    just deployment-status
    source=$(just nero-switch-source)
    just nero-wait-for-activation
    NIX_SSHOPTS='-p 2222' nixos-rebuild switch --flake "path:$source#nero" --build-host root@nero --target-host root@nero --no-reexec --no-update-lock-file
    just deployment-status

# An activation can outlive its SSH connection or predate the local lock.
[private]
nero-wait-for-activation:
    #!/usr/bin/env bash
    set -euo pipefail
    echo 'Waiting for any existing Nero activation...'
    ssh -p 2222 root@nero '
        while true; do
            state=$(systemctl show nixos-rebuild-switch-to-configuration.service --property=ActiveState --value) || exit
            case "$state" in
                active|activating|reloading|deactivating) sleep 5 ;;
                inactive|failed) break ;;
                *) echo "Unexpected activation state: $state" >&2; exit 1 ;;
            esac
        done
    '

# Update Beelink.
[private]
switch-beelink:
    nixos-rebuild switch --flake .#beelink --build-host root@beelink --target-host root@beelink --no-reexec --no-update-lock-file

# Update fish.foo.
[private]
switch-fish-foo:
    nixos-rebuild switch --flake .#fish-foo --build-host root@fish.foo --target-host root@fish.foo --no-reexec --no-update-lock-file

# Update CDash through sudo.
[private]
switch-kestrel:
    nixos-rebuild switch --flake .#kestrel --build-host satoshi@kestrel --target-host satoshi@kestrel --sudo --no-reexec --no-update-lock-file

# Update the Guix publisher.
[private]
switch-guix-publish-2:
    nixos-rebuild switch --flake .#guix-publish-2 --build-host root@guix-publish-2 --target-host root@guix-publish-2 --no-reexec --no-update-lock-file

# Update ARM when running; excluded from all.
[private]
switch-guix-arm-builder:
    NIX_SSHOPTS="-i $HOME/.ssh/guix-builder-aarch64.pem" nixos-rebuild switch --flake .#guix-arm-builder --build-host root@arm-guix-builder --target-host root@arm-guix-builder --no-reexec --no-update-lock-file

# Rsync, then evaluate and switch on the host.
switch-remote host:
    @just switch-remote-"$1"

# Update always-on hosts; excludes ARM.
[private]
switch-remote-all: switch-remote-nero switch-remote-beelink switch-remote-fish-foo switch-remote-kestrel switch-remote-guix-publish-2

# Sync and switch Nero remotely.
[private]
switch-remote-nero:
    #!/usr/bin/env bash
    set -euo pipefail
    mkdir -p "${XDG_CACHE_HOME:-$HOME/.cache}/deployments"
    exec 9>"${XDG_CACHE_HOME:-$HOME/.cache}/deployments/nero.lock"
    echo 'Waiting for the Nero deployment lock...'
    flock 9
    just deployment-status
    source=$(just nero-switch-source)
    just nero-wait-for-activation
    rsync -az --checksum --delete --mkpath --exclude='.git' --filter=':- .gitignore' -e 'ssh -p 2222' "$source/" root@nero:/var/lib/nixos-deployments/
    ssh -p 2222 root@nero 'nixos-rebuild switch --flake path:/var/lib/nixos-deployments#nero --no-update-lock-file'
    just deployment-status

# Sync and switch Beelink remotely.
[private]
switch-remote-beelink:
    rsync -az --delete --mkpath --exclude='.git' --filter=':- .gitignore' ./ root@beelink:/var/lib/nixos-deployments/
    ssh root@beelink 'nixos-rebuild switch --flake path:/var/lib/nixos-deployments#beelink --no-update-lock-file'

# Sync and switch fish.foo remotely.
[private]
switch-remote-fish-foo:
    rsync -az --delete --mkpath --exclude='.git' --filter=':- .gitignore' ./ root@fish.foo:/var/lib/nixos-deployments/
    ssh root@fish.foo 'nixos-rebuild switch --flake path:/var/lib/nixos-deployments#fish-foo --no-update-lock-file'

# Sync and switch CDash through sudo.
[private]
switch-remote-kestrel:
    rsync -az --delete --mkpath --exclude='.git' --filter=':- .gitignore' --rsync-path='sudo -n rsync' ./ satoshi@kestrel:/var/lib/nixos-deployments/
    ssh satoshi@kestrel 'sudo -n nixos-rebuild switch --flake path:/var/lib/nixos-deployments#kestrel --no-update-lock-file'

# Sync and switch the Guix publisher remotely.
[private]
switch-remote-guix-publish-2:
    rsync -az --delete --mkpath --exclude='.git' --filter=':- .gitignore' ./ root@guix-publish-2:/var/lib/nixos-deployments/
    ssh root@guix-publish-2 'nixos-rebuild switch --flake path:/var/lib/nixos-deployments#guix-publish-2 --no-update-lock-file'

# Sync and switch ARM when running.
[private]
switch-remote-guix-arm-builder:
    rsync -az --delete --mkpath --exclude='.git' --filter=':- .gitignore' -e "ssh -i $HOME/.ssh/guix-builder-aarch64.pem" ./ root@arm-guix-builder:/var/lib/nixos-deployments/
    ssh -i "$HOME/.ssh/guix-builder-aarch64.pem" root@arm-guix-builder 'nixos-rebuild switch --flake path:/var/lib/nixos-deployments#guix-arm-builder --no-update-lock-file'

# Install a host, erasing its disks; see README.
deploy host:
    @just deploy-"$1"

# Fresh-install Nero.
[confirm('Erase the disks on Nero and install NixOS?')]
[private]
deploy-nero:
    nix run --no-update-lock-file .#nixos-anywhere -- --flake .#nero --target-host root@nero --ssh-port 22 --extra-files "$HOME/.config/deployments/nero"

# Fresh-install Beelink on the Samsung and erase the Crucial for block inputs.
[confirm('Erase both Beelink SSDs and install NixOS on the Samsung 990 PRO?')]
[private]
deploy-beelink:
    nix run --no-update-lock-file .#nixos-anywhere -- --flake .#beelink --target-host root@beelink --extra-files "$HOME/.config/deployments/beelink"

# Fresh-install fish.foo.
[confirm('Erase the disks on fish.foo and install NixOS?')]
[private]
deploy-fish-foo:
    nix run --no-update-lock-file .#nixos-anywhere -- --flake .#fish-foo --target-host root@fish.foo --ssh-port 22 --extra-files "$HOME/.config/deployments/fish-foo"

# Fresh-install CDash.
[confirm('Erase the disks on CDash and install NixOS?')]
[private]
deploy-kestrel:
    nix run --no-update-lock-file .#nixos-anywhere -- --flake .#kestrel --target-host root@kestrel --ssh-port 22 --kexec-extra-flags --kexec-syscall --extra-files "$HOME/.config/deployments/kestrel"

# Fresh-install the Guix publisher.
[confirm('Erase the disks on guix-publish-2 and install NixOS?')]
[private]
deploy-guix-publish-2:
    nix run --no-update-lock-file .#nixos-anywhere -- --flake .#guix-publish-2 --target-host root@guix-publish-2 --ssh-port 22 --extra-files "$HOME/.config/deployments/guix-publish-2"

# Fresh-install the ARM builder.
[confirm('Erase the disks on the ARM Guix builder and install NixOS?')]
[private]
deploy-guix-arm-builder:
    nix run --no-update-lock-file .#nixos-anywhere -- --flake .#guix-arm-builder --target-host root@arm-guix-builder --ssh-port 22 -i "$HOME/.ssh/guix-builder-aarch64.pem"
