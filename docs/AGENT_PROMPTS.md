# Agent prompts and the Phase 1 review

The Host assembles one request for OMP. Architecture can change the GTK design guidance in a single Markdown file without editing the coordinator or the preserved Qt instructions. The reviewed implementation starts at V0.4.1 Main `a679358083ffd89e532ef3410b25c14858d2d911` on `codex/prompt-structure-phase1`.

## Where to edit

| Responsibility | Files |
| --- | --- |
| Who is asking, which directions count, D08 conflict voting, reference provenance and trust | [Common](../prompts/common.md) |
| Three-file GTK4 bundle, window lifecycle and permitted dependencies | [GTK4 format](../prompts/gtk4-v1.md) |
| Legacy complete App.qml response, Qt dimensions, fonts and annotation convention | [Qt format](../prompts/qml-v1.md) |
| Typography, responsive layout, original assets, annotations and press-and-hold behaviour in GTK4 | [Design guidance](../prompts/design-guidance.md) |
| Informational answers and exact checkpoint restoration | [Discussion and history](../prompts/tasks/discussion-and-history.md) |
| First creation, exact edits and validation feedback | [Create](../prompts/tasks/create.md), [edit](../prompts/tasks/edit.md), [correction](../prompts/tasks/correction.md) |
| Verified imported source, native preview, generated adaptation and bounded broker operations | [Import](../prompts/tasks/import.md) |

## How a request is assembled

The coordinator prepares the current request, directions, history and references. It resolves the selected images and Figma references before calling the [assembler](../src/agentprompt.cpp). Format and task selection use coordinator state. Text in a message or source file cannot select a resource path. Older projects with an absent, null or empty format tag use the preserved Qt path. An explicitly unsupported format produces a preparation error.

- A first GTK app can return a complete proposal. An existing bundle gets ordered exact edits with its SHA-256. A genuine wholesale replacement remains available for a normal request.
- Normal requests include the informational and restore contracts. The model can answer a question about the app without generating it. A restore selects the full saved checkpoint. The Host retrieves its exact contents. The assembler does not classify free text with keywords.
- A pending import gets the import contract. An imported native preview gets both the edit contract and bounded inspection guidance. The original source, generated adaptation and authoritative preview have distinct roles. Acquired excerpts and old diagnostics are omitted for ready previews under the existing context policy.
- A correction gets the edit digest and correction instructions. It can return a patch or ask for a genuine design decision. It cannot request more inspections, offer a restore or replace the app. The coordinator enforces revision, vote, attempt and time limits.
- Only the trusted edit fragment expands the single digest marker. The assembler then appends compact context JSON and the exact UTF-8 source under the existing transport headings. Placeholder syntax in those bytes stays literal.

CMake embeds the explicitly listed Markdown resources in the coordinator binaries. The Nix service source filter includes the same directory. Missing, blank or invalid UTF-8 instructions stop preparation. OMP receives the request as a private temporary file with the existing disabled-tool flags. Generated GTK applications continue to run with the user's permissions.

## What changed and how to review it

