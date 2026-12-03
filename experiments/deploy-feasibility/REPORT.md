# Deploy & Apps · Phase A feasibility

**1 December 2026 · production baseline `96859e95ce7dfc84f896af40909d0c943eb8afa4`**

**Recommendation for Architecture.** Proceed with the Deploy UI on the basis of a private, signed application release and a separately provisioned GTK runtime for each architecture. This fits the existing `gtk4-v1` format because it contains Python, GTK markup and CSS. The same private release ran on both machines. Each machine used its own native interpreter and GTK libraries. Packaging an accepted revision required zero model calls.

## Standalone Inkpad

The ARM64 test Host made a disposable Git project from the accepted 600 × 842 Inkpad source, fingerprint `44ee77597c39eb26`. It froze release 1, changed only the default width, validated the new revision and froze release 2. Both offers identify the source commit and SHA-256. Each has its own artifact digest and detached Ed25519 signature. The application ID derives from the project UUID. A later display-name change can retain that identity. This pilot fixes the display name to Inkpad. The pilot uses the supplied original 1024-pixel Centaur icon. [Per-machine evidence and exact revisions](evidence.json)

| Native check | ARM64 NixOS | x86-64 NixOS |
|---|---|---|
| GNOME Shell lists Inkpad, resolves its icon and groups the Wayland window with its own desktop entry | Pass | Pass |
| Launch 600 × 842 release 1 and save a Markdown document using Inkpad’s native Save dialog | Pass | Pass |
| Refuse update and uninstall while Inkpad is open | Pass | Pass |
| Reject corrupt bytes, the wrong signature and an incompatible target | Pass | Pass |
| Cancel validation, recover from failed activation and reopen release 1 after the activation worker is killed | Pass | Pass |
| Launch 620 × 842 release 2, reopen the original document, edit and save it | Pass | Pass |
| Uninstall, observe the desktop launch fail, then reinstall and launch successfully with data intact | Pass | Pass |

The document checks used real keyboard input and GTK file dialogs. Preferences and runtime-state checks used seeded files in the application’s private home. The disposable source repository remained clean at the release 2 commit. One launcher defect surfaced during testing: GNOME initially grouped the window under Python. Setting the native program name to the stable application ID fixed grouping on both desktops. [Desktop lifecycle test](check.py) · [GNOME Shell assertion](gnome-check.js) · [Standalone window](window.py)

## Packaging, storage and recovery

Each private envelope was **710,553 bytes**, plus a 318-byte signature. The native runtime contains Python/PyGObject, GTK4, fonts and Bubblewrap. Its complete uncompressed Nix closure was about 945 MiB on ARM64 and 890 MiB on x86-64. Relative to the accepted Centaur closure, the additional Nix contents were **11.6 MiB and 11.2 MiB**, respectively. These are NAR sizes. Actual download and disk use depend on the receiving machine. The runtime closure excludes Centaur, OMP and the collaboration services. Only public runner inputs entered the Nix store. [Runtime recipe](runtime.nix) · [Closure measurements](evidence.json)

Under the user’s XDG data directory (`~/.local/share` by default), `centaur-apps/<id>/<digest>/` holds private releases, `applications/<id>.desktop` registers the stable launcher, and `centaur-app-data/<id>/` holds Documents, preferences and runtime data. Installed generations pin the native runtime against Nix garbage collection. The installer holds the per-app lock while validating a staged copy, then atomically switches generations. An activation journal identifies the last working generation until verification completes. A subsequent launch can use it before Centaur starts. A retry of the same signed release reuses its version. Uninstall removes the local entry, releases and runtime pins while preserving app data and the independent source repository. [Install and rollback operations](release.py) · [Standalone launcher](launch.py)

## Distribution and permissions

The ARM64 Host delivered the signed release through the **released Centaur Iroh helper** to the x86-64 recipient. The experiment used a pinned Iroh endpoint, mutual TLS with disposable identities, an independently supplied publisher key and expected offer digest, and a separate recipient install decision. Both VMs use the same NAT address. A private datagram link over SSH joined their networks for this test. Public Iroh relay discovery was disabled. The receiver verified the actual bytes and signature before installing. Native builds for each target remain necessary for apps that later acquire compiled dependencies. [Peer test](peer-check.py) · [Peer transfer receipt](evidence.json)

Keep three decisions separate in product integration. The originating participant can request deployment, the Host checks membership and release authority and records the immutable release, and each target approves and executes its own installation. The normal path needs no provider identity. An optional `@deploy` proposal should carry the author and intended operation, with provider credentials staying with their owner. Bind offers to the project, release digest and authorised recipient over the existing authenticated project session. Check access again when an offline recipient reconnects. Persist per-target outcomes so one failed installation can retry independently.

## Controlled execution and remaining limits

The pilot exposes fixed operations for packaging, signature verification, native validation, installation, recovery and uninstall. Model or project text never becomes a host command. Untrusted GTK construction runs in a separate PID, mount and network namespace on a private validation display. The worker receives read-only release input, a read-only Nix store, bounded temporary filesystems and a clean environment. A user-owned systemd scope caps it at 768 MiB, 96 tasks and one CPU’s quota, with a 25-second broker deadline and 30-second scope limit. Cancellation targets that job. Diagnostics distinguish syntax, GTK markup, stylesheet, bundle and window-construction errors without forwarding generated output. The launched desktop app has a private writable home and its display socket. GTK interaction on a shared X11 desktop is outside this design. [Broker](release.py) · [Filesystem and display boundary](launch.py)

Production review still covers power loss and disk exhaustion, publisher-key pinning and rotation with real memberships, offline offers, per-device consent UI and public provisioning of trusted native runtimes. General folder access needs a user-controlled file portal. The tested document lives in Inkpad’s private Documents directory. Both guests ran real NixOS binaries and GNOME Shell 51. ARM64 used hardware virtualisation and x86-64 used emulation. Physical Framework testing, physical LAN traversal, and owner hands-on acceptance belong to the later cross-device pass. No live LLM was needed or exercised.

The Phase A gate is Architecture’s decision on this packaging and execution design. The experiment is independent of the runtime/authentication pilot and the production update feeds.

### Repeating the engineering checks

Use a disposable NixOS user session on each architecture, the repository’s locked GTK nixpkgs revision, and a fresh owner-only work directory. Build [runtime.nix](runtime.nix) with that system’s `pkgs`, retaining the result as `WORK/runtime`. Provide the original icon at `WORK/assets/branding/Centaur_App_Icon.png`. The harness uses Python, Git, OpenSSH, a working user systemd manager, `xvfb-run`, `gtk4-launch`, `xdotool` and `xclip`.

Run [make-offers.py](make-offers.py) with the work directory and a private copy of the fingerprinted editor on the Host. Provide the recipient with the signed offers and its independently trusted `publisher` and `offers.json` records. Run [check.py](check.py) with the work directory in a fresh D-Bus session and private Xvfb display, setting `CENTAUR_PHASE_A_XVFB=1` only for that test. For the separate GNOME check, launch GNOME Shell 51 with its headless virtual monitor, software Mesa renderer and [automation script](gnome-check.js) against an installed release 2. The script takes `INKPAD_TEST_ID` and `INKPAD_TEST_RESULT`. [GNOME Shell test scripting](https://gitlab.gnome.org/GNOME/gnome-shell/-/blob/main/js/ui/scripting.js) · [Desktop Entry Specification](https://specifications.freedesktop.org/desktop-entry/latest/)
