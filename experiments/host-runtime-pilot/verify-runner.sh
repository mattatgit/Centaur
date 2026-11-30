#!/usr/bin/env bash
# Called on a fresh GitHub runner with only read access to the build artifacts.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
system=$(nix eval --impure --raw --expr 'builtins.currentSystem')
export CENTAUR_PILOT_EXPORT="$RUNNER_TEMP/pilot"
export CENTAUR_PILOT_RESULT="$RUNNER_TEMP/verified.json"
export CENTAUR_RECEIPT_HASH
CENTAUR_RECEIPT_HASH=$(jq -er --arg s "$system" '.[$s].receiptSHA256' "$here/pins.json")
echo "$CENTAUR_RECEIPT_HASH  $CENTAUR_PILOT_EXPORT/receipt.json" | sha256sum -c -
export CENTAUR_PILOT_SCRIPTS="$RUNNER_TEMP/checks"
mkdir -p "$CENTAUR_PILOT_SCRIPTS/experiments/"{host-runtime-pilot,lightweight-agent-runtime}
cp "$here/"{runtime,exercise,protocol,peers}.py "$CENTAUR_PILOT_SCRIPTS/experiments/host-runtime-pilot/"
cp "$here/../lightweight-agent-runtime/"{probe,recovery}.py "$CENTAUR_PILOT_SCRIPTS/experiments/lightweight-agent-runtime/"
export CENTAUR_ACCEPTED CENTAUR_PREVIOUS
if [ "$system" = aarch64-linux ]; then
  CENTAUR_ACCEPTED=/nix/store/jayg30lchvkh2zr9rbjivq3i8rjli94c-centaur-gtk4-preview-0.4.0-preview
  CENTAUR_PREVIOUS=/nix/store/0ph1vqa13m8kha6r6dim3mzmivxfhqd5-omp-19.2.1
else
  test "$system" = x86_64-linux
  CENTAUR_ACCEPTED=/nix/store/rfr91nq5p8353hp3p6wx8sm9pc6k4rjw-centaur-gtk4-preview-0.4.0-preview
  CENTAUR_PREVIOUS=/nix/store/d51wyh44si1ym6f1qz6n3gzcqrpnk9ga-omp-19.2.1
fi
nix copy --from https://mattatgit-centaur.cachix.org "$CENTAUR_ACCEPTED"
nix copy --from https://cache.nixos.org "$CENTAUR_PREVIOUS"
if [ -e /dev/kvm ]; then sudo setfacl -m "u:$(id -un):rw" /dev/kvm; fi
driver=$(nix build --impure --no-link --print-out-paths --expr '
  let pkgs=(builtins.getFlake "github:NixOS/nixpkgs/b0cafddb6da84ccdbe4debc8f2779c287bcff9a8").legacyPackages.${builtins.currentSystem};
      exportDir=builtins.getEnv "CENTAUR_PILOT_EXPORT";
  in (import ./experiments/host-runtime-pilot/guest.nix {
      inherit pkgs exportDir;
      receipt=builtins.fromJSON (builtins.readFile (exportDir+"/receipt.json"));
      receiptHash=builtins.getEnv "CENTAUR_RECEIPT_HASH";
      centaur=builtins.storePath (builtins.getEnv "CENTAUR_ACCEPTED");
      previous=builtins.storePath (builtins.getEnv "CENTAUR_PREVIOUS");
      scripts=builtins.path { name="centaur-pilot-tests"; path=builtins.toPath (builtins.getEnv "CENTAUR_PILOT_SCRIPTS"); };
  }).driver')
cd "$RUNNER_TEMP"
"$driver/bin/nixos-test-driver"