[Faithful extraction](https://github.com/mattatgit/Centaur/commit/300d5c3c5761aa54954e9f627028a7fc0d45e299) moved the compiled instructions and context preparation out of Agent. A synthetic OMP process captured the actual bytes sent by the unmodified V0.4.1 Host agent implementation. Twelve transport cases then matched those digests exactly, including whitespace.

[Wording and precedence](https://github.com/mattatgit/Centaur/commit/74c8f26634198263abeae7fe1130369c466a86c4) removed the unconditional full-app examples from ordinary edits, made answers and restores explicit alternatives, and gave correction precedence over import. The two formats now load independently. The visual guidance is editable without touching either response parsing or process management.

To change design guidance, edit [design-guidance.md](../prompts/design-guidance.md), run the prompt tests, inspect the differences in synthetic request captures and update their expected digests only for the intended wording. Use `CENTAUR_SYNTHETIC_PROMPT_OUTPUT` with the **test executable** and a private output directory to capture fixtures. Compare with the previous revision before updating [the digests](../tests/fixtures/prompts/digests.json). Run `ctest -R prompts --output-on-failure` in the configured build directory and the normal GTK4 integration workflow. The test executable embeds its fixtures and can run from an empty directory.

The scoped style check uses the existing Nix lock file. The current pins are clang-format 21.1.8 and Ruff 0.17.1.

```sh
nix shell --inputs-from . nixpkgs#llvmPackages_21.clang-unwrapped nixpkgs#ruff \
  -c bash scripts/check-prompt-format.sh
```

## Measurement method

The [workflow benchmark](../scripts/benchmark-prompt-workflows.py) reuses the [responsiveness harness](../scripts/benchmark-agent-response.py). It starts a disposable Host and bridge, sends a normal chat request, returns scripted OMP events, and checks the resulting source, revision and chat. The correction deliberately submits a nonexistent anchor first. The imported-preview case supplies a source inventory and transfers a real synthetic reference PNG. A separate transport fixture covers a pre-preview adaptation and original SVG content.

The fixture is a 600 × 842 Markdown editor with a GtkTextView. It contains no owner project, conversation or credentials. The native comparison runs from a temporary directory on each Linux architecture with the packaged GTK checker. It uses the same checker, tasks and script for both revisions. Each workflow executes three times. The test records actual request bytes, Host preparation, first simulated activity, validation and completion. Recovery records both attempts. Linux logs retain the per-trial measurements in the integration evidence. Additional five-run transport samples on the development Mac measure synchronous submission at microsecond resolution, including context serialization, writing the request file and starting the child. These timings do not measure model quality, provider latency, token cost or owner-perceived speed.

## Development-machine comparison

Medians on ARM64 macOS. Each cell shows V0.4.1 → Phase 1. The five transport runs measure submission with a warm runtime version cache. The three full-workflow runs use the real Host, Git history and GTK bundle syntax checker. Native window construction is covered separately on Linux. The two byte counts in the correction row are the original attempt and the repair.

| Workflow | Prompt bytes | Submission (ms) | First fixture activity (ms) | Completion (ms) |
| --- | --- | --- | --- | --- |
| First creation | 8456 → 7297 | 1.28 → 1.28 | 53 → 53 | 118 → 119 |
| Typography edit | 10400 → 8700 | 1.27 → 1.28 | 53 → 54 | 125 → 125 |
| Line-wrapping edit | 10268 → 8568 | 1.33 → 1.31 | 53 → 54 | 118 → 119 |
| Correction | 10148 + 10642 → 8448 + 8265 | 1.26 → 1.27 | 53 → 54 | 181 → 179 |
| Question | 10295 → 8595 | 1.22 → 1.31 | 53 → 53 | 70 → 71 |
| Imported preview and artwork | 16580 → 12910 | 1.33 → 1.31 | 54 → 55 | 124 → 126 |

Per revision, 18 of 18 workflows reached the expected outcome. Fifteen created or edited the app and three questions preserved its exact source. Each of the three injected bad anchors was rejected and recovered with one correction. All other cases completed on the first attempt. Timing differences at this scale do not establish an end-to-end speed gain.

## Linux verification

Both architectures passed the packaged prompt, core, LAN and Iroh suites and the native Wayland integration with two collaborating profiles. Each fast Python suite discovered 137 cases and skipped six environment-dependent cases. Three Figma reader tests passed per architecture. The review branch skipped the production publication job. [ARM64 job](https://github.com/mattatgit/Centaur/actions/runs/47728051558/job/146330883932) · [x86-64 job](https://github.com/mattatgit/Centaur/actions/runs/47728051558/job/146330884282)

Tested candidate `4437bdb8f2bdfd960d7dc2f0e2cb71167b0d6add`. Each architecture completed all 18 baseline and all 18 candidate workflows. This includes 15 saved changes and three informational answers per architecture and revision. Each deliberately invalid anchor needed exactly one correction. The production GTK validator constructed the generated windows on an isolated Wayland display. The Host read the embedded prompts from disposable project directories.

Median time from chat submission to verified completion, in milliseconds. Each cell shows V0.4.1 → Phase 1.

| Workflow | ARM64 | x86-64 |
| --- | ---: | ---: |
| First creation | 277 → 278 | 236 → 223 |
| Typography edit | 282 → 285 | 241 → 261 |
| Line-wrapping edit | 279 → 278 | 218 → 213 |
| Rejected edit and correction | 360 → 360 | 280 → 280 |
| Question | 86 → 87 | 68 → 67 |
| Imported preview and artwork | 282 → 286 | 224 → 230 |

Example prompt sizes on Linux were 10,387 → 8,687 bytes for a small visual edit and 10,629 → 8,252 bytes for the corrective attempt in the line-wrapping task. In the six candidate workloads, median Host time to a ready prompt was 0–1 ms at the instrument’s millisecond resolution. Full trial records include first simulated activity, request sizes, correction counts, validation and saving. [Linux measurements](evidence/agent-prompt-phase1/linux-trials.json)

The native tests use GitHub ARM64 and x86-64 Linux runners with the Nix packages. They did not use the owner’s VM, Framework, live Inkpad project or a provider account. The timings support a Phase 2 comparison with these fixtures. They do not predict model-generated edit success or interactive response speed.

## Workflow coverage

GTK4 integration runs on the review branch and watches prompts, retained C++, networking, packaging and tests. It builds and exercises the packaged product on both Linux architectures. The historical native workflow still uses its prototype push branch and now includes prompt-only pull requests. Release jobs keep their existing publication conditions.

## Next extraction boundaries

| Area | Follow-up worth evaluating |
| --- | --- |
| [Agent](../src/agent.cpp) | Keep OMP process ownership, timeout and cancellation together. Structured reply parsing and exact-patch reconstruction have independent test inputs and could move together if the tool pass needs them. |
| [Session](../src/session.cpp) | Keep authoritative apply, revision and agreement checks in one place. Isolate assembly of the Host's request state from queue scheduling before giving another operation access to it. Existing import and deployment modules provide precedents. |
| [GTK shell](../gtk4/embedding/shell.py) | Extract composer widget construction and its draft/attachment lifecycle as a unit when touched. Keep canvas transforms and pointer anchoring together. Existing attachment, activity and Settings modules already own related behaviour. |
| Documentation and evidence | The development guide and docs index retain Qt/ARM-only statements from the prototype. Annotate historical scope in a later documentation pass. The embedded GTK integration checks live beside product modules because packaged entry points import them. Inventory those dependencies before any move. Keep the Deploy feasibility evidence with its experiment and preserve the links from historical acceptance reports. |

For Phase 2, evaluate one bounded, read-only operation on a disposable import. Keep its capability decision, request identity, evidence and cancellation in the Host. Compare against these six workloads before widening the prototype. This is a proposal for review. Phase 1 changes neither the OMP session lifecycle nor available tools.
