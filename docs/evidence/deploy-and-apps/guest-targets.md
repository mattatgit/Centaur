# Guest deployment target selection

Owner acceptance on `0.4.0-preview+bd2bad6` reached the shared Inkpad editor on the ARM64 VM and the physical x86-64 Framework. Step 2 stopped when the Guest could select only its own computer. The owner had submitted no deployment.

## Cause and correction

The unmodified ARM64 Host sent `arm64-linux` in the authenticated project roster. The x86-64 Guest received that value, but the Deploy form recognised only `aarch64-linux` for ARM. It rendered “System unknown” and disabled the Host. The earlier cross-architecture transfer test passed target IDs directly to the coordinator and missed this interaction.

In candidate [`0.4.0-preview+fa2d7ce`](https://github.com/mattatgit/Centaur/commit/fa2d7ce92c7c69b9ab8f972302690c9cf3b0fdd1), both roles advertise the canonical Nix system and recognise the previous ARM spelling. Unknown systems remain ineligible. An authenticated reconnect updates the participant’s capability. The open form refreshes its target rows when the project roster changes. The Host rechecks membership and eligibility at submission, approval and release.

## Evidence

[Guest modal on the held candidate](guest-target-before.png) · [Both targets selected on the corrected candidate](guest-target-corrected.png)

The engineering machines used disposable NixOS profiles, an ARM64 VM and an emulated x86-64 VM. Both used the accepted 600 × 842 Inkpad source. Project traffic used the normal Iroh transport. The checks clicked the native Guest modal and inspected the resulting Host job and release.

| Check | Observed result |
|---|---|
| Held ARM64 Host and x86-64 Guest | Both rosters contained `arm64-linux` and `x86_64-linux`. The native Guest modal reproduced the owner's screenshot. |
| Corrected ARM64 Host and x86-64 Guest | The Guest selected the ARM64 Host while leaving its own x86-64 row checked. The Host received the Guest's request with both recipient IDs. Before approval, its release catalog was empty. After approval, V1 was available to both recipients and the Guest displayed its installation prompt. Neither recipient installed the app. |
| Compatibility and reversed roles | A corrected x86-64 Guest also selected the held ARM64 Host advertising `arm64-linux`. With the roles reversed, a corrected ARM64 Guest selected the x86-64 Host on both Host builds. All three requests required Host approval and reached the separate recipient prompt. |
| Open form when membership changes | On ARM64 the Host kept Deploy open through an actual join and leave. The new row appeared, could be selected, and disappeared when the participant left. Submission retained the edited release name and the remaining Host selection. |
| Reopening an existing acceptance workspace | The pinned launcher reopened the prior workspace on each architecture. On ARM64 the existing source path and Inkpad contents were identical after relaunch. The Host did not need the source path again. |

The candidate's Python suite passed all 115 tests on ARM64. On x86-64, 114 passed and the ARM64-only import isolation test was skipped. Native core, network and Iroh tests passed on both. The pinned GitHub workflow exercised native GTK embedding, signed transfer and two-profile integration on both architectures. [Candidate CI](https://github.com/mattatgit/Centaur/actions/runs/46567892875)

A supplementary native GTK regression also passed on both candidate packages. It exercises missing, legacy, canonical and unsupported Host systems and checks the precise two-target request sent from the form. [Form regression](../../../tests/test_gtk4_deployment.py)

Owner acceptance resumes at Guest target selection on the physical Framework and ARM64 VM. Subsequent deployment and installation steps remain open for owner verification. Production distribution remains gated by Architecture approval.
