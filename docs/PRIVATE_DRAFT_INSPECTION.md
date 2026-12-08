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

## Physical Framework design comparison

On 8 December 2026 the owner ran the two authorised requests on the physical x86-64 NixOS Framework at [candidate 1c75a33](https://github.com/mattatgit/Centaur/commit/1c75a33673fbcf643351f19e90fec5f5d7f0efaa). Both runs started with the same 520 × 460 notebook, used the same iterative edit contract and received the same brief about title hierarchy, alignment and spacing. Only the second could inspect a private draft. The starting bundle matches the candidate’s notebook fixture. [Original report](evidence/private-inspection/framework/report.json)

| Before | Without inspection | With inspection |
| --- | --- | --- |
| ![Original notebook with the blue title strip starting left of the editor](evidence/private-inspection/framework/before/initial.png) | ![Aligned title and editor with 28 px side margins](evidence/private-inspection/framework/without-inspection/initial.png) | ![Aligned title and editor with 24 px side margins and a quieter subtitle](evidence/private-inspection/framework/with-inspection/initial.png) |

**Design review.** Both results fulfilled the central brief. Each removed the blue strip, gave the title a bold weight and aligned it with the editor. Without inspection the title was 30 px with a 28 px inset. With inspection it was 32 px with a 24 px inset. The inspected version used a lighter subtitle and added 8 px above the editor text. In the images, the gap between the subtitle’s last line of ink and the first line of body text grew from 5 empty pixel rows in the original to 24 without inspection and 32 with inspection. The inspected layout gives those lines the clearest separation. The other result offers a higher-contrast subtitle and more vertical space for writing. Either is a defensible reading layout.

**Functional checks.** Both saved revision 2. A comparison of all three bundles confirms the same file set, Python implementation, labels, editor widget and app metadata. Only `app.ui` and `style.css` changed. The typing probe confirmed the exact appended text in the GTK text buffer. For each notebook the initial and typed images differed in exactly 701 pixels, all on the edited line. The archived 800 × 900 review frames contain the 520 × 460 app at the top left. [Original typed frame](evidence/private-inspection/framework/before/typed.png) · [Without inspection](evidence/private-inspection/framework/without-inspection/typed.png) · [With inspection](evidence/private-inspection/framework/with-inspection/typed.png)

| Measured on the Framework | Without inspection | With inspection |
| --- | ---: | ---: |
| Submission to saved result | 196.184 s | 195.375 s |
| First painted acknowledgement | 76 ms | 41 ms |
| First painted “Thinking…” | 165.546 s | 155.894 s |
| Draft edits / technical checks before submission | 1 / 1 | 2 / 2 |
| Private captures / total PNG bytes | 0 / 0 | 2 / 17,754 |
| Provider exchanges | 3 | 8 |
| Reported input / output tokens | 5,054 / 938 | 19,254 / 1,107 |
| Reported cache-read / cache-write tokens | 10,752 / 0 | 21,504 / 0 |

The GTK tile showed the waiting caption with elapsed time during both long initial waits. In the inspection run it visibly showed “Inspecting the private draft…” at 168.781 s and 183.677 s. The Host recorded a second edit and validation between captures, followed by final validation and saving. The ZIP retains the starting and submitted designs. It omits the live intermediate draft and the model’s observations, so attributing a particular spacing change to the first inspection would be speculative.

**Model and timing limits.** Both runs requested `openai-codex/gpt-6.2-sol`. The live report records `selectedModelObserved: false` for both. The observer requires every OMP invocation to report the selected model in an assistant message. Both arms contain an invocation with no reported token usage, and the archive omits the individual model observations. It cannot establish which invocation failed that check or independently confirm the baseline model. The Host separately verifies the active editor model before inspection and the provider/model of each successful image response. The timing difference was 0.809 s across a single pair in fixed order. It establishes neither a speed advantage nor a cost estimate. [Runtime observer](../scripts/controlled-tools/compare.py) · [Image response checks](../src/draftinspection.cpp)

**Recommendation for Architecture.** Retain request-scoped inspection as an option when another look can guide a specific design decision. The live pair demonstrates a completed inspect–refine–inspect sequence and the added exchange and token use. The first-pass layout also met the brief. Keep direct patches as the default for well-specified edits. For a future comparison, record model identity per invocation with assistant activity and classify any invocation without it separately. The original ZIP has SHA-256 `b136cb193c094b57167490099e12ccc789e4ad5a6b13310b1f3a4f59016b6c1a`. All ten archived files are byte-identical to the upload. [Review files](evidence/private-inspection/framework/)

## Initial wait in the Framework pair

Times below are milliseconds from the harness submitting the addressed message. The harness finished loading the notebook and opening the test interface before starting this clock. Each request involved text and a local bundle. The first private capture in the second arm began at 168.444 s, after the first edit and check.

| Retained observation | Without inspection | With inspection |
| --- | ---: | ---: |
| Host starting the request | 11 | 13 |
| Local process started, Host reporting waiting | 11 | 14 |
| First acknowledgement painted | 76 | 41 |
| First Host processing caption | 165,511 | 155,855 |
| First processing caption painted | 165,546 | 155,894 |
| First draft check began | 181,502 | 166,775 |

The long interval is between the local process starting and the first model-processing event that produced a Host caption. It accounts for 165.500 s (84.4% of the run) and 155.841 s (79.8%). The UI painted that caption 35 and 39 ms after the Host reported it. Centaur had already assembled the request before launching the process. Draft inspection and final validation began later, and painting the first processing caption took under 40 ms. The launch timestamp is for the local observer wrapping OMP. OMP still had to initialise, negotiate the tool protocol and submit its prompt. The first processing caption corresponds to a thinking stream event. It gives no timestamp for provider receipt or for any silent upstream work.

The original ZIP retains phase transitions and painted captions. It omits OMP’s readiness and prompt admission timestamps, the underlying observer’s process timings and the Host’s fine-grained spans. The shares of OMP initialisation, network transit and provider waiting in those two intervals are therefore unknown. The deterministic tests on the reviewed candidate measured 7 ms of context preparation on x86-64 and 3 ms on ARM64, on different machines with a scripted provider. Those independent controls measure different requests. The provider’s internal queue and inference timings remain unknown for the Framework pair. [Framework report](evidence/private-inspection/framework/report.json) · [Benchmark clock](../scripts/benchmark-agent-response.py) · [Host activity events](../src/agent.cpp)

## Benchmark identity correction

The observer classifies each invocation as `matched`, `mismatch`, `unconfirmed` or `no_assistant`. The aggregate excludes invocations with no assistant activity. An explicitly different returned model takes precedence. An incomplete stream or an assistant reply missing its identity leaves the result unconfirmed even if another reply matched. Zero assistant activity cannot verify a model. Token usage is independent of these checks. The original flags and usage records remain available exactly as recorded. They are insufficient to retrospectively certify every model in the original pair.

Future paired reports retain each invocation’s assistant turn count, identity result, exit status, elapsed time, first successful protocol and prompt acknowledgements, and first assistant activity when observed. They also retain the Host’s local timing spans. Payloads, text deltas and provider logs are excluded. Protocol acknowledgements describe local progress and cannot establish a remote service’s internal queue time. [Observer](../scripts/controlled-tools/compare.py) · [Identity regressions](../tests/test_benchmark_model_identity.py)

## Font fidelity and the design comparison

The special test interface imported Centaur’s GTK shell directly and inherited the Console’s font configuration. The packaged shell and normal preview set a Fontconfig configuration explicitly. The original notebook also specified Inter only for its editor, leaving both header labels to inherit the environment’s default. The two submitted designs explicitly specified Inter Tight for the title and Inter for the subtitle and editor.

The test interface, preview and private workers now share the packaged font configuration. Future notebook fixtures explicitly select Inter Tight for the title and Inter for the subtitle and body. The authored bundles from the Framework remain the historical inputs. The offline check reads the Pango fonts attached to GTK’s painted glyphs, the filename from each font’s Fontconfig pattern and the SHA-256 of its underlying font bytes. It separately types into and rerenders the original files without the font instrumentation. [Font witness](../scripts/controlled-tools/painted_fonts.py) · [Offline comparison](../scripts/controlled-tools/font_fidelity.py) · [Pango font serialization](https://docs.gtk.org/Pango/method.Font.serialize.html)

| Painted text | Resolved face | Backing file |
| --- | --- | --- |
| Title in both submitted designs | Inter Tight, 700 | `InterTight-Variable.ttf` |
| Title in the new starting fixture | Inter Tight, 400 | `InterTight-Variable.ttf` |
| Subtitle and editor in the new fixture and both submissions | Inter, 400 | `Inter-Regular.ttf` |
| Activity caption in the Console-launched test interface | Inter Tight, 400 | `InterTight-Variable.ttf` |
| Model badge in that same interface | Inter, 400 | `Inter-Regular.ttf` |

The embedded child connected over Centaur’s normal Casilda Wayland socket. The private inspection and benchmark workers ran on separate X11 displays. The test interface inherited a deliberately empty font configuration to verify that its launcher supplies Centaur’s own. Each face in the table matched the checked-in font file’s digest. The Framework ZIP contains app frames only, so the exact face used in the owner’s old test-interface window remains unknown.

**Effect on the original comparison.** On both architectures the original notebook’s unspecified header painted in DejaVu Sans Regular (`DejaVuSans.ttf`) in the embedded preview and Inter Regular in the private workers. Explicitly styling the starting fixture changed 626 pixels in the benchmark frame, all within the title’s ink bounds. Its subtitle and body already used Inter there. Both finished designs painted the same intended faces in all three renderers. All six PNGs rerendered from the three untouched bundles, including the typed frames, were byte-identical to the Framework ZIP on each architecture. The original final-to-final visual comparison therefore stands. The corrected starting fixture is a distinct input for future experiments. [Original starting frame](evidence/private-inspection/framework/before/initial.png) · [Starting frame with explicit fonts](evidence/private-inspection/font-fidelity/explicit-notebook.png)

The checks ran at experimental revision `6666a80c518ce4b9ee694636829f27d3a611427c`. Each result includes the filenames, weights, variable axes, face digests, display backend, changed pixel counts and source artifact digest. The retained Framework pair was the only live input to this reassessment. Architecture accepted that pair as evidence of a functioning visual feedback loop and expressed a modest preference for the inspected result. Direct patches remain the default and private inspection requires explicit request-scoped authority. [x86-64 NixOS evidence](evidence/private-inspection/font-fidelity/x86_64-linux.json) · [ARM64 Linux evidence](evidence/private-inspection/font-fidelity/aarch64-linux.json) · [Controlled tool checks](https://github.com/mattatgit/Centaur/actions/runs/47987960751) · [GTK4 integration](https://github.com/mattatgit/Centaur/actions/runs/47987960853)

## Architecture disposition

Architecture accepted the Phase 3A corrections at `6666a80c518ce4b9ee694636829f27d3a611427c` and the evidence at `9e1d83b69613d7bac357c2a93970acbf8b1f7515`. Phase 3A is complete. The paired live trial and offline font reassessment satisfy its acceptance requirements. Production remains V0.4.2. The Host live draft canvas continues on a separate experimental branch from the evidence checkpoint.
