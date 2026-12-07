# Experimental Centaur-controlled agent tools

The production baseline is V0.4.2 at `09b62fbe1a6d4e7543d7fa10265efcc8c75bc3ba`. The experiment lives on `codex/controlled-agent-tools-phase2`. The default Host continues to use the accepted Phase 1 request path.

**Architecture recommendation — keep the experiment opt-in.** The Host recovered from invalid drafts and accepted one exact revision in a single OMP session on both architectures. All 72 deterministic benchmark cases passed. In twelve live Framework requests, V0.4.2 passed six of six source and revision checks and the candidate passed five of six. The baseline live recovery injection did not run. The smaller initial briefings did not translate into lower total provider traffic in the deterministic edit comparisons. The [Framework results](#physical-framework-with-the-configured-model) give the precision and timing limits behind this recommendation.

## Read-only gate

Set `CENTAUR_AGENT_TOOLS=read-only` on a disposable Host using OMP 19.3.0. This mode is for informational requests about an existing Centaur-created GTK4 app. Creation, imports, approved resolutions, correction attempts and requests with images use the Phase 1 path from the outset. Each eligible request starts its own OMP process in an empty working directory. The Host sends its briefing after OMP acknowledges the Host tool list. The initial briefing includes the request, directions, conversation and window dimensions. The application files stay in the Host snapshot until requested.

`read_app_files` accepts one of `app.py`, `app.ui` and `style.css`, with optional inclusive one-based line bounds. Results identify the saved revision, returned range, total line count and truncation. A single read can return up to 160 lines and 16 KiB of file text. A line that cannot fit yields a structured error. The model cannot select a path, project or saved revision.

The Host accepts at most 24 calls, 2 KiB per argument object, 128 KiB of accumulated tool replies, a 512 KiB initial briefing and 32 MiB of incoming stream data. The existing 180-second response limit and single conditional extension still apply. Cancellation terminates the process group. Calls must arrive on the current request's pipe, with unused transport and model call IDs. The Host checks the authoritative revision, epoch and source digest before serving a read or accepting an answer.

The experimental transport negotiates OMP protocol 2. A frame requiring chunking exceeds this experiment's limit and stops the request. Completion requires an admitted prompt, a complete assistant stop, the matching settled prompt result and normal process exit. The Host can accept a complete informational answer on this path. It discards malformed, cancelled or unfinished responses.

### Evidence

Both exact signed OMP 19.3.0 packages ran with the real Centaur Host and a disposable Markdown editor. In one OMP process the synthetic provider requested the stylesheet, read the interface and returned an answer. Its three exchanges offered only `read_app_files`. Seven additional requests observed at the synthetic provider offered zero tools. The test compared the saved source bytes and revision after the answer. [Two-architecture Host integration](https://github.com/mattatgit/Centaur/actions/runs/47749291369)

Both Nix builds also passed the deterministic request-level tests for cancellation, duplicate calls, mismatched prompt IDs, truncated and failed responses, and a revision changing between reads. These fixtures specifically exercise the Host's handling of malformed protocol traffic. [Bounded protocol regressions](https://github.com/mattatgit/Centaur/actions/runs/47749469109)

The lossless protocol check and a real Host Stop during the first read passed on both signed runtimes. Stop produced one cancellation notice and preserved the editor's source and revision. [Stage A gate](https://github.com/mattatgit/Centaur/actions/runs/47749801351)

## Private editing gate

A disposable Host enables editing with `CENTAUR_AGENT_TOOLS=draft` and the absolute path to the packaged `gtk4-preview.draftChecker` in `CENTAUR_AGENT_DRAFT_CHECKER`. A Guest uses the Host's configuration. Eligible requests concern an existing Centaur-created GTK4 app. They can include local visual references totalling up to 200 KiB before encoding. First creation, imported projects, approved resolutions, larger visual inputs and incompatible OMP versions use the existing request path. Selection happens before the prompt is sent.

| Operation | Host responsibility |
| --- | --- |
| `read_app_files` | Read the requested lines in the current private draft. Return both the accepted revision and draft number. |
| `app_history` | Return at most twelve accepted checkpoints with timestamps and bounded descriptions. Restoration resolves a known checkpoint using the existing coordinator. |
| `edit_app` | Apply a batch of exact replacements and optional window dimensions using the existing focused-edit validator. A successful batch advances the draft number and invalidates the previous check. |
| `check_app` | Validate that draft with the native GTK checker in a fresh private display and filesystem. Return a structured result to the same OMP request. |
| `submit_change` | Freeze the checked draft, its message and its conflict classification. The coordinator takes over after OMP confirms completion and exits successfully. |

An edit argument can occupy up to 64,000 bytes. The Host permits six edit attempts and three native draft checks within the overall 24-call limit. Each check has a ten-second Host deadline. The checker runs under a user service scope with a 768 MiB memory limit, 96 tasks, one CPU of quota and a 30-second outer lifetime. It receives the candidate bundle, a temporary home and a private X display. Stop closes the checker's input and cancels the OMP process group. These controls apply to the checker. Applications launched in Centaur's regular preview retain their existing execution model.

The saved project, accepted history and participant screens receive a change through the existing coordinator. The Host checks the logical request, original revision, epoch and source digest. It verifies the stored proposal again when native validation finishes. A conflict goes through the existing affected-author vote. A compatible submission can commit once. A durable request marker prevents automatic provider replay after a Host restart.

## Comparison method

The baseline is the signed V0.4.2 binary for each architecture. Both sides use the exact published OMP 19.3.0 runtime and start each case with a fresh workspace. The deterministic provider answers six tasks against a 600 × 842 Markdown editor. Creation and imported-project edits exercise the legacy path on both builds. The visual edit, behaviour edit, recovery and informational question exercise the private tools on the candidate. Expected source, revision and terminal outcome are checked for every case. The unchanged-source comparison for an informational answer is byte-for-byte.

Three paired trials per task per architecture alternate the build order. Reported prompt bytes refer to the initial Host briefing for each process. Tool reply bytes include the serialized result envelope. The synthetic provider's HTTP byte count also includes the tool definitions and context that OMP resends on later exchanges. Byte counts and tokens are different measures. Peak memory covers the OMP child observed by the wrapper. The native checker's resource cap is separate. The first meaningful activity is the first observed read, edit, model-processing, response or validation caption.

The Framework live launcher reserves one slot before each owner-authorised submission. A second invocation can resume unattempted slots. It reuses the configured model with signed OMP, uses disposable Centaur homes and reports aggregate outcomes. The live comparison intends to use the same contained GTK checker and reject the first check on both sides for the correction task. The launcher discrepancy below affected the recorded run. The precision rubric for maintenance edits requires the exact requested source change. A valid alternative implementation can therefore miss this strict score. The final report contains the changed filenames and revision for interpretation.

## Candidate results

The tested source is [10f24e304c7ce8763e9e0f105133289220429659](https://github.com/mattatgit/Centaur/commit/10f24e304c7ce8763e9e0f105133289220429659). In the ARM64 UTM guest, the private draft failed XML validation, then failed Python validation, then passed after the second correction. OMP completed all nine tool calls in one process. The Host independently checked the frozen proposal and committed just one revision. The final source matched the original 600 × 842 editor with only its width changed to 612. A separate Stop during reading produced one cancellation notice and preserved the original bytes and revision. [ARM64 gate observations](evidence/agent-tools-phase2/aarch64-utm-gates.json)

All 36 ARM64 comparison outcomes matched their expected application source, revision and terminal result. The following are medians of three trials per build. Each pair reads **V0.4.2 → candidate**. The byte column includes all primary HTTP request bodies across a workflow. Auxiliary discovery traffic is excluded. [ARM64 trial records](evidence/agent-tools-phase2/aarch64-utm.jsonl)

| ARM64 workflow | OMP processes | Provider exchanges | First meaningful activity, ms | Completion, ms | Bytes sent to provider |
| --- | ---: | ---: | ---: | ---: | ---: |
| Create | 1 → 1 | 1 → 1 | 243 → 235 | 392 → 388 | 18,589 → 18,591 |
| Visual edit | 1 → 1 | 1 → 5 | 264 → 306 | 415 → 6,795 | 20,522 → 94,367 |
| Behaviour edit | 1 → 1 | 1 → 5 | 241 → 299 | 396 → 6,819 | 19,927 → 92,940 |
| Correction | 2 → 1 | 2 → 7 | 249 → 292 | 792 → 10,037 | 39,416 → 133,799 |
| Informational question | 1 → 1 | 1 → 3 | 244 → 286 | 265 → 353 | 19,950 → 54,738 |
| Imported edit | 1 → 1 | 1 → 1 | 262 → 258 | 417 → 411 | 24,750 → 24,752 |

For the ARM64 correction, the two baseline briefings totalled 16,818 bytes. The candidate sent one 4,496-byte briefing, received 833 bytes of tool arguments and returned 1,243 bytes of tool results. OMP resent the tool schemas and accumulated conversation to the provider on successive exchanges. Across the four eligible workloads, median peak OMP memory went from 256 to 286 MiB. These figures cover the OMP child. They exclude the Host and GTK checker.

The deterministic comparison includes each product's ordinary final-validation path. The candidate starts a fresh private X display for every draft check and again for final validation. The packaged Xvfb launcher applies a three-second startup sleep by default. An ordinary candidate edit does this twice. The recorded Framework run also used different final-validation paths, as detailed below. [Pinned Xvfb launcher](https://github.com/archlinux/svntogit-packages/blob/87f67054c49b32511893acd22be94c47ecd44b4a/trunk/xvfb-run#L149-L165)

The hardware-accelerated x86-64 NixOS guest also passed all 36 comparisons and the separate two-correction and Stop gates. The downloaded benchmark artifact matched GitHub's recorded ZIP SHA-256, `a98259befc46026eed78af8cc42e476035b71699b296dcaad24281c2f68ddf2f`. [Native gate and benchmark job](https://github.com/mattatgit/Centaur/actions/runs/47753890786/job/146412756846) · [Trial records](evidence/agent-tools-phase2/x86_64-nixos.jsonl) · [Gate observations](evidence/agent-tools-phase2/x86_64-nixos-gates.json)

| x86-64 workflow | OMP processes | Provider exchanges | First meaningful activity, ms | Completion, ms | Bytes sent to provider |
| --- | ---: | ---: | ---: | ---: | ---: |
| Create | 1 → 1 | 1 → 1 | 598 → 645 | 1,091 → 1,110 | 18,598 → 18,600 |
| Visual edit | 1 → 1 | 1 → 5 | 642 → 694 | 1,140 → 8,261 | 20,531 → 94,417 |
| Behaviour edit | 1 → 1 | 1 → 5 | 635 → 658 | 1,089 → 8,243 | 19,936 → 92,990 |
| Correction | 2 → 1 | 2 → 7 | 619 → 648 | 2,116 → 11,924 | 39,434 → 133,869 |
| Informational question | 1 → 1 | 1 → 3 | 626 → 672 | 663 → 779 | 19,959 → 54,763 |
| Imported edit | 1 → 1 | 1 → 1 | 639 → 659 | 1,133 → 1,140 | 24,765 → 24,767 |

GitHub's ARM64 runner attempted to boot a nested NixOS VM using KVM and fell back to CPU emulation. On this revision its read and Stop gates passed. The Host reached its ten-second deadline during the first private validation and the hosted job failed. The passing ARM64 results above came from the independent UTM guest using the same source, signed OMP and production time limits. [Hosted ARM64 job](https://github.com/mattatgit/Centaur/actions/runs/47753890786/job/146412756484)

The revised test harness at `9a2877a` passed the restricted-tool, native recovery, Stop, validation-injection and six-workflow comparisons on both hosted architectures. ARM64 ran the Nix packages on a native Ubuntu runner with a local test provider. x86-64 ran them inside hardware-accelerated NixOS. The Centaur product source is identical to the physical Framework candidate at `10f24e3`. [ARM64 checks](https://github.com/mattatgit/Centaur/actions/runs/47756109978/job/146419740282) · [x86-64 checks](https://github.com/mattatgit/Centaur/actions/runs/47756109978/job/146419740442)

The two-peer tests use real Host and Guest controllers with a deterministic runtime. A Guest can stop during editing or checking. A process exit after submission and before verified completion leaves the saved source and history intact. With incompatible directions, the first participant's vote leaves both intact and the second matching vote produces one accepted revision on both peers. The protocol tests cover a stale base, a late event, changed prompt identity, duplicate calls, oversized input and incomplete output. [Two-peer scenarios](../tests/tst_network.cpp) · [Protocol tests](../tests/tst_agenttools.cpp)

Both full GTK4 product jobs passed at `9a2877a`, including 137 Python tests and all five service test targets on each architecture, followed by the native desktop and two-profile integration checks. Earlier UI tests had clicked a project tile while its creation revision was arriving and the imported-app Run control while the workspace was entering. The updated tests wait for the relevant saved revision and settled workspace. All edits after the live candidate through this revision concern test code or CI. [ARM64 product regressions](https://github.com/mattatgit/Centaur/actions/runs/47756110028/job/146419740794) · [x86-64 product regressions](https://github.com/mattatgit/Centaur/actions/runs/47756110028/job/146419741148)

## Physical Framework with the configured model

The owner returned all twelve authorised submissions from the physical x86-64 Framework. Both builds used `openai-codex/gpt-6.2-sol`. Each case used one OMP process and took its expected path. V0.4.2 met the requested source and revision rubric on six cases. The candidate met it on five. Both informational answers correctly reported 600 pixels and preserved the source byte-for-byte. Both builds created a native multiline editor and made the precise visual, behaviour and imported edits. [Owner-supplied aggregate report](evidence/agent-tools-phase2/framework-live.json)

| Live workflow | V0.4.2 completion | Candidate completion | First meaningful activity, seconds, baseline → candidate | Candidate tool calls | Precision or acceptance outcome |
| --- | ---: | ---: | ---: | ---: | --- |
| Create | 78.67 s | 64.66 s | 2.94 → 1.78 | 0 | Both passed through the legacy path |
| Visual edit with image | 4.67 s | 16.70 s | 1.43 → 3.02 | 5 | Both passed the exact edit |
| Behaviour edit | 3.97 s | 170.40 s | 1.52 → 155.70 | 5 | Both passed the exact edit |
| Correction | 4.84 s | 27.97 s | 1.51 → 1.89 | 9 | Baseline injection missed. Candidate recovered and committed, then missed the exact-edit rubric |
| Informational question | 155.67 s | 3.77 s | 155.50 → 1.96 | 1 | Both answered correctly with revision 1 intact |
| Imported edit with image | 4.28 s | 4.68 s | 1.86 → 1.61 | 0 | Both passed through the legacy path |

The live correction asked for a 14px-to-16px font-size change only. The candidate observed the injected failure, attempted two edits, ran two private checks and committed revision 2 exactly once. The only changed file reported was `style.css`. The aggregate record omits the generated source and top-level field values. It cannot establish whether the difference was a harmless CSS rewrite, a styling error or an additional metadata change. It supplies no hands-on visual acceptance.

The signed desktop wrapper set `CENTAUR_GTK_RUNNER` to its packaged preview after the harness requested its test checker. The baseline's injection marker stayed absent and it recorded one 158 ms native check. The candidate's controlled path selected its private checker separately and recorded the injection. The baseline result therefore measures ordinary editing. A paired live recovery or equal-checker timing comparison remains open. The harness now resolves the exact service binaries from the signed package and requires a local-provider preflight to observe rejection and recovery on both sides before using a configured account. The corrected preflight passed on ARM64 NixOS in UTM. The baseline recovered in two OMP processes, and the candidate recovered in one with two private checks. Both reached the exact expected source and revision. These two runs used the local test provider. The twelve live submissions above are the complete authorised run. [Preflight measurements](evidence/agent-tools-phase2/validator-preflight-aarch64.jsonl)

| Live workflow | OMP-reported input tokens, baseline → candidate | Cache-read tokens, baseline → candidate | Output tokens, baseline → candidate |
| --- | ---: | ---: | ---: |
| Create | 4,216 → 4,241 | 0 → 0 | 3,788 → 3,137 |
| Visual edit | 4,771 → 9,071 | 0 → 12,032 | 154 → 198 |
| Behaviour edit | 4,561 → 5,094 | 0 → 15,360 | 115 → 208 |
| Correction | 4,571 → 15,121 | 0 → 19,200 | 162 → 522 |
| Question | 4,567 → 4,157 | 0 → 3,584 | 23 → 53 |
| Imported edit | 5,545 → 5,555 | 0 → 0 | 122 → 147 |

These totals sum OMP's reported `input`, `cacheRead` and `output` across assistant messages. It reported zero cache-write tokens throughout. Peak OMP memory across the four controlled workloads ranged from 290 to 311 MiB on the candidate and 278 to 281 MiB on the baseline. One trial per task and large first-activity delays on opposite sides prevent a general provider-speed conclusion. The displayed outcome and usage for each individual trial remain available in the [Framework records](evidence/agent-tools-phase2/framework-live.json).

## Recommendation and remaining gates

**Keep the tools opt-in.** The private loop met its functional goal in both tested NixOS environments. Recovery used a single OMP process. On the small editor, the loop also increased the number of provider exchanges, total HTTP bytes and time to commit. The configured model completed genuine edits, but missed the exact recovery rubric. Both the live and deterministic trials show that a smaller first briefing can still require more total provider context.

Before recommending default use, establish exact recovery precision with a genuine rejection on both live paths, and measure a readiness-based private display startup under the same isolation, cancellation and validation limits. Review the cost of resending accumulated context on a larger app. Keep the independent final validation and affected-author votes in place.

Before Phase 3 exposes any draft to collaborators, Architecture should define which draft revisions each participant can see and how Stop, superseding directions, disconnection and validation failure withdraw them. A shared preview will need an explicit isolation and resource policy. The Phase 2 checker protects validation workers. Ordinary embedded previews still use their existing execution model. Production publication requires separate Architecture review and owner acceptance.
