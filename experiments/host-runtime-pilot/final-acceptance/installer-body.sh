# The reviewed header sets cache, signer, root and the full closure digest.
set -euo pipefail
umask 077
fail() { echo "$*" >&2; exit 1; }
[ "$(id -u)" != 0 ] || fail "Run this as your normal desktop user."
[ -f /etc/NIXOS ] || fail "This setup is for NixOS."
profile="${XDG_STATE_HOME:-$HOME/.local/state}/nix/profiles/centaur-omp"
link="$HOME/.local/bin/omp"
if [ -n "${CENTAUR_AGENT:-}" ]; then
    [ -f "$CENTAUR_AGENT" ] && [ -x "$CENTAUR_AGENT" ] || fail "Your configured agent is unavailable. Check the existing setting."
    echo "Centaur already has a configured agent."
    exit 0
fi
existing=$(type -P omp || true)
managed_link() { [ -L "$link" ] && [ "$(readlink "$link")" = "$profile/bin/omp" ]; }
if [ -n "$existing" ] && { [ "$existing" != "$link" ] || ! managed_link; }; then
    echo "An existing OMP installation is available. Centaur can keep using it."
    exit 0
fi
if { [ -e "$link" ] || [ -L "$link" ]; } && ! managed_link; then
    [ -f "$link" ] && [ -x "$link" ] || fail "An existing shortcut needs attention. It was preserved."
    echo "Centaur already has an OMP executable."
    exit 0
fi

mkdir -p "$(dirname "$profile")" "$(dirname "$link")"
exec 9>"$profile.install-lock"
flock -x 9
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
opts=(--option max-jobs 0 --option builders "" --option fallback false --option substituters "" --option require-sigs true)
nx() { nix --extra-experimental-features nix-command "${opts[@]}" "$@"; }
inventory() {
    nx path-info --json --recursive "$@" "$root" > "$tmp/paths.json"
    local digest
    local required_signer=""
    if [ "$#" -gt 0 ]; then required_signer=${signer%%:*}:; fi
    digest=$(CENTAUR_RUNTIME_SIGNER="$required_signer" CENTAUR_RUNTIME_PATHS="$tmp/paths.json" nx eval --impure --raw --expr '
      let records = builtins.fromJSON (builtins.readFile (builtins.getEnv "CENTAUR_RUNTIME_PATHS"));
          signer = builtins.getEnv "CENTAUR_RUNTIME_SIGNER";
          signed = v: builtins.any (s: builtins.substring 0 (builtins.stringLength signer) s == signer) (v.signatures or []);
          canonical = builtins.mapAttrs (_: v: [ v.narHash v.narSize (builtins.sort builtins.lessThan v.references) ]) records;
      in assert signer == "" || builtins.all signed (builtins.attrValues records);
         builtins.hashString "sha256" (builtins.toJSON canonical)') || return 1
    [ "$digest" = "$closure_digest" ] || fail "The download differs from the reviewed package. Setup stopped."
}
if [ "$(readlink -f "$profile" || true)" != "$root" ]; then
    echo "Checking the signed Host runtime…"
    nx store verify --store "$cache" --recursive --no-contents --sigs-needed 1 --option trusted-public-keys "$signer" "$root" ||
        fail "The signed download could not be verified. Check your connection and try again later."
    inventory --store "$cache"
    echo "Downloading the Host runtime…"
    nx copy --from "$cache" "$root"
fi
nix-store "${opts[@]}" --option substitute false --add-root "$tmp/runtime" --indirect --realise "$root" >/dev/null
inventory
nx store verify --no-trust --recursive "$root"
mkdir "$tmp/empty-home"
version=$(env -i HOME="$tmp/empty-home" PATH=/bin:/usr/bin PI_OFFLINE=1 DISABLE_AUTOUPDATER=1 "$root/bin/omp" --version)
[ "$version" = "omp/19.3.0" ] || fail "The downloaded runtime reported an unexpected version."
# Create only our own discovery link. A failed activation removes a new link.
created=false
if ! managed_link; then
    ln -s "$profile/bin/omp" "$link" || fail "An existing shortcut was preserved."
    created=true
fi
if [ "$(readlink -f "$profile" || true)" != "$root" ]; then
    if ! nix-env "${opts[@]}" --option substitute false --profile "$profile" --set "$root"; then
        if "$created" && managed_link; then unlink "$link"; fi
        fail "Setup could not activate the runtime. Your previous generation is available."
    fi
fi
echo "The Centaur Host runtime is ready. Follow the Host guide to connect your provider."
