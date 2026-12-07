# Experimental Centaur-controlled agent tools

The production baseline is V0.4.2 at `09b62fbe1a6d4e7543d7fa10265efcc8c75bc3ba`. The experiment lives on `codex/controlled-agent-tools-phase2`. The default Host continues to use the accepted Phase 1 request path.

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

The Framework live launcher reserves one slot before each owner-authorised submission. A second invocation can resume unattempted slots. It reuses the configured model with signed OMP, uses disposable Centaur homes and reports aggregate outcomes. Both builds use the same contained GTK checker in the live comparison. The recovery case deliberately rejects the first native check on both sides. The precision rubric for maintenance edits requires the exact requested source change. A valid alternative implementation can therefore miss this strict score. The final report contains the changed filenames and revision for interpretation.
