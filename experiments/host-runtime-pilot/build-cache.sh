#!/usr/bin/env bash
# Runs only on the disposable native Linux builder.
set -euo pipefail
umask 077
out=$1
rev=828ffec8b1250c7da95df78d6ce27857ae9a8df7
ref=github:can1357/oh-my-pi/$rev
system=$(nix eval --impure --raw --expr 'builtins.currentSystem')
case "$system" in aarch64-linux|x86_64-linux) ;; *) exit 2;; esac
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
mkdir -p "$out/cache" "$out/notices"
root=$(nix build --max-jobs 1 --cores 2 --no-link --print-out-paths "$ref")
mkdir "$work/home"
HOME="$work/home" "$root/bin/omp" --version | tee "$out/version.txt"
grep -Fw '19.3.0' "$out/version.txt"
nix flake metadata --json "$ref" > "$work/source.json"
test "$(jq -r .revision "$work/source.json")" = "$rev"
jq '{revision, narHash:.locked.narHash, url:.lockedUrl, locked, locks}' "$work/source.json" > "$out/source.json"
src=$(jq -r .path "$work/source.json")
cmp "$src/LICENSE" "$root/share/doc/omp/LICENSE"
{ cat "$src/packages/coding-agent/THIRD-PARTY-NOTICES.txt"; echo; cat "$src/packages/natives/THIRD-PARTY-NOTICES.txt"; } > "$work/notices"
cmp "$work/notices" "$root/share/doc/omp/THIRD-PARTY-NOTICES.txt"
cp "$root/share/doc/omp/"{LICENSE,THIRD-PARTY-NOTICES.txt} "$out/notices/"
nix-store --generate-binary-cache-key "centaur-omp-pilot-$system-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT-1" "$work/cache.key" "$out/public-key.txt"
nix copy --to "file://$out/cache?compression=zstd&secret-key=$work/cache.key" "$root"
nix path-info --recursive --json "$root" > "$work/paths.json"
python3 "$(dirname "$0")/receipt.py" "$out" "$work/paths.json" "$root" "$system"
