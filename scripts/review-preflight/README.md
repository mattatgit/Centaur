# Managed OMP compatibility preflight

The signed ARM64 and x86-64 OMP 19.3.0 executables both accepted a Host-owned tool while general tools, extensions, context files, session persistence, skills, rules, LSP and title generation were disabled. This check uses an ordinary GTK4 editor fixture and a scripted HTTP model in a loopback-only network namespace. It exercises the packaged runtime independently of Centaur's coordinator. [Both native job results](https://github.com/mattatgit/Centaur/actions/runs/47740280366) · [Probe source](https://github.com/mattatgit/Centaur/blob/f194f1648404ee6e90630bab402338be8471bb2d/scripts/review-preflight/runtime.py)

| Observation | ARM64 | x86-64 |
| --- | --- | --- |
| Executable SHA-256 and recursive Nix signatures verified | Yes | Yes |
| OMP accepted the essential tool registration | Yes | Yes |
| Tools advertised on each of two task exchanges | Only `read_app_files` | Only `read_app_files` |
| Stylesheet supplied by the Host after OMP requested it | Yes | Yes |
| Second exchange received that result and returned the expected answer | Yes | Yes |
| OMP processes per task | 1 | 1 |
| Other HTTP requests to the fixture | 7, all without tools | 7, all without tools |
| Original fixture digest preserved | Yes | Yes |

The executable digests came from Centaur's reviewed installation manifest. The task prompt contained no stylesheet source. The first attempt counted tool-free background HTTP traffic as task traffic and rejected it. The corrected fixture identifies the synthetic task on the wire and counts other requests separately. The purpose of each background request has not been established. These counts do not measure billable requests to a real provider.

These jobs ran Nix-packaged binaries on native Linux CI workers. They establish protocol compatibility and the tool list exposed for this fixture. Stage A still needs the integrated Host broker, bounded reads, project and revision binding, replay rejection, cancellation checks and packaged NixOS coverage. Timing and live-model quality comparisons belong to Stage C.

The Phase 1 release preparation at `09b62fbe1a6d4e7543d7fa10265efcc8c75bc3ba` independently passed the x86-64 and ARM64 product and service checks. The preflight workflow checked out that exact input. Publication was skipped on the review branch. [Phase 1 pre-release checks](https://github.com/mattatgit/Centaur/actions/runs/47739994648)
