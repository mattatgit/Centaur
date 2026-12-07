# Phase 2 refinement review

The production reference is signed V0.4.2 at `09b62fbe1a6d4e7543d7fa10265efcc8c75bc3ba`. The previous experiment and its original measurements are preserved at [d061815](https://github.com/mattatgit/Centaur/blob/d061815990769488e2e76ca66f4413bf63ad7ff2/docs/CONTROLLED_AGENT_TOOLS.md).

## Request paths

The experimental Host can enable `CENTAUR_AGENT_TOOLS=hybrid` with the packaged private checker. It decides what context to send before dispatch, using the authoritative bundle's UTF-8 byte length. An eligible bundle of up to 8 KiB fits in the initial briefing. The model can answer, return one focused patch against the supplied digest, or begin private editing. Once private editing starts, a terminal direct patch is rejected. Above that size the model reads needed file ranges and uses the private edit path. The 8 KiB cutoff is an experimental budget. A larger application can still receive a direct patch through the existing V0.4.2 path.

On the iterative path, `edit_app` returns the native validation result for that draft in its tool reply. A failed check reports its fixed category and draft number. `check_app` can recheck that exact draft after a rejection. A repeat check of an already verified draft reuses the result. A new edit invalidates it. `submit_change` still freezes the exact draft with its message and conflict classification. A direct patch still carries an explicit conflict decision. Both paths require a complete terminal response, an unchanged request base and an independent Host check before saving. When a vote is required the Host collects it before activation. Stop, request identity and replay rules carry forward from Phase 2.

The ordinary Settings UI exposes no path choice. Existing creation, import and approved-resolution flows retain their Phase 1 contracts. The harness can force an iterative comparison for a compact app so that both implementations actually experience a validation rejection. This is a test configuration.

## Shared prompts and context

The direct, read-only and iterative paths load the same collaboration rules, visual-reference handling, GTK4 runtime contract and design guidance. Resource selection finishes before app source or conversation is appended. The direct edit, private editing and read-only response contracts remain separate. The common design-guidance resource is the integration point for future Design Foundations. Tests require the shared sections to occur exactly once and check whether source and the direct digest are present at the intended size boundary.

OMP 19.3.0 registers the Host tools once per RPC session. Its provider adapter can include the definitions again on later model exchanges. The benchmark records compact schema bytes separately from all HTTP request bodies. The pinned RPC supports discoverable tools and explicit context compaction. Either change would need its own evidence that the model can still find required capabilities and retain all active directions. This experiment reduces exchanges and leaves OMP's provider context management intact. [Pinned upstream RPC protocol](https://github.com/can1357/oh-my-pi/blob/828ffec8b1250c7da95df78d6ce27857ae9a8df7/docs/rpc.md#L814-L861)

## Private display and inspection

The checker creates a fresh MIT-MAGIC-COOKIE for each Xvfb instance and waits for the server's display-number file descriptor. The server assigns the number once it can accept connections. A startup failure fails the check. Draft checks retain the ten-second Host deadline, private process and display, cgroup limits, cancellation and independent final validation. The paired timing experiment runs the same bundle, GTK worker, read-only runtime closure and resource policy with either the previous fixed-delay Xvfb wrapper or readiness notification. It makes no model calls.

Initial repeated trials exposed a readiness race. Xorg 21.1.24 writes the numeric display identifier and its newline in two separate writes in `NotifyParentProcess`. A single read occasionally returned just the digits, which the first experiment misclassified as a failed startup. The corrected reader accepts a bounded, newline-terminated record under one monotonic deadline. Tests force split reads, a partial EOF, an invalid or oversized identifier and a stalled partial message. No app code runs before the record is complete. [Native failure trace](https://github.com/mattatgit/Centaur/actions/runs/47767374607/job/146455568966) · [Regression tests](../tests/test_gtk4_private_display.py)

The x86-64 trace also verified the Host's response to this failure. The edit received `checker_unavailable`, submission returned `checked_draft_required`, and the final record showed revision 1 with no pending proposal. [NixOS failure trace](https://github.com/mattatgit/Centaur/actions/runs/47767374607/job/146455568560)

Technical validation constructs the GTK window, then destroys it. It answers whether Centaur can load the draft. The fixture-only inspection worker presents a window on a second, disposable display. A trusted observer outside the generated process captures pixels from that display before and after real keyboard input. It compares those frames against the original and the intended result under the same rendering conditions. Rendering time is excluded from reported model completion time.

The worker receives a read-only bundle, read-only bind mounts for its packaged runtime closure, a disposable home and temporary directory, its private display socket and authority file. The launch requests separate PID, user, network, mount and IPC namespaces, drops capabilities, clears inherited environment, and provides no Host session bus or document portal. The controller alone talks to the systemd user manager. The new worker limits store visibility to the reviewed closure. The ordinary embedded application preview retains its existing execution model.

For Phase 3, keep capture a Host-owned operation addressed by request, draft number and source digest. Execute the immutable snapshot inside the private worker. Have a separate trusted process read a bounded frame from the private display and return the frame tagged with that identity. Apply bounds to capture count, pixel dimensions, encoded bytes, wall time and retained storage. Discard late frames after an edit, cancellation, stale revision or Host restart. Restrict retention to the request and obtain explicit authority before sending screenshots to a provider. A successful native check, matching capture, participant approval and accepted revision are four distinct outcomes. The experiment supplies no screenshot tool to the model, shared draft, deployment record or conversation entry.

Before exposing rendered draft inspection, require platform coverage for teardown and scope membership, read-only source and dependency mounts, synthetic credential and bus exclusion, and isolation from host network and unrelated processes. Document permitted resources, including the private display cookie and readable runtime dependencies. Canary checks establish the tested properties for the specified builds. They cannot certify the underlying kernel, GTK or X server against every possible behaviour of generated code.

## Precision and real-model method

The earlier Framework test retained only aggregate fields. Its temporary project and exact accepted source were discarded. Its observed mismatch can no longer be classified retrospectively from that report. A new paired result establishes what happens on the new candidate.

The new launcher reserves at most four submissions, two per editor. It compares the signed direct path and the forced iterative path with the configured Framework model and the same contained checker. A local-provider preflight must first demonstrate a rejected check on each path. The comparison includes the original 600 × 842 editor and a larger Markdown notebook with twelve formatting actions, live word and line counts, search, and a real multiline editor. Both receive the same font-size-only correction request. A separate receipt directory permits resuming unattempted slots.

For each accepted change, the test records the revision, filenames, top-level metadata differences, CSS selector and declaration differences, actual validation rejection, process count, OMP usage and timing. It compares initial and typed frames with the expected application. The original-to-expected frames serve as a positive control that the requested change is visible. Source equality remains an independent score. Ordered CSS declarations can match despite formatting differences. Matching these two rendered states does not cover every interaction or every GTK state. The disposable source snapshots and frames stay alongside the local report for follow-up.

## Provider round trips

The signed direct path and the experimental Host both sent one provider request for a small edit when the 594-byte bundle was supplied upfront. On the 9,201-byte notebook the direct path still needed one exchange. Reading the stylesheet, editing and validating the private draft, explicitly submitting it, and receiving a terminal acknowledgement required four exchanges in total. In the larger informational case, placing two bounded reads in one model turn reduced the iterative path from three exchanges to two. The Host enforced each read's individual size and scope limits. These results were observed with a deterministic provider and the actual OMP runtime. [ARM64 experiment](https://github.com/mattatgit/Centaur/actions/runs/47766468855/artifacts/16036014131)

For that notebook edit the ARM64 loopback provider received 30,053 bytes on the direct path and 84,620 bytes across four iterative requests. Batch reading reduced the notebook question from 62,454 to 41,807 transmitted bytes. The direct question used 29,442 bytes. These are HTTP request body measurements, including tool definitions and accumulated context. OMP's token accounting on the physical Framework is needed to compare billed or cached tokens.

Prefer the existing direct path for an edit the model can specify from the supplied source. The larger example shows that crossing an arbitrary bundle-size threshold does not by itself justify an iterative path. The useful case for private tools is a request that needs targeted evidence or feedback from a failed check before the model can formulate a reliable change. Keep automatic validation with each private edit and batch independent reads where possible. Reassess thresholds and provider costs after the paired Framework trial.

## Verified engineering candidate

The experimental product revision is `1a115e2719aee6593e2f2eb4d4be64d04f42bf64`. Each architecture passed 36 refinement trials and the 36 original comparative regression trials. Each also passed the separate read-only, Stop and native edit gates. The ARM64 environment ran the Nix packages on a native Ubuntu runner. The x86-64 environment ran hardware-accelerated NixOS. The tests used signed OMP 19.3.0 and a deterministic loopback provider. [ARM64 run](https://github.com/mattatgit/Centaur/actions/runs/47768438143/job/146458894268) · [x86-64 NixOS run](https://github.com/mattatgit/Centaur/actions/runs/47768438143/job/146458894734)

Both full GTK4 integration jobs passed at that revision. Each ran 140 Python tests, all five service test targets and the native desktop and two-profile integration checks, including invalid-source preservation, conflict voting and Stop followed by a new request. The production advertisement job was skipped on this experimental branch. [ARM64 GTK4 regressions](https://github.com/mattatgit/Centaur/actions/runs/47768438065/job/146459037167) · [x86-64 GTK4 regressions](https://github.com/mattatgit/Centaur/actions/runs/47768438065/job/146459036799)

| Provider-free native check | ARM64 | x86-64 NixOS |
| --- | ---: | ---: |
| Fixed startup, median of three | 3,171 ms | 3,521 ms |
| Readiness startup, median of three | 251 ms | 654 ms |
| Median time saved per check | 2,920 ms | 2,867 ms |
| Additional consecutive isolated checks passed | 32 of 32 | 32 of 32 |
| Launch to verified removal of the cancelled worker scope | 109 ms | 288 ms |

Both architectures rejected a mismatched display cookie, admitted the correct one, and removed a scope containing five observed processes on cancellation. For both editors the intended 16px font changed 3,714 pixels in the initial reference frame and 5,029 after typing. The accepted deterministic result differed from the expected reference by zero pixels in both states. The editor also acknowledged the exact inserted text. These controls verify that the live comparison can detect a real difference. [ARM64 validation evidence](evidence/agent-tools-refinement/aarch64-validation.json) · [x86-64 validation evidence](evidence/agent-tools-refinement/x86_64-validation.json)

| Edit or question | Provider exchanges, direct / experimental | ARM64 median completion, direct / experimental | x86-64 median completion, direct / experimental |
| --- | ---: | ---: | ---: |
| Small question | 1 / 1 | 314 / 362 ms | 710 / 748 ms |
| Small visual edit | 1 / 1 | 675 / 752 ms | 1,771 / 1,817 ms |
| Small injected correction | 2 / 4 | 1,037 / 1,061 ms | 2,666 / 3,127 ms |
| Notebook question | 1 / 2 batched, 3 sequential | 315 / 391 ms | 706 / 820 ms |
| Notebook visual edit | 1 / 4 | 697 / 1,084 ms | 1,716 / 2,839 ms |
| Notebook injected correction | 2 / 5 | 1,017 / 1,120 ms | 2,621 / 3,123 ms |

Each timing cell is the median of three complete disposable requests. The notebook question used sequential reads on the first iteration and batched reads on the other two. On the notebook visual edit, median peak OMP resident memory was 262 / 283 MiB on ARM64 and 234 / 271 MiB on x86-64, direct / experimental. The single-process iterative correction succeeded on both editors. The signed direct path recovered in two processes. Raw trial records include exact source verification, provider HTTP and schema bytes, native checks, peak OMP memory, time to first activity and total time. [ARM64 trial records](evidence/agent-tools-refinement/aarch64-trials.jsonl) · [x86-64 trial records](evidence/agent-tools-refinement/x86_64-trials.jsonl)

The live-model comparison is outstanding. Only that run can report configured-provider input and cached tokens, recovery behaviour and observed precision on the two new paired requests. The earlier live results and these deterministic timings do not establish a general real-model speedup.
