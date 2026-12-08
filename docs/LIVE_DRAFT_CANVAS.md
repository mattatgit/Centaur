# Phase 3B.1 · Host live draft canvas

The experimental branch starts at the accepted [Phase 3A evidence checkpoint](PRIVATE_DRAFT_INSPECTION.md). A person creating a GTK4 app can see its first useful screen while the Host continues the request. The canvas labels each non-interactive image **Draft preview**. An existing app stays interactive until a checked image is available.

## Review launcher

On a supported NixOS machine, use the exact source revision supplied in the review handover and the `live-draft-canvas` flake application. It opens a separate project directory under `centaur-acceptance/live-draft-canvas` in the user's state directory. It uses the ordinary runtime discovery rules. The experiment requires OMP 19.3.0 for controlled creation. Launching the window makes no model request. Submitting an agent brief uses the configured provider.

## What the Host does

1. A first-time creation begins with the project's existing empty state. The model supplies the files and dimensions for its first meaningful screen through `create_app`. Further changes use the established private edit and validation tools. Well-specified edits to existing apps continue through direct patches by default.
2. After a successful technical check, the Host may capture the exact draft for an open local canvas. The Phase 3A renderer uses a separate private display and a separate trusted capture process. The user service enforces the existing memory, process, CPU and wall-clock limits. The normal embedded preview loads saved source only.
3. The local image identifies the project, logical request, agent run, base revision, draft number and source digest. Each viewing window subscribes through its local connection. Closing the view removes its subscription. A new subscription cannot receive an old in-flight capture. The Host keeps images out of the project database, collaboration transport and model tool responses.
4. The Host independently validates the submitted proposal before committing it. The GTK window holds the matching checked image until the saved preview maps. Stop, a rejected final check or a pending conflict restores the prior app or empty project. Switching projects or losing the Host connection clears the local image. The ordinary chat and cancellation controls remain available.

Canvas capture adds no provider exchange. The separate `see_app` grant still binds model inspection to a specific request and model. A new chat request cannot attach the displayed draft through Centaur's automatic canvas capture.

## Bounds and interpretation

The Host performs at most three technical checks per private tool request. The first successful check of a changed source may incur one additional local capture before that tool call returns. Rechecking the same digest avoids another capture. Each frame is limited to 192 KiB PNG at a logical size of up to 1280 × 1024. Apps outside these limits can still pass technical validation and reach their accepted preview. Capture failure leaves a successful technical check usable.

The deterministic comparison uses the signed OMP package with a loopback provider and disposable projects. Its first-useful-frame metric starts immediately before message submission. It ends after a GTK frame paints and the observer records a canvas image containing the fixture's title background. The inter-draft intervals use the same clock. Completion is the Host's settled request. The memory figure is the GTK viewing process's peak resident size. Provider timings from these fixtures do not predict waits on an actual provider.
