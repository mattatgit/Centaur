#!/usr/bin/env bash
set -euo pipefail
umask 077
root=/nix/store/ixqlbnc0m45f305r173k98czwsqa0m5f-centaur-gtk4-preview-0.4.1
base=/nix/store/8wzr23gmb6ql3v96fkzrrfzrkifl0fhv-centaur-gtk4-preview-0.4.1
public=https://mattatgit-centaur.cachix.org
cache_key='mattatgit-centaur.cachix.org-1:ouvsfGud6lFrvNNxpE1S5yGkNFm9J2WKtnIm38OSQ58='
review="$RUNNER_TEMP/review"
full="$RUNNER_TEMP/signed-cache"
mkdir -p "$review/cache/nar"
test "$(git rev-parse HEAD)" = "$APPROVED"
test "$(nix build --no-update-lock-file --no-link --print-out-paths .#gtk4-preview)" = "$root"
test "$("$root/bin/centaur-gtk4" --version)" = 'Centaur GTK4 0.4.1+4437bdb'
export LC_ALL=C
nix path-info -r --store "$public" "$base" | sort > "$RUNNER_TEMP/base-paths"
nix path-info -r "$root" | sort > "$RUNNER_TEMP/all-paths"
comm -23 "$RUNNER_TEMP/all-paths" "$RUNNER_TEMP/base-paths" > "$review/paths.txt"
grep -Fxq "$root" "$review/paths.txt"
nix-store --generate-binary-cache-key centaur-framework-4437bdb-1 "$RUNNER_TEMP/key" "$review/key.pub"
nix copy --to "file://$full?secret-key=$RUNNER_TEMP/key&compression=zstd" "$root"
cp "$full/nix-cache-info" "$review/cache/"
while IFS= read -r path; do
    id=${path##*/}; info=${id%%-*}.narinfo
    nar=$(sed -n 's/^URL: //p' "$full/$info")
    [[ $nar =~ ^nar/[a-z0-9]+\.nar\.zst$ ]]
    cp "$full/$info" "$review/cache/"
    cp -n "$full/$nar" "$review/cache/nar/"
done < "$review/paths.txt"
# Restore into an empty store and verify signatures with this run's public key
# and the existing production cache key. Neither check has access to a builder.
cold="$RUNNER_TEMP/cold"
opts=(--option max-jobs 0 --option builders '' --option fallback false --option require-sigs true)
nix "${opts[@]}" copy --from "$public" --to "$cold" "$base"
mapfile -t paths < "$review/paths.txt"
nix "${opts[@]}" --option trusted-public-keys "$(cat "$review/key.pub")" copy --no-recursive --from "file://$review/cache" --to "$cold" "${paths[@]}"
nix store verify --store "$cold" -r --sigs-needed 1 --option trusted-public-keys "$(cat "$review/key.pub") $cache_key" "$root"
test "$(nix-store --store "$cold" -q --hash "$root")" = "$(nix-store -q --hash "$root")"
cp ../delivery/scripts/framework-review/launch.py "$review/"
python3 "$review/launch.py" --self-test "$root"
printf 'Verified %s\n' "$root"
wc -l "$review/paths.txt"
du -sh "$review"
