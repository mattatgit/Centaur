# Host runtime packaging pilot

## Decision for Architecture

Retain the unmodified upstream OMP 19.3.0 package. The pilot offers a signed download for each Linux architecture and leaves agent orchestration in Centaur. The new installer, build workflows, tests and setup design are experimental. Cache installation, update, rollback and two-machine collaboration passed on both architectures. The local model failed the ordinary Inkpad edit and in-app image question. Hold production integration for an authorised account test and durable distribution.

## What was built and signed

The native builders used the default Nix output at upstream commit `828ffec8b1250c7da95df78d6ce27857ae9a8df7`. Both reported `omp/19.3.0`. The source NAR hash was `sha256-DaKYtTiI+TLg6mOaNAGdJnHyN+PpgF1/srGFio5qQ4M=`. The locked transitive inputs, including Nixpkgs `f4a03c008967841f2a0b3cb7c436fc6fc31671f6`, are recorded. The experiment started at the accepted feasibility revision `8e242b2783839962c64554ff948da482a2e77bc0` and tested with the published Centaur app at `96859e95ce7dfc84f896af40909d0c943eb8afa4`. [Upstream recipe](https://github.com/can1357/oh-my-pi/tree/828ffec8b1250c7da95df78d6ce27857ae9a8df7) · [Input lock](evidence/upstream-source.json) · [Native build and signing run](https://github.com/mattatgit/Centaur/actions/runs/46386775682)

| Signed artifact | ARM64 | x86-64 |
|---|---|---|
| GitHub archive | [15364272530](https://github.com/mattatgit/Centaur/actions/runs/46386775682/artifacts/15364272530) | [15364186843](https://github.com/mattatgit/Centaur/actions/runs/46386775682/artifacts/15364186843) |
| Package NAR SHA-256 | `sha256-3T7RXxyLhEvu39716wk2ZFwr2bbbZWmJuoE5UnnIsPc=` | `sha256-ThMU/MB90UYO60G+R2PUfalomMoj4f1EUG24yk5cikA=` |
| Unwrapped executable SHA-256 | `31f3fe2678e5f6e81d34ff54363de24b1a8965906c3a6980ed64f40780d67253` | `ff66b9bfaf91efedadf6ad8c51b2c429cbebbbbba3d857df7de9dd467c714713` |
| Complete archive bytes | 220,463,074 | 228,184,464 |

A distinct one-use key signed all 49 paths per architecture. The signing job had read-only GitHub access and discarded its private key. A separate commit pinned each receipt digest, archive digest and public key before installation testing. The private machines verified GitHub's archive checksum, compared the independently downloaded receipt with the one inside the archive, verified signatures against the pinned key, compared the complete inventory, physically rehashed the local store contents and checked the executable SHA-256. A repeated upstream build requires **new evidence** even when Nix assigns the same store path. [Artifact pins](pins.json) · [ARM64 full receipt](evidence/aarch64-linux-receipt.json) · [x86-64 full receipt](evidence/x86_64-linux-receipt.json)

Both ZIPs contain the upstream MIT `LICENSE` (SHA-256 `16c45f9d667442781f03fa198914cc39abcaa48ec5ed8f644643e554ca2fbf63`) and the combined coding-agent/native `THIRD-PARTY-NOTICES.txt` (`a8b2f960338a534279b060de09aeb7d17adcfc1a53983138fa4bdbcd6642cd0a`). The build compared these with the pinned upstream source and the installed package. The library index records release versions, Nixpkgs licence declarations, source locations and output matches for the other 47 paths. Bootstrap variants are labelled separately. Preserve the notices, locked recipes and corresponding source availability when selecting a permanent binary distribution channel. [Library licence and source index](evidence/closure-license-index.json)

## Download and installation

The private NixOS 26.05 machines held the accepted app and the test tools. Both needed two additional store paths, OMP and its native component. Their missing compressed NAR payloads were 184,462,696 bytes on ARM64 and 189,942,684 bytes on x86-64. Installed NAR sizes for those two paths were 377,618,696 and 394,375,984 bytes respectively. These inventory figures describe the observed starting state. The following transfer measurements use separate test stores on those machines. [Private installation evidence](evidence/private-install.json)

| Measured per machine | ARM64 | x86-64 |
|---|---:|---:|
| Cold NAR transfer, 49 paths | 209.6 MiB | 216.9 MiB |
| Additional transfer, two missing paths | 175.9 MiB | 181.1 MiB |
| Full closure on disk | 513.0 MiB | 503.4 MiB |
| Additional space on disk | 360.2 MiB | 376.2 MiB |

Both guests fetched the signed NARs through a metered HTTP server into new private stores. One store started empty. Another started with exactly the 47 libraries common to that guest’s observed installation. Each cold transfer and each incremental transfer matched the signed receipt exactly. Metadata response bodies added 39,185 bytes on ARM64 and 39,136 bytes on x86-64 in each measurement. HTTP headers and transport overhead are excluded. Disk usage is the allocated block count reported by GNU du for these store paths on the private NixOS filesystems. [Measured bytes](evidence/private-size-measurements.json)

A GitHub artifact download stages the **whole** ZIP. An HTTP Nix cache can serve just the missing paths. Package size, cold download, incremental download, filesystem allocation and GitHub ZIP size are different quantities. The observed 2.1 GB download had no surviving install command or log. These pilot figures cannot identify what the earlier installation fetched.

## Installation, update and rollback checks

Both NixOS jobs passed on the exact signed artifacts. An ordinary user installed OMP 19.3.0 in a fresh profile, updated a separate profile from the genuine NixOS-cached OMP 19.2.1, rolled it back to 19.2.1 and reapplied 19.3.0. Repeating setup kept the same active generation. A missing cache, an incorrect signer, an incorrect receipt and a content mismatch each failed closed. The previous profile remained usable, and disposable provider settings retained their original bytes. An explicit existing installation and one discovered on PATH both took precedence. The Guest case created no managed profile. [Two-architecture verification run](https://github.com/mattatgit/Centaur/actions/runs/46395890174) · [Per-architecture evidence](evidence/nixos-ci.json)

The final CI guests used a disk-backed initial store and restored the old version's original NixOS cache signatures before testing. Earlier CI attempts exposed test-machine limits while rehashing the larger previous distribution, including a shared filesystem's open-file limit, insufficient image storage and a read-only metadata mount. The corrections were confined to the verification environment. Both native package archives and receipt hashes stayed fixed. The x86-64 CI guest used hardware acceleration and the ARM64 CI guest used software emulation. The independent private ARM64 guest used hardware virtualisation.

## Host experience and distribution

The proposed **Set up the agent on this device** action belongs in the Host's model settings and first-request flow. A Guest uses the Host's runtime. The discovery order is an explicit executable, existing OMP on the command path, then the active managed generation. A broken explicit choice remains visible to its owner. The helper creates a separate managed profile and performs its version smoke check with an empty temporary home. It uses literal store paths, zero local or remote builders and a verified single copy source. Nix can fail a download without having a source recipe to compile. [Setup flow and error states](SETUP-FLOW.md) · [Experimental installer](runtime.py)

An administrator pre-enrolled the pilot key only in each disposable test machine. The installer ran as a regular user. GitHub retains these pilot archives until 28 February 2027. A product implementation requires a durable cache trusted by the supported Host configurations, a reviewed signed release manifest, retained prior generations and an explicit activation policy during active edits or sign-in. Keep production signing keys outside the pilot. GitHub's read-only distribution path and per-build keys demonstrate artifact integrity without changing either public application feed.

## Collaboration

Two independent NixOS machines took turns as Host. In each direction the Guest had no usable OMP, joined through the production invitation flow and requested an edit. The Host's real OMP received a controlled invalid edit, corrected it and committed one 612-pixel revision. Both machines saw the same source, conversation IDs and correction request. Guest Stop on a subsequent in-flight Host request produced one shared cancellation and no further revision. Only the Host reached the test provider. The test used the normal certificate-pinned LAN protocol through loopback forwards between the two guests. [Cross-architecture results](evidence/cross-architecture.json) · [Peer exercise](cross-peer.py)

## Settings, accounts and real-model tests

Both signed runtimes returned 101 login-method IDs in disposable account directories. Each included a method used by each of the five Centaur Settings families. Both listed and selected the private provider's model, reported the selected model, and serviced the account-list request. The two private NixOS machines independently reached the real model with a valid disposable API key and received HTTP 401 with an invalid key. These results cover discovery and private API-key connectivity. Commercial subscription login, token refresh, quota, logout of a populated account and entitlement still require an authorised disposable provider account. The pilot did not access the owner's sign-in or token store. [Signed-package Settings results](evidence/login-catalog.json)

The private real-model comparison used the same publisher-supplied Qwen3‑VL‑8B‑Instruct Q4_K_M weights and Q8 visual projector on one Mac. The two NixOS machines ran the signed Linux client sequentially. ARM64 was hardware-virtualised and x86‑64 was emulated. Each request started with a fresh private copy of Inkpad revision five (600 × 842, SHA‑256 `44ee77597c39eb2634478d7d5c4dddfc32fb76e91c562b097b2d74ec00e3f96d`). The private model and guest used loopback connections. The production Centaur bridge, coordinator, validator, deadlines and recovery budget handled the requests. Only outcome data is in the evidence. [Pinned model release](https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct-GGUF/tree/f982a07559d4a2f6c8744d840bf6fccab30eea96)

| Task on the exact Inkpad copy | ARM64 | x86-64 |
|---|---|---|
| Answer the default-width question | 180-second deadline, source preserved | 180-second deadline, source preserved |
| Change only width from 600 to 612 with an ordinary request | Three missing edit anchors, source preserved | Three missing edit anchors, source preserved |
| Identify a red attachment in the Inkpad conversation | 180-second deadline, source preserved | 180-second deadline, source preserved |
| Stop during observed real-model activity | Settled in 9 ms, source preserved | Settled in 91 ms, source preserved |
| Deliberately wrong digest, then a valid edit supplied by the controlled provider | One corrected revision, exact width 612 | One corrected revision, exact width 612 |

Both signed OMP executables identified the same red image in direct real-model requests. The Centaur Settings/OMP transport tests also delivered a credentialed image and a structured reply on both architectures with general tools disabled. The full Inkpad image request timed out on both. That difference places the open question in the full request path and model workload. The evidence leaves the individual contribution of OMP, the model and Centaur unresolved. The failed width requests reached Centaur's validator with text anchors absent from the editor and exhausted the bounded correction budget. Every rejected or cancelled request left the saved editor byte-identical. A further width request spelling out the patch format exhausted the same correction budget on each architecture. [Private model results](evidence/inkpad-live.json)

## Integration gates

1. Keep the signed pair and the exact content receipts available together for independent review. The experiment uses separate pilot signing keys. Both application update manifests still advertise the previously accepted `96859e9` build. [Production manifest fingerprints](evidence/application-feeds.json)
2. Test authorised disposable provider accounts on the exact packages. Exercise sign-in, model selection, inference with a real photo, a precise Inkpad edit, refresh and logout for each account type Centaur intends to support. Preserve existing supported subscription access.
3. Choose a durable trusted cache, define how Hosts discover a reviewed offer, and retain a verified rollback generation. The architecture can adopt this packaging independently of the local model's response quality once the account tests establish the user's actual workflow.
4. Submit the setup flow and distribution policy for separate production approval. The pilot branch contains the installer experiment, evidence and two isolated test workflows. Centaur's product code and release workflows are outside the diff.
