# Phase 3B.1 · Host live draft canvas

## Architecture closure and production defaults

Architecture accepted the engineering through `d08b0121febe085c76ac7bbe71c77115565e03b1` after the owner's successful ARM64 VM creation trial. The Host received the first complete `create_app` call at 51.150 s, GTK painted the sole draft at 52.563 s and the accepted app became interactive at 66.622 s. Most of the elapsed time preceded that first complete call. The trial showed one draft and did not establish progressive visual refinement.

V0.4.3 uses direct creation and direct patches in ordinary sessions. New applications using the default design get an editable window scaffold with rounded corners and a close control. Existing saved applications keep their source. The canvas supports rounded shadows, surface transparency, reopening a closed preview and an aligned dot grid.

Controlled creation and presentation of checked drafts require the experimental launcher. Model inspection of a private rendering also requires separate request-scoped authority. The production UI has no mode selector. The runtime identity safeguards and bounded RPC transport remain in place for experimental sessions.

Earlier meaningful submissions and refinement, the visibility of the Draft preview indicator, initial window dimensions relative to the canvas, and collaborator-visible drafts remain open. The following sections preserve the experimental procedure and earlier measurements.

The experimental branch starts at the accepted [Phase 3A evidence checkpoint](PRIVATE_DRAFT_INSPECTION.md). A person creating a GTK4 app can see its first useful screen while the Host continues the request. The canvas labels each non-interactive image **Draft preview**. An existing app stays interactive until a checked image is available.

## Review launcher

On ARM64 or x86-64 NixOS, run the pinned candidate in Console.

```sh
nix --extra-experimental-features 'nix-command flakes' run github:mattatgit/Centaur/d0e2c29380fb49d58adabf071696d1838aebef58#live-draft-canvas
```

It opens a separate project directory under `centaur-acceptance/live-draft-canvas` in the user's state directory. It uses the ordinary runtime discovery rules. The experiment requires OMP 19.3.0 for controlled creation. Launching the window makes no model request. Submitting an agent brief uses the configured provider.

## What the Host does

1. A first-time creation begins with the project's existing empty state. The model supplies the files and dimensions for its first meaningful screen through `create_app`. Further changes use the established private edit and validation tools. Well-specified edits to existing apps continue through direct patches by default.
2. After a successful technical check, the Host may capture the exact draft for an open local canvas. The Phase 3A renderer uses a separate private display and a separate trusted capture process. The user service enforces the existing memory, process, CPU and wall-clock limits. The normal embedded preview loads saved source only.
3. The local image identifies the project, logical request, agent run, base revision, draft number and source digest. Each viewing window subscribes through its local connection. Closing the view removes its subscription. A new subscription cannot receive an old in-flight capture. The Host keeps images out of the project database, collaboration transport and model tool responses.
4. The Host independently validates the submitted proposal before committing it. The GTK window holds the matching checked image until the saved preview maps. Stop, a rejected final check or a pending conflict restores the prior app or empty project. Switching projects or losing the Host connection clears the local image. The ordinary chat and cancellation controls remain available.

Canvas capture adds no provider exchange. The separate `see_app` grant still binds model inspection to a specific request and model. A new chat request cannot attach the displayed draft through Centaur's automatic canvas capture.

## Bounds and interpretation

The Host performs at most three technical checks per private tool request. The first successful check of a changed source may incur one additional local capture before that tool call returns. Rechecking the same digest avoids another capture. Each frame is limited to 192 KiB PNG at a logical size of up to 1280 × 1024. Apps outside these limits can still pass technical validation and reach their accepted preview. Capture failure leaves a successful technical check usable.

The deterministic comparison uses the signed OMP package with a loopback provider and disposable projects. Its first-useful-frame metric starts immediately before message submission. It ends after a GTK frame paints and the observer records a canvas image containing the fixture's title background. The inter-draft intervals use the same clock. Completion is the Host's settled request. The memory figure is the GTK viewing process's peak resident size. Provider timings from these fixtures do not predict waits on an actual provider.

