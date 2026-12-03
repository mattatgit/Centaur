# Agent setup and Settings updater review

The candidate branches from Deploy & Apps at `4be8413499438898bb8a2ba9c2b545e244f38245`. The Install action is enabled only in the controlled pilot tests. The candidate reuses compatible existing runtimes on normal installations. [Integration base](https://github.com/mattatgit/Centaur/commit/4be8413499438898bb8a2ba9c2b545e244f38245)

## Native GTK captures

The full-window images show Centaur’s real GTK controls on disposable NixOS ARM64 and x86-64 guests. A test installer supplies repeatable progress and failure conditions. A disposable OMP protocol fixture handles the provider challenge and model choice. The updater images come from its native interaction fixture. Build labels and transfer counts in these images are fixture data. [December 2 design board](https://www.figma.com/design/9RnuP79pD007wjhTdXZ5WW/Centaur?node-id=246-2438)

| Screen | Figma frame | ARM64 | x86-64 |
|---|---|---|---|
| Projects before setup | 246:4699 | [Projects](aarch64/projects-246-4699.png) | [Projects](x86_64/projects-246-4699.png) |
| Setup modal | 246:3511 | [Initial](aarch64/initial-246-3511.png) | [Initial](x86_64/initial-246-3511.png) |
| Transfer in progress | 246:3547 | [Progress](aarch64/progress-246-3547.png) | [Progress](x86_64/progress-246-3547.png) |
| Agent installed | 246:3595 | [Installed](aarch64/installed-246-3595.png) | [Installed](x86_64/installed-246-3595.png) |
| Agent-required prompt | 246:3272 | [Prompt](aarch64/agent-required-246-3272.png) | [Prompt](x86_64/agent-required-246-3272.png) |
| Settings before installation | 246:3154 | [Settings](aarch64/settings-initial-246-3154.png) | [Settings](x86_64/settings-initial-246-3154.png) |
| Settings transfer | 246:3035 | [Transfer](aarch64/settings-progress-246-3035.png) | [Transfer](x86_64/settings-progress-246-3035.png) |
| Settings after model choice | 246:2580 | [Configured](aarch64/settings-installed-246-2580.png) | [Configured](x86_64/settings-installed-246-2580.png) |
| Settings updater | 246:2891 | [Available](aarch64/updater-available.png), [progress](aarch64/updater-progress-2.png), [complete](aarch64/updater-complete.png), [up to date](aarch64/updater-up-to-date.png) | [Available](x86_64/updater-available.png), [progress](x86_64/updater-progress-2.png), [complete](x86_64/updater-complete.png), [up to date](x86_64/updater-up-to-date.png) |

## Signed runtime and availability

Upstream OMP 19.3.0 is pinned by its exact store root and the SHA-256 of its canonical 49-path closure inventory. The inventory commits to the NAR hash, byte size and immediate references of every path. The installer requires the expected cache signer, verifies signatures and contents, checks the executable version and activates only the dedicated runtime profile. It disables local and remote builds. [Accepted pilot manifests, provenance and licences](https://github.com/mattatgit/Centaur/tree/e1e28d1103d3f9a7df3f7893a132ff97c247d8c3/experiments/host-runtime-pilot)

| Architecture | Store name under /nix/store | Inventory SHA-256 |
|---|---|---|
| ARM64 | n6fh4fz76ifn9q421n893m075dmxhd4m-omp-19.3.0 | `08d0cc5b029d5db28a0f798b17a64a4cebacc7bd02583fe84ffbe3d44147614f` |
| x86-64 | r42rqmkv0a5fkrpsb9wgj9wjdxv1hq04-omp-19.3.0 | `b63e78ab8268158993aafce7e5e6a70c2b1effe4cdb4d33e2f696cb456ee9b80` |

On 2 December 2026 the anonymous public Cachix lookup returned HTTP 404 for each exact root. The proposed GitHub release tag `omp-19.3.0-r1` also returned 404. Production distribution is disabled in code. Approval, durable public availability, matching inventories and successful cold installation on both platforms are still needed. [Distribution proposal](https://github.com/mattatgit/Centaur/blob/e1e28d1103d3f9a7df3f7893a132ff97c247d8c3/experiments/host-runtime-pilot/final-acceptance/DISTRIBUTION.md)

## Engineering verification

- On both architectures a real transfer from the pilot-signed cache was cancelled. Retry copied the missing paths into a disposable store. The final retries transferred 204,506,877 compressed bytes on ARM64 and 227,458,337 on x86-64. These are observed retry counts and depend on what Nix already has locally.
- Each copied closure passed content verification. In a fresh profile on each native system, setup activated OMP 19.3.0 and repeat installation reused the same generation. A corrupted signature and a missing cache both preserved that generation. The installer tests also cover disk exhaustion, trust prerequisites, uncertain progress totals and duplicate starts.
- A blank profile with the exact signed OMP exposed 101 provider entries and zero usable models in an isolated network namespace. A synthetic Anthropic credential exposed 21 model entries and allowed selection through OMP’s Settings protocol. The complete GTK interaction exercised Connect, an OMP-owned challenge, model selection and the transition back to Create. There was no live provider authentication or inference in these checks.
- GTK tests exercised Join without a local runtime, preserved an interrupted Create form and a chat draft with an attachment, and dispatched a Guest agent request through the Host path. The updater tests exercised shared status, a real cross-process installation lock, restart confirmation, explicit runtime overrides and running-version verification.
- Physical Framework and owner UTM sessions are reserved for hands-on acceptance.

## Installation documentation after approval

Keep the existing supported guides until the public runtime and its trust configuration are verified. Once approved, direct a first-time Host to **Projects → Set up agent → Install**, then **Go to Settings → Connect → choose a model**. Let the Host return to Projects to create their app. Existing compatible OMP installations go straight to provider setup. Tell Guests to use **Projects → Join project**. In the updater instructions, direct both roles to **Settings → App** and explain the restart confirmation before updating.

## Settings acceptance follow-up

Use disposable profiles on the ARM64 VM and Framework. Keep the VM as Host and the Framework as Guest. The following checks use an existing compatible OMP on the Host. A Guest can complete them without local OMP. The private cache is needed only for a separate managed-runtime installation test.

Review the [ARM64 screenshots](followup/aarch64) and [x86-64 screenshots](followup/x86_64). The ARM64 Wayland captures also show the [empty project](followup/aarch64/empty-project-wayland.png) and [first completed app](followup/aarch64/first-app-wayland.png).

1. With an unconfigured local profile, open Projects. Click the plain **Set up agent** button and dismiss it. Use **Join** from the empty state. On the Host, confirm that configuring a usable model restores the **Create** dropdown.
2. In Settings, move the pointer from the action text to the other end of the same row and then outside the row. The rounded action background should follow row hover. Check **Open folder**, and check a disabled **Install** action if shown.
3. Using an authorised disposable provider session, complete browser sign-in while the manual code dialog is open. It should close automatically. Verify the connected provider and selected model, then leave and reopen Settings. External provider changes should appear on reopening. A failed read should offer **Retry**. Record the OMP version and visible model IDs if the expected models are missing.
4. Create a project with no prompt. Check the empty conversation, centred illustration and both lines of copy on Host and Guest. Reopen the project, then ask `@centaur` to make a small app. Expect one answer, one app and the same preview on both machines. Check mention completion and the absence of the custom agent-name field in Settings.
5. Check the updater in Settings and in the editor footer. Both version chips should be 24px high and use the standard pointer over the arrow. Check the footer caption against the arrow. A live update and restart can be checked when a suitable signed update is available.
6. Generate a fresh invitation and open Join on the Guest. Check the primary button's right inset and complete the join once. Restart the Host and check reconnection, then send an ordinary message and an agent request. Each should appear once. If a fresh code is rejected, record the time, candidate version, whether Join was cancelled or retried, and the displayed error. Keep the invitation itself private.
7. On a local project without a configured agent, prepare a draft with an image and an agent mention. Try Send and dismiss the setup prompt. Check that the draft and attachment remain editable.

A two-device check used native Iroh between an ARM64 Host and x86-64 Guest with no local runtime. The Guest requested the first build in an empty project. A deterministic Host-side provider ran once and both devices saved identical source. Restarting the Host reconnected the Guest automatically. [Recorded outcomes](followup/first-build-and-reconnect.json)

The Host records invitation consumption with the admitted membership. The specific “already used” result requires a match in the Host's consumed-invitation records. An expired invitation and an unknown code have distinct results. A reconnect with the saved membership bypasses invitation redemption. The original rejected attempt did not provide enough evidence to identify who redeemed the code or when.

The signed OMP 19.3.0 packages for both architectures returned 11 OpenAI Codex models in the offline catalogue with a synthetic credential, including GPT-6.2 Sol and GPT-6.2 Astra. Centaur presents the models OMP returns for that provider. OMP can narrow the list through live discovery and enabled-model settings. The exact catalogue and entitlement of the owner's live session were unavailable to this check.
