#!/usr/bin/env bash
# Pinned Framework-only review. All Centaur workspace and launcher state is disposable.
set -euo pipefail
umask 077
fail() { echo "$*" >&2; exit 1; }
[[ $(uname -sm) = "Linux x86_64" && $EUID != 0 ]] || fail 'Run this in Console on the Framework as your usual user.'
case $#:${1-} in
    0:) [[ -f /etc/NIXOS && -n ${XDG_RUNTIME_DIR:-} && ( -n ${WAYLAND_DISPLAY:-} || -n ${DISPLAY:-} ) ]] ||
            fail 'Open Console from your Framework NixOS desktop.' ;;
    1:--check-package) ;;
    *) fail 'Unexpected launcher option.' ;;
esac

base=/nix/store/8wzr23gmb6ql3v96fkzrrfzrkifl0fhv-centaur-gtk4-preview-0.4.1
root=/nix/store/ixqlbnc0m45f305r173k98czwsqa0m5f-centaur-gtk4-preview-0.4.1
python=/nix/store/65xf95w5sizzpn7rk17h3d30rqa73663-python3-3.14.10-env/bin/python3
public=https://mattatgit-centaur.cachix.org
public_key='mattatgit-centaur.cachix.org-1:ouvsfGud6lFrvNNxpE1S5yGkNFm9J2WKtnIm38OSQ58='
url='https://nightly.link/mattatgit/Centaur/actions/runs/47733685291/centaur-framework-4437bdb.zip'
digest='2fb5576b2e26a3aa4e2eca3a9c04341c543e3ac0a2e42c8366c9cca6814a9259'
signer='centaur-framework-4437bdb-1:S3YpOcXG/tB+6HTLldd+Qwh0hJmFVewjsOc+KVxXHCU='
tmp=$(mktemp -d)
observer=
cleanup() {
    if [[ -n $observer ]]; then
        kill "$observer" 2>/dev/null || true
        wait "$observer" 2>/dev/null || true
    fi
    rm -rf -- "$tmp"
}
trap cleanup EXIT
opts=(--option max-jobs 0 --option builders '' --option fallback false --option require-sigs true --option substituters '')
nx=(nix --extra-experimental-features nix-command "${opts[@]}")
echo 'Fetching the precompiled Framework review package…'
curl --fail --silent --show-error --location --connect-timeout 20 --max-time 600 --retry 2 \
    --proto '=https' --proto-redir '=https' "$url" -o "$tmp/review.zip"
printf '%s  %s\n' "$digest" "$tmp/review.zip" | sha256sum --check --status || fail 'The review archive did not match GitHub’s recorded checksum.'
"${nx[@]}" store verify --no-contents --store "$public" --sigs-needed 1 --option trusted-public-keys "$public_key" "$base"
"${nx[@]}" copy --from "$public" "$base"
[[ -x $python ]] || fail 'The published base did not supply the expected Python runtime.'
"$python" -I -m zipfile -e "$tmp/review.zip" "$tmp/package"
bundle="$tmp/package"
[[ $(cat "$bundle/key.pub") = "$signer" ]] || fail 'Unexpected review signing key.'
mapfile -t paths < "$bundle/paths.txt"
for path in "${paths[@]}"; do
    [[ $path =~ ^/nix/store/[0-9abcdfghijklmnpqrsvwxyz]{32}-[A-Za-z0-9.+_?=-]+$ ]] || fail 'Invalid review store path.'
done
grep -Fqx "$root" "$bundle/paths.txt" || fail 'The reviewed Centaur package is missing.'
cache="file://$bundle/cache"
"${nx[@]}" store verify --no-contents --store "$cache" --sigs-needed 1 --option trusted-public-keys "$signer" "${paths[@]}"
copy=(--extra-experimental-features nix-command "${opts[@]}" --option extra-trusted-public-keys "$signer" copy --no-recursive --from "$cache" "${paths[@]}")
if ! nix "${copy[@]}" 2>"$tmp/import.log"; then
    if grep -Eqi 'signature|not signed|untrusted|restricted setting|not trusted' "$tmp/import.log" && [[ -x /run/current-system/sw/bin/nix ]]; then
        echo 'Nix needs your Framework login password once to import this signed review binary.'
        sudo -- /run/current-system/sw/bin/nix "${copy[@]}"
    else
        cat "$tmp/import.log" >&2
        exit 1
    fi
fi
for path in "${paths[@]}"; do
    expected=$(nix-store --store "$cache" --query --hash "$path")
    installed=$(nix-store --query --hash "$path")
    [[ $expected = "$installed" ]] || fail "A local binary differs from the signed review package: $path"
done
"${nx[@]}" store verify --no-trust "${paths[@]}"
version=$("$root/bin/centaur-gtk4" --version)
[[ $version = 'Centaur GTK4 0.4.1+4437bdb' ]] || fail "Unexpected version: $version"
echo "$version"
if [[ ${1-} = --check-package ]]; then
    "$python" -I "$bundle/launch.py" --self-test "$root"
    exit 0
fi
study="${XDG_STATE_HOME:-$HOME/.local/state}/centaur-acceptance/phase1-4437bdb"
mkdir -p "$study"
nix-store "${opts[@]}" --option substitute false --add-root "$study/candidate" --indirect --realise "$root" >/dev/null
# Print only revision and source fingerprints for this disposable workspace.
# A chat reply produces a fresh reading even when the app stays identical.
"$python" -I -u - "$study/workspace/projects" <<'PY' &
import hashlib
import json
from pathlib import Path
import sys
import time

projects = Path(sys.argv[1])
seen = {}
last = {}
while True:
    for state in projects.glob("*/.centaur/state.json"):
        try:
            stamp = state.stat().st_mtime_ns
            if seen.get(state) == stamp:
                continue
            project = json.loads(state.read_bytes())
            source = state.parents[1] / "App.gtk.json"
            digest = hashlib.sha256(source.read_bytes()).hexdigest()
            messages = project.get("messages", [])
            reading = (len(messages), project["revision"], digest)
            if last.get(state) != reading:
                print(f"Project {state.parents[1].name[:8]} · {len(messages)} chat entries · "
                      f"revision {project['revision']} · source {digest[:16]}", flush=True)
                last[state] = reading
            seen[state] = stamp
        except (OSError, KeyError, ValueError):
            continue
    time.sleep(1)
PY
observer=$!
"$python" -I "$bundle/launch.py" "$root"
