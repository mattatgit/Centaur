#!/usr/bin/env bash
# Start the reviewed binary in a persistent, disposable profile on either owner device.
# Installer supplies the full commit and both signed Centaur store paths after CI.
set -euo pipefail
umask 077
fail() { echo "$*" >&2; exit 1; }
[[ ( $# = 3 || $# = 4 ) && $1 =~ ^[0-9a-f]{40}$ ]] ||
  fail 'Expected the full candidate commit and its ARM64 and x86-64 Centaur store paths, optionally followed by a previous acceptance revision.'
[[ -f /etc/NIXOS && $EUID != 0 ]] || fail 'Run as your usual desktop user on NixOS.'
case $(uname -m) in
  aarch64) root=$2 ;;
  x86_64)  root=$3 ;;
  *) fail 'This candidate supports ARM64 and x86-64 NixOS.' ;;
esac
[[ $root =~ ^/nix/store/[0-9abcdfghijklmnpqrsvwxyz]{32}-centaur-gtk4-preview-0\.4\.0-preview$ ]] ||
  fail 'The candidate path does not name a pinned Centaur GTK4 preview binary.'
revision=$1
profile_revision=${4:-$revision}
[[ $profile_revision =~ ^[0-9a-f]{40}$ ]] || fail 'Invalid acceptance profile revision.'
study="${XDG_STATE_HOME:-$HOME/.local/state}/centaur-managed-agent-acceptance/$profile_revision"
if [[ $# = 4 && ! -d $study/workspace ]]; then
  fail 'The previous isolated acceptance workspace was not found on this computer.'
fi
binary="$study/candidate-$revision"
cache=https://mattatgit-centaur.cachix.org
key='mattatgit-centaur.cachix.org-1:ouvsfGud6lFrvNNxpE1S5yGkNFm9J2WKtnIm38OSQ58='
options=(--option max-jobs 0 --option builders '' --option fallback false --option require-sigs true --option substituters '')
nx=(nix --extra-experimental-features nix-command "${options[@]}")
mkdir -p "$study"/{home,config,data,state,cache,workspace,system-bin}

# A system-wide or per-user omp must not take precedence over the test profile.
# Other desktop programs (browser, portals, etc.) retain their usual system paths.
missing=()
for program in /run/current-system/sw/bin/*; do
  name=${program##*/}
  if [[ $name != omp && ! -e $study/system-bin/$name && ! -L $study/system-bin/$name ]]; then
    missing+=("$program")
  fi
done
if (( ${#missing[@]} )); then ln -s -t "$study/system-bin" -- "${missing[@]}"; fi
[[ ! -e $study/system-bin/omp && ! -e $study/home/.local/bin/omp ]] ||
  fail 'An external omp was found in the disposable test profile. Stop and tell Installer.'
: "${XDG_RUNTIME_DIR:?Start this command in your graphical NixOS desktop session.}"
desktop=(env -i HOME="$study/home" XDG_CONFIG_HOME="$study/config" XDG_DATA_HOME="$study/data"
  XDG_STATE_HOME="$study/state" XDG_CACHE_HOME="$study/cache" PATH="$study/system-bin"
  XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}"
  XDG_CURRENT_DESKTOP="${XDG_CURRENT_DESKTOP:-GNOME}" XDG_DATA_DIRS="${XDG_DATA_DIRS:-/run/current-system/sw/share}"
  WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-}" DISPLAY="${DISPLAY:-}" XAUTHORITY="${XAUTHORITY:-}"
  LANG="${LANG:-C.UTF-8}" GSK_RENDERER=cairo CENTAUR_PORT=0)

# The desktop client may not show a key enabled by the documented daemon-only
# cache setup. Verify the public signer explicitly and let the daemon enforce trust.
"${desktop[@]}" "${nx[@]}" store verify --store "$cache" --no-contents --sigs-needed 1 \
  --option trusted-public-keys "$key" "$root"
echo 'Fetching the precompiled Centaur candidate…'
"${desktop[@]}" "${nx[@]}" copy --from "$cache" "$root"
closure=$("${desktop[@]}" "${nx[@]}" path-info --offline --recursive "$root")
[[ $closure != *'-omp-19.3.0'* ]] || fail 'The candidate unexpectedly includes OMP in its closure.'
# Local builds of an input-addressed package can share a store path while differing in content.
remote_hash=$("${desktop[@]}" nix-store "${options[@]}" --store "$cache" --query --hash "$root")
local_hash=$("${desktop[@]}" nix-store "${options[@]}" --query --hash "$root")
[[ $local_hash = "$remote_hash" ]] || fail 'The local candidate differs from its signed public binary.'
"${desktop[@]}" nix-store "${options[@]}" --option substitute false --add-root "$binary" \
  --indirect --realise "$root" >/dev/null
version=$("${desktop[@]}" "$binary/bin/centaur-gtk4" --version)
[[ $version = "Centaur GTK4 0.4.0-preview+${revision:0:7}" ]] ||
  fail "The candidate reported an unexpected version: $version"
echo "$version"
echo "Disposable test profile: $study"
"${desktop[@]}" "$binary/bin/centaur-host" --stop-if-idle --data-dir "$study/workspace"
exec "${desktop[@]}" "$binary/bin/centaur-gtk4" --data-dir "$study/workspace"
