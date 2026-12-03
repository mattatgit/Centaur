# Direct deployment and local installation consent

Review candidate **`0.4.0-preview+6db20ed`** follows the owner's acceptance of the visual corrections on the ARM64 NixOS VM and physical Framework. [Pinned source](https://github.com/mattatgit/Centaur/commit/6db20edab511a38ea2917867d5c36000da68cb00) · [Two-architecture integration](https://github.com/mattatgit/Centaur/actions/runs/46772456179)

Either participant can select one or both computers and click **Deploy now**. The authenticated request goes to the Host, which checks membership, eligible targets and the saved revision, then prepares and signs the release. The conversation card shows preparation and availability, with a separate installation outcome for each target. The viewer's computer appears first in the form. Each selected device still has its own **Yes, install** and **Not now** choices for every new release.

## Focused checks

The native GTK test used separate Host and Guest project profiles, application registries and installation decisions. It passed with two ARM64 instances and again with an ARM64 NixOS Host and an emulated x86-64 NixOS Guest. Both windows shared a disposable copy of the accepted 600 × 842 Inkpad source over Iroh. The three deployments used the same saved source. [Host target order](direct-host.png) · [Guest target order](direct-guest.png)

| Initiator and selection | Observed result |
|---|---|
| Guest, both computers | The Guest appeared first. Both devices received a V1 installation offer directly. The Guest chose **Not now** and stayed uninstalled when the Host installed. The Guest later installed through Apps. |
| Host, both computers | The Host appeared first. The Host deferred V2 while the Guest accepted it. The Host still had V1 installed after receiving the Guest's V2 installation receipt. |
| Guest, Host only | The Host received a V3 offer and deferred it. The Guest received no local offer and kept its installed V2. |

The packaged coordinator regression also exercised repeated cancellation while preparing a release, followed by a successful new deployment. Existing signing, transfer, deferral and update checks continue to run with the new flow.

The ARM64 package passed all 117 Python regressions. The x86-64 package passed 116 and skipped the ARM64-only import containment check. Both packages passed their core, network and Iroh service tests. GitHub's native ARM64 and x86-64 integration jobs also passed on the exact candidate, including embedding, signed transfer and two-profile collaboration checks. [GitHub results](https://github.com/mattatgit/Centaur/actions/runs/46772456179)

In a separate disposable project, a Guest on `84f524c` left an actual request pending Host approval. After both profiles reopened on `6db20ed`, the project reconnected over Iroh. The old request was interrupted and the release catalog remained empty. A fresh Guest request succeeded. A stale revision and an ineligible target were rejected. Replaying a completed request did not create another version.

## Owner acceptance

On the physical Framework, check **Ctrl+O** and the GNOME launcher's **Open document…** action while standalone Inkpad V3 is still installed. Then verify the two initiators, target order and recipient consent in the existing disposable shared project. The VM launcher action and GNOME Files' **Open With** already passed. The Mac chooser seen during the VM keyboard check has no established cause.

On each architecture, the standalone runtime resolved to the same immutable Nix store path as in the accepted `84f524c` candidate.

Production publication and runtime cache approval remain with Architecture. Separate physical ARM64 hardware is unavailable.
