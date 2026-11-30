# Host runtime distribution proposal

**Proposed decision.** Distribute a separate, versioned OMP download through Centaur’s existing public Cachix cache once first-time Host acceptance passes. The client can use the normal Centaur installation guide today. Guests skip agent installation. The pilot archive is available for engineering verification; the proposed public Host installer is pending publication.

## What would ship

Promote the exact upstream OMP 19.3.0 binaries accepted at `7a7ace318e9ba3a1ed2c5ddbc96edb93e09be037`. A rebuild of the same source can produce different bytes at the same Nix store path. Import the two accepted archives and compare every path, its NAR SHA-256, its size and its immediate references before signing for distribution. The ARM64 and x86-64 receipts each contain 49 paths. [Pilot receipts, archive hashes, public keys and executable hashes](../pins.json) · [Provenance, licences and measured sizes](../REPORT.md)

| Measured transfer in the accepted pilot | ARM64 NixOS | x86-64 NixOS |
|---|---:|---:|
| From an empty store | 209.6 MiB | 216.9 MiB |
| With the 47 common components already installed | 175.9 MiB | 181.1 MiB |
| Extra disk space on the tested systems | 360.2 MiB | 376.2 MiB |

These are package transfers. A client’s existing Nix store determines its download. The first-time profile also needs an authorised provider connection.

## Release procedure proposed for Build

1. Keep the OMP release separate from both GTK4 updater tags. Review one manifest for both architectures. Include distribution revision, upstream source and input lock, archive and receipt SHA-256, store roots, full inventories, executable hashes, signer and cache URL. Attach the exact upstream MIT licence, third-party notices, dependency licence index and corresponding source references. Include the previous approved manifest and its digest in an update.
2. A read-only job verifies both original archives, the independently pinned receipts and every pilot signature. Import into isolated stores, rehash all contents and compare the unwrapped executables. Query the destination for **all** paths. Existing names are reusable only if their contents match. A collision stops promotion for both architectures. The preflight on 30 November found 47 matching paths and two missing paths on each. [Cache preflight](cache-preflight.json)
3. After approval, a protected publishing job uploads the verified contents and signs them using Centaur’s existing Cachix trust configuration. Follow the existing binary-cache release process, adding the receipt comparison before accepting a cache hit. Restrict publishing credentials to that job. Keep the pilot signing keys out of client configuration. Sign the versioned manifest with a verifiable release identity, for example by publishing it as a signed Nix store object whose exact root is recorded in the immutable GitHub release. Preserve an independent copy of both original archives, manifests, notices and installer asset beyond GitHub Actions artifact expiry.
4. Give each version and architecture its own indefinite Cachix pin. Pin the manifest and keep the previous approved roots pinned for rollback. Check that each pin resolves to the reviewed path and protects the complete closure. Check the available cache quota before promotion. Schedule recurring read-only retrieval of both pinned closures and a restore drill from the backup. [Cachix pins and dependency closures](https://docs.cachix.org/pins)
5. From fresh ARM64 and x86-64 NixOS test installations with ordinary-user permissions and the documented cache trust configuration, run the proposed public command. Verify the public signatures and full content hashes, installer checksum and discovery by the released Centaur. Exercise first provider sign-in, re-run setup, an interrupted download, an unavailable cache and rollback to the recorded previous generation. A cached local installation alone cannot prove public availability. Compare the two GTK4 release manifests with their pre-promotion digests.
6. Publish the versioned installer asset and matched receipts with immutable release protection. Verify the actual anonymous HTTPS download of that asset from both machines. Apply the reviewed three-guide update only after these public tests pass. Avoid advertising one architecture before the other has passed. If publication fails partway, keep the existing guide and active runtime version in use.

## Client installation and rollback

The proposed guide gives Guests a skip path and Hosts one copy-and-paste installation block after the existing cache setup. It downloads a checksum-pinned shell script. The script detects the architecture, requires the specified cache signer, verifies the inventory against the accepted receipt and checks the installed contents and version. It uses store paths and disables local builds, remote builders and fallback. A separate Nix profile at `~/.local/state/nix/profiles/centaur-omp` and the stable `~/.local/bin/omp` link allow the released desktop app to discover the runtime. The setup respects an explicit or existing external executable. OMP continues to own provider credentials. [Proposed guide changes](install-guides.patch) · [Installer generator](render-installer.py)

Updates carry another reviewed immutable manifest and use the same verified installer while the agent is idle. The stable link follows the active managed generation. For rollback, use the generation number recorded at activation, verify the old root and NAR hash against the previous approved receipt and switch the dedicated profile back. The experimental helper checks these values. The accepted pilot demonstrated update from 19.2.1, rollback to that same 19.2.1 and reactivation of 19.3.0 on both architectures. A first-ever installation has no previous managed generation. Leave existing external runtimes and provider configuration in place. [Rollback implementation](../runtime.py) · [Two-architecture rollback evidence](../evidence/nixos-ci.json)

The future Host-only Settings action can invoke the same verified installer. The console instructions work independently of that UI. A provider sign-in associated with runtime installation needs separate user interaction.
