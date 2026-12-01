# Deploy and Apps engineering acceptance

The [direct deployment review](direct-deployment.md) covers the owner's revised decision at `84f524c`. Either collaborator can deploy. The Host signs the release and each selected computer separately decides whether to install or update. Earlier reports below describe the approval step used by their respective candidates.

The [desktop review candidate](desktop-review/README.md) addresses the owner's follow-up on Host approval, Deploy and Apps visuals, native GNOME windows and Markdown handling.

The [Guest target selection correction](guest-targets.md) follows the owner's Step 2 report on `bd2bad6`. It includes the corrected candidate and the native Guest modal on both builds.

The product implementation at `6adaf31f27183552bb3f2e1f751da530e0f539e6` follows the accepted Phase A revision `f6b797c`. The owner candidate is `0.4.0-preview+bd2bad6`, source `bd2bad6a909d36a0a0643994d34b433ca89a929c`. The only intervening change lets a timed-out clipboard read retry within the integration test’s existing deadline. Owner acceptance covers the physical x86-64 Framework and the ARM64 NixOS VM on the Mac. A separate physical ARM64 NixOS computer is unavailable. Final release authority remains with Architecture.

## What the candidate does

The Host packages a saved GTK4 project checkpoint, signs the application source, icon, project identity, recipients and version together, and records the release and device receipts. A Guest can request a release. The Host approves the request and each recipient makes a separate installation decision. Ordinary deployments run without a model or provider account.

The release file stays with the project and travels over the existing authenticated peer connection. Source edits take effect in the installed app only after an explicit new release and local update. GNOME launches the installed app under its stable project-derived identity using the selected generation’s native runtime. Persistent documents and preferences have a separate directory.

## Engineering observations

| Check | Observed result |
|---|---|
| Inkpad baseline | The disposable source matched the owner-accepted 600 × 842 editor, SHA-256 `44ee77597c39eb2634478d7d5c4dddfc32fb76e91c562b097b2d74ec00e3f96d`. |
| Guest and Host deployment | Two disposable ARM64 instances used native Iroh. A Guest requested the first release. Host approval released it to the named recipient. Two Stop commands before approval produced one cancelled job and zero releases. |
| ARM64 Host to x86-64 Guest | Two separate NixOS guests exchanged a normal project invitation. The ARM64 Host sent the private release over Iroh. The x86-64 Guest verified the signed bundle, matched its source against the expected Inkpad bytes, installed it using its own native runtime, and sent an installed receipt back to the Host. The test used SSH only to start checks and supply the invitation. No SSH tunnel carried project or release traffic. |
| Recipient consent | Native GTK button clicks exercised both choices on a Guest. “Not now” left the application absent. “Yes, install” activated the second offered version and the Host received the installation receipt. |
| Editing and offline delivery | A deterministic Build response widened Inkpad by 20 pixels. Its installed source stayed byte-identical to release one. The Host deployed release two while the Guest was closed. Reopening delivered the offer to the existing member. Explicit installation, a repeated install, uninstall and reinstall preserved the saved Markdown document and a fixture preferences file. |
| Failed packaging | The Host tried to deploy an invalid saved Inkpad checkpoint in a disposable project. Native GTK validation rejected it. The first installed release kept its digest. Restoring the valid source allowed the subsequent normal Build edit and V2 deployment. |
| Publisher identity | Replacing the disposable Host certificate and key caused the original Guest to reject the connection. A new invitation established a new membership. The newly signed release could only replace an installed release from the old publisher after explicit uninstall and reinstall. Ending sharing revoked retrieval. An already installed app remained usable. |
| Standalone GNOME | On both architectures GNOME Shell located the desktop entry, launched Inkpad after both Centaur instances exited, and associated its native 620 × 842 Wayland window with the correct desktop ID. |
| Document access | The running standalone Inkpad opened an external Markdown document selected through its real desktop chooser. Separate chooser checks read matching PNG bytes and saved Markdown through the app-specific Documents portal grant. Open grants read access. Save As grants write access to the selected file. |
| Running app containment | The kernel reported a 768 MiB memory limit, 96 tasks, one CPU equivalent and a separate network namespace for the running window. The validator has an additional 30-second scope deadline. Persistent documents use the space available in the user’s filesystem. |
| Storage exhaustion and interruption | A 1 MiB disposable filesystem returned ENOSPC during staging. The old application remained available and a smaller retry succeeded. A separate ARM64 VM was force-powered off after the active generation switch, before completion was recorded. After reboot the installer recovered the previously saved document, version, desktop metadata and runtime, then activated the new release on retry. This disk test used two fixture runtime directories. |
| Native runtime rollback | Two distinct, validated ARM64 native packages from the same supported ABI were installed successively. Nix listed a per-app garbage-collection root for each. Journal recovery restored the earlier desktop entry, working release and exact earlier native runtime, which passed GTK validation again. |
| Clean runtime provisioning | A fresh guest on each architecture first tried an unavailable cache and left the runtime absent. Both then copied and verified the exact native package from a disposable signed binary cache. They registered a retention root. The cache contained the public runtime closure and used an independent test signing key. |
| Native runtime NAR hashes | ARM64 `sha256-4fviswn0AWkByFBAqxXIeWrjd+4PSVRuzMa57GHG+iU=`. x86-64 `sha256-xWIRwel/JYzSdP7qp8OOGIYEDUFpwz5S4eF4PEgOn6c=`. Each package manifest pins its architecture, ABI, path and NAR hash. |

The first power-cut run used a newly written test document that had not been flushed to disk. It demonstrated loss of those unsaved bytes. The repeat flushed the existing document before beginning the update. Application activation rollback cannot guarantee the contents of another process’s unflushed writes.

[ARM64 Deploy form](deploy-form.png) · [x86-64 Deploy form](deploy-form-x86.png) · [Recipient confirmation](install-consent.png) · [Available app](apps-available.png)

## Regression results

The packaged Python suite ran 114 tests on each architecture in disposable NixOS guests. ARM64 passed all 114. x86-64 passed 113 and skipped the existing ARM64-only packaged import containment check. Native service tests for core, network and Iroh passed on both. The x86-64 engineering guest ran under emulation on the Mac. Physical Framework interaction belongs to owner acceptance.

The first x86-64 screenshot check tried to capture a GTK frame before it had been painted. Waiting for the actual frame within the existing test deadline produced all three screenshots, including the confirmation and Apps tile, on both architectures.

On the implementation commit, the native ARM64 GitHub integration job passed. The x86-64 job reached the clipboard test and timed out reading the external Wayland selection. The review candidate retries that read, still requiring an exact byte match. Both native integration jobs passed on `bd2bad6`, and the branch workflow skipped update publication. [Implementation CI](https://github.com/mattatgit/Centaur/actions/runs/46559649562) · [Review candidate CI](https://github.com/mattatgit/Centaur/actions/runs/46561658164)

## Release boundary

The acceptance launcher provisions the candidate and separate public runtime, creates a private test workspace, and on the Host copies only the selected editor source under a fresh identity. Its deterministic Build fixture widens this test editor by 20 pixels. The native deployment steps use the product implementation. Installing the test app explicitly registers that app with the signed-in user's GNOME session.

The production release gate includes owner review of the complete Inkpad lifecycle on the Framework and VM, Architecture’s disposition of the physical ARM64 hardware requirement, and distribution and retention of both reviewed public runtime paths in the trusted production cache. The engineering cache tests used temporary credentials. Acceptance instructions belong in the Installer chat.
