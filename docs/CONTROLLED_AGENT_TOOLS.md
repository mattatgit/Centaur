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
