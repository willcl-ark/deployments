#!/usr/bin/env bash
# Called by the queue worker with /srv/bench as its working directory.
set -euo pipefail

if [[ $# != 3 || ! $1 =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]*$ || ! $2 =~ ^[0-9a-f]{40}$ ]]; then
    echo "Usage: build-and-run.sh LABEL FULL_COMMIT REPO_URL" >&2
    exit 2
fi
revision=$2
repo=$3
series="$1-${revision:0:12}"
binary="bin/$series"
bix=github:bitcoin-dev-tools/bix/eef14aeccfca9af88ab2a60487e71ab5fdcb123e

# A manually started measurement may also hold the runner's lock.
exec 9>>.lock
flock 9
if [[ -e "$binary" ]]; then
    read -r built_revision < "$binary.build"
    read -r digest recorded_path < <(tail -n 1 "$binary.build")
    if [[ "$built_revision" != "$revision" || "$recorded_path" != "$binary" ]] ||
        ! printf '%s  %s\n' "$digest" "$binary" | sha256sum --status --check; then
        echo "Existing $binary does not match the requested build" >&2
        exit 1
    fi
else
    mkdir -p bin builds profiles
    # Retain the exact source and build directory for debugging this binary.
    work=$(mktemp -d "$PWD/builds/$series.XXXXXXXX")
    git init -q "$work/src"
    git -C "$work/src" fetch --depth=1 -- "$repo" "$revision"
    git -C "$work/src" checkout --detach FETCH_HEAD
    [[ $(git -C "$work/src" rev-parse HEAD) == "$revision" ]]

    nix develop --profile "$PWD/profiles/bix-clang-eef14ae" "$bix#clang" \
        --command bash -seu -- "$work" "$binary" "$revision" <<'BUILD'
work=$1
binary=$2
revision=$3
cmake -S "$work/src" -B "$work/build" -G Ninja \
    -DCMAKE_BUILD_TYPE=RelWithDebInfo -DBUILD_BENCH=OFF -DBUILD_TESTS=OFF \
    -DENABLE_IPC=ON -DWITH_EMBEDDED_ASMAP=ON -DWITH_ZMQ=OFF
cmake --build "$work/build" --target bitcoind -j4
mkdir -p "$work/stage/bin"
install -m755 "$work/build/bin/bitcoind" "$work/stage/$binary"
(
    cd "$work/stage"
    { echo "$revision"; "$CXX" --version; sha256sum "$binary"; } > "$binary.build"
)
cp "$work/build/CMakeCache.txt" "$binary.cmake"
mv "$work/stage/$binary.build" "$binary.build"
# Publish the binary last so an interrupted build never leaves a ready binary.
mv "$work/stage/$binary" "$binary"
BUILD
fi
exec 9>&-

# Each queued submission requests a new measurement, including explicit repeats.
BENCH_QUEUE_JOB=1 FORCE=1 exec ./run_matrix.sh "$series=$binary"