## Engineering results

The review revision is `d0e2c29380fb49d58adabf071696d1838aebef58`. Each job ran the signed OMP 19.3.0 package with a deterministic local provider. Each timing below is one trial. The one-draft creation ran first in each suite. These figures support a comparison between seeing the first screen and reaching the final app within each request. [Controlled tool and rendering jobs](https://github.com/mattatgit/Centaur/actions/runs/47993824104) · [GTK4 integration jobs](https://github.com/mattatgit/Centaur/actions/runs/47993824116)

| Machine | Request | First useful frame | Gaps between drafts | Host saved | Interactive preview painted | Provider exchanges | Peak GTK viewer RSS |
| --- | --- | ---: | --- | ---: | ---: | ---: | ---: |
| Native ARM64 Linux | One-draft creation | 2.86 s | — | 3.32 s | 3.91 s | 3 | 160.1 MiB |
| Native ARM64 Linux | Three-draft notebook | 1.58 s | 1.03 s, 1.08 s | 4.11 s | 4.56 s | 5 | 164.4 MiB |
| Native ARM64 Linux | Edit to saved app | 1.50 s | — | 1.95 s | 2.50 s | 3 | 171.8 MiB |
| x86-64 NixOS VM | One-draft creation | 5.51 s | — | 6.77 s | 8.52 s | 3 | 147.9 MiB |
| x86-64 NixOS VM | Three-draft notebook | 4.21 s | 2.79 s, 2.69 s | 10.89 s | 12.60 s | 5 | 148.7 MiB |
| x86-64 NixOS VM | Edit to saved app | 3.72 s | — | 4.96 s | 6.63 s | 3 | 160.4 MiB |

On each architecture, the notebook first displayed a working writing surface, then a larger aligned heading, then a live word-count implementation. All three private drafts resulted in one accepted application commit. The Host kept the existing-app canvas at 125% with the same 42-pixel pan offset through the handoff. The notebook captures use 75%. The native preview adds its compositor shadow around the accepted window. [ARM64 measurements](evidence/live-draft-canvas/aarch64-linux/measurements.json) · [x86-64 measurements](evidence/live-draft-canvas/x86_64-linux/measurements.json)

All nine canvas cases passed on each architecture. Both jobs exercised Stop before and after the first paint, invalid first-draft correction, an independently rejected final proposal, stale events delivered after leaving a project, and a disconnected then restarted GTK window. Each failed or cancelled creation retained its original revision and empty source. After reconnection the observer required a painted revision 2 before recording a successful handoff. The earlier controlled-request interruption, conflict, private inspection and resolved-font gates also ran. Each private worker retained its 768 MiB, 96-task and one-CPU limits.

### Retained canvas frames

- **Native ARM64 Linux** — [First screen](evidence/live-draft-canvas/aarch64-linux/canvas-1.png) · [Heading refinement](evidence/live-draft-canvas/aarch64-linux/canvas-2.png) · [Word count](evidence/live-draft-canvas/aarch64-linux/canvas-3.png) · [Accepted app](evidence/live-draft-canvas/aarch64-linux/accepted.png)
- **x86-64 NixOS VM** — [First screen](evidence/live-draft-canvas/x86_64-linux/canvas-1.png) · [Heading refinement](evidence/live-draft-canvas/x86_64-linux/canvas-2.png) · [Word count](evidence/live-draft-canvas/x86_64-linux/canvas-3.png) · [Accepted app](evidence/live-draft-canvas/x86_64-linux/accepted.png)

The x86-64 runs used NixOS under hardware virtualisation. The ARM64 canvas checks ran the Nix-packaged application on a native Linux GitHub runner. Provider response quality, physical-device performance and owner visual acceptance remain outside these deterministic measurements. Production remains V0.4.2. Guest-visible drafts remain deferred.
