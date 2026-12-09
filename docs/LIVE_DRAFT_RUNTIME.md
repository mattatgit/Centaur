# Phase 3B.1 mixed-runtime investigation

**Owner acceptance is on hold. Production is V0.4.2.** The corrective candidate is [`332b6f0430c15f978bc516a64c695de39cc5b102`](https://github.com/mattatgit/Centaur/commit/332b6f0430c15f978bc516a64c695de39cc5b102).

## What happened on the Framework

Installer inspected the original workspace on 9 December while the processes were still running. The frontend and bridge were the intended corrective build. The process serving the same profile was the Host left running by the preceding candidate. The store paths were matched to independently evaluated, pinned x86-64 flake outputs.

| Component | PID | Build | Started on 9 December (AEDT) | Observed executable or frontend entry |
| --- | ---: | --- | --- | --- |
| Host | 11438 | `d0e2c29` | 10:55:26 | `/nix/store/nrzk4bganikkcza62kh3bp925ky36cik-centaur-services-0.3.1/bin/.centaur-host-wrapped` |
| GTK frontend | 19295 | `7e9fcae` | 14:02:56 | `/nix/store/qn9z7v4iwjs4v1mx6qrhxml9d0vdcpdk-centaur-gtk4-preview-0.4.2/bin/.centaur-gtk4-wrapped` |
| Bridge | 27110 | `7e9fcae` | 14:04:16 | `/nix/store/xxv8bsyiqy9bhssm7jvhdds17cjnnl7l-centaur-services-0.3.1/bin/.centaur-gtk4-bridge-wrapped` |

The frontend entry ran under `/nix/store/bya4ansy58az5133kryqp2cvrxbnz8qy-python3-3.14.10/bin/python3.14`. All three resolved to the user's `$HOME/.local/state/centaur-acceptance/live-draft-canvas`. At 14:08 the new app was saved with `centaur-basic-v1`. Its Python and CSS both lacked the versioned window scaffold. The earlier app in the same profile had the same markers. The journal directory `diagnostics/creations` did not exist, so it had no permissions to inspect.

The old Host had live canvas enabled, the default tool mode and an executable draft checker. Its process started 3 hours 7 minutes before the corrective frontend. Both earlier launchers selected the same directory. The bridge accepted the first Host reachable at its per-profile socket. Closing the first frontend had closed its bridge and left its Host running.

Installer read the surviving Host's own discovery result over its local socket after checking the responding process ID. The Host reported `ready`, `external`, OMP **19.0.1**, at `$HOME/.nix-profile/bin/omp`. This is a second eligibility issue. The old Host accepts that version for ordinary agent work but explicitly requires 19.3.0 to enter controlled creation. The observed combination would take the direct path and produce no controlled draft captures. The snapshot records the surviving process's discovery at inspection time. There is no per-request record of its earlier route.

This accounts for the new frontend's dotted canvas alongside the previous Host's source generation and missing timing writer. The evidence cannot reconstruct the first tool call or actual paint time for either historical request. The original minute-long wait remains unexplained.

## Correction

The experimental launcher now uses a revision-scoped acceptance profile. On startup the real frontend verifies its packaged location and both service paths against its installed manifest. The bridge checks the Linux local socket peer's user and executable against its own packaged Host. It then requires a local Host identity message with matching profile, feature flags and executable checker. A mismatch is refused with an explanation. The same checks run on reconnection. The GUI bridge waits for verification before restoring remembered collaborations.

The launcher leaves existing Hosts running. Production projects, the preserved acceptance workspace and previous requests are outside the new profile. The creation contract, model and scaffold are unchanged in this correction. The sidebar version chip now fits its text with 6px padding on each side. It retains the 24px height, existing radius, hover and dot placement.

## Provider-free preflight

On the physical x86-64 Framework, run the following in Console for the new candidate profile. It selects the exact signed 19.3.0 executable for this launch only. If that store path is absent the command stops before starting a Host. The owner's existing external OMP and its settings stay in place.

```sh
(
  omp=/nix/store/r42rqmkv0a5fkrpsb9wgj9wjdxv1hq04-omp-19.3.0/bin/omp
  test -x "$omp" || { echo 'The signed Framework OMP 19.3.0 is absent from this Nix store.'; exit 1; }
  CENTAUR_AGENT="$omp" nix --extra-experimental-features 'nix-command flakes' run github:mattatgit/Centaur/332b6f0430c15f978bc516a64c695de39cc5b102#live-draft-canvas -- --preflight
)
```

The Host performs a temporary write, flush, read and removal in its timing directory. Check for `"ready": true`, frontend build `332b6f0`, OMP `19.3.0` and `"journalWritable": true`. A successful command exits zero. Repeating it reuses the matched Host. No provider authentication or inference is needed. Without the per-launch override, preflight uses ordinary discovery and reports a prerequisite failure if it finds the Framework's external 19.0.1 again.

Source attribution for the first on-device inventory and the executable mappings is preserved in the [diagnostic used by Installer](https://github.com/mattatgit/Centaur/blob/c3a2b8be94ddf829c0f435c31f54a784ea0803fd/scripts/acceptance/inspect_framework_runtime.py). The [follow-up diagnostic](https://github.com/mattatgit/Centaur/blob/afd0a97f0924e1c158fa2a39483ea8b505102533/scripts/acceptance/inspect_framework_runtime.py) also tries the public Qt socket pathname and authenticates the responding PID before reading OMP discovery.

## Regression evidence

The runtime and UI changes are independently reviewable at [`9de15a9`](https://github.com/mattatgit/Centaur/commit/9de15a97e3fa6bd3b77b932e56af8a1367a67f1a). During verification, the x86-64 test coordinator twice saw an empty paint timestamp because it could stop its observer as soon as the output filename appeared. The final test-only change closes the temporary file before renaming it to the completion marker. The app's timing and rendering paths are identical at the two revisions.

On each architecture, the test closed an old bridge, kept its real V0.4.2 Host and a second window running, and tried the new frontend on the same disposable profile. The new frontend refused the old Host. Its PID, executable, open bridge and file marker survived the attempt. A separate test started the candidate Host with the wrong feature settings and verified refusal before any journal probe.

On a fresh profile, the exact packaged frontend and bridge connected to the candidate Host. It verified the explicitly selected signed OMP 19.3.0 runtime, its executable checker and the timing-directory write. A second preflight reused the same Host PID. The preflight tests performed no inference or app creation. Both architecture jobs passed at the pinned candidate. Each retained report identifies the source revision, CI artifact and its independently checked archive digest. [ARM64 preflight](evidence/live-draft-runtime/aarch64-linux.json) · [x86-64 preflight](evidence/live-draft-runtime/x86_64-linux.json) · [CI run](https://github.com/mattatgit/Centaur/actions/runs/48222726913)

The GTK tests passed on both architectures. They compare two label lengths against measured text widths, verify equal 6px side padding and 24px height, check the notification dot against the top-right corner, hover the chip and open Settings through it. The ARM64 fixture measured 49 × 24px for `V0.4.0`. [Screenshot](evidence/live-draft-runtime/sidebar-chip-available.png) · [GTK4 integration on both architectures](https://github.com/mattatgit/Centaur/actions/runs/48222727101)
