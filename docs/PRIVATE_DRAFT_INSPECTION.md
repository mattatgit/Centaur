# Phase 3A private rendered-app inspection

This experiment starts at the accepted [Phase 2 checkpoint](AGENT_TOOL_REFINEMENT.md). V0.4.2 remains the production release. Direct patches remain the default for well-specified edits, including large apps. A private iteration can use a visual check when the result can inform the next design decision.

## What the Host authorises

The local Host client can attach an explicit `inspectionModel` to an addressed message for the open project during an experimental iterative or hybrid request. The value must match the active provider/model. The ordinary composer sends no grant. The Host binds permission to the local socket, project, message, request, run, accepted revision and checked draft. OMP must confirm image input support. Disconnecting the granting client ends an in-flight request. Persistent records cannot restore permission. The existing final Host check and conflict policy still govern submission.

The only additional model tool is `see_app({draft})`. It accepts no coordinates, display names, file names or commands. A capture needs a successful GTK check for the exact draft. The Host allows two attempts per request and one successful frame per draft. An edit invalidates its check. Draft zero can be explicitly validated and inspected. Inspection, validation and submission are separate operations.

## Where the pixels go

Each capture constructs the immutable bundle in the restricted GTK worker. A separate trusted observer starts an authenticated Xvfb instance and reads only a single, mapped app window on it. The private screen is 1280 × 1024, with X11, GTK4, Cairo, scale 1 and disabled toolkit animations. The observer requires a stable frame and rejects ambiguous windows, unsupported dimensions or frames over 192 KiB. It emits PNG bytes through a pipe. The Host verifies the decoded dimensions and attaches the project, request, run, revision, draft and SHA-256 of the checked source.

The worker has a read-only app bundle and reviewed runtime closure, fresh temporary home, private process, mount, user, network and IPC namespaces, and no desktop session or credential environment. The whole capture runs in a user scope limited to 768 MiB, 96 tasks and one CPU. Before launching the app, the trusted runtime reads the kernel’s limits for that exact scope. A system without the necessary controllers cannot launch a private draft. The paired test checks this before using the provider. The Host allows ten seconds for capture and sixty seconds for its single visual model exchange. Input EOF cancels the capture worker.

Each capture goes to a fresh, single-turn instance of the exact configured vision model. The Host verifies the model and image capability before delivering the frame, attaches the brief and receipt, and returns up to 2,000 characters of visual observations to the editing agent. The editing conversation receives only the receipt and those observations. This costs one extra model exchange per inspection. Both invocations keep OMP’s native tools and extensions disabled. Per-request settings disable image URL publication, model fallback, secondary vision descriptions, context promotion and automatic compaction. Previously delivered bytes are subject to the provider’s retention policy. The tool stores no images in the project, chat or deployment records. Only the evaluation harness retains disposable review frames.

## Evaluation

The offline gate uses the packaged OMP and Host. Its provider reads the actual first frame, measures the header background’s left edge and requests the alignment correction. A second frame, source comparison, revision check and independent Host validation verify submission. Additional checks cover the provider image roster on later exchanges, Stop, client disconnection, restart, bounds and isolated capture teardown. The GTK observer records captions after the actual tile paints within the chat viewport. It leaves app execution to the private renderer.

The paired Framework harness gives the same notebook, brief, model and iterative editing contract to both arms. Only the second arm grants inspection. After explicit owner authorisation, the flake command `private-inspection-pair -- --authorise-pair` runs one request per arm. Each submission is reserved before it starts. A restart can run only an unattempted arm. The saved report includes revision, source scope, preserved metadata, a real typing check, measured Host phases, painted captions, tool counts, provider exchanges, usage and elapsed time. The tested renderer retains the original and both accepted notebooks in initial and typed states.

Architecture can compare the three renderings for title hierarchy, shared left alignment, spacing below the subtitle, legibility and unwanted changes. These design judgements are separate from source, geometry, typing and revision checks. One pair can show whether inspection informed this edit. It cannot establish a general advantage in design quality, speed or cost.

## Deterministic design evidence

Candidate `1c75a33673fbcf643351f19e90fec5f5d7f0efaa` produced byte-identical PNGs on x86-64 NixOS under KVM and on native ARM64 Linux using the Nix packages. The scripted vision provider received two 520 × 460 GTK frames. It measured the pale blue title background beginning at x = 4 in the first draft. The editing session received that observation and requested a 24 px inset. The second frame placed the title at x = 24, aligned with the subtitle and editor. The two PNGs totalled 15,361 bytes. These are intermediate and refined drafts of the disposable notebook. [x86-64 NixOS run](https://github.com/mattatgit/Centaur/actions/runs/47981749881/job/147192456875) · [ARM64 Linux run](https://github.com/mattatgit/Centaur/actions/runs/47981749881/job/147192457300)

| First checked draft | Refined and submitted draft |
| --- | --- |
| ![Title begins 4 pixels from the left edge](evidence/private-inspection/first-draft.png) | ![Title aligns with the editor at 24 pixels](evidence/private-inspection/refined-draft.png) |

The Host independently checked and saved revision 2. Stop and loss of the granting connection each kept revision 1 and delivered no further frame. The GTK tile visibly painted “Inspecting the private draft…” for both inspections. The capture cancellation test observed five members of the worker scope and verified that the scope disappeared. The scripted provider exercised the mechanism. The paired Framework test is the design-quality evaluation.

| Deterministic measurement | x86-64 NixOS | ARM64 Linux |
| --- | ---: | ---: |
| Time from submission to saved change | 8.787 s | 4.009 s |
| Capture start through cancellation and cleanup | 451 ms | 222 ms |
| Consecutive isolated technical checks | 32 | 32 |
| Checked drafts, captures, final saved revisions | 2, 2, 1 | 2, 2, 1 |

These times include the local scripted provider. They do not measure a hosted model’s speed, usage or design judgement. After the authorised physical Framework pair, the harness writes the initial and final source bundles and images to `phase3a-design-review.zip` for review. [Candidate GTK4 integration](https://github.com/mattatgit/Centaur/actions/runs/47981749914)
