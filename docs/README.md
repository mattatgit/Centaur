# Centaur project documentation

Centaur is a native workshop for building apps together through conversation and a shared canvas. These documents separate product intent, architectural choices and implementation evidence so people and coding agents can work from the same project understanding.

## Reading order

| Document | Purpose |
| --- | --- |
| [Product vision](VISION.md) | People, purpose and product principles. |
| [Requirements](REQUIREMENTS.md) | Required outcomes and their implementation status. |
| [Decisions and open questions](DECISIONS.md) | Agreed direction, recorded choices, proposals and unresolved issues. |
| [Architecture](ARCHITECTURE.md) | Runtime boundaries, collaboration, deployment and assets. |
| [Agent prompt architecture](AGENT_PROMPTS.md) | Packaged instructions, task selection, reproducible checks and Phase 1 evidence. |
| [Import diagnostic agent review](IMPORT_DIAGNOSTICS.md) | Current OMP/import capabilities, proposed broker, isolation gates and incremental delivery. |
| [Design systems](DESIGN_SYSTEMS.md) | The three layers, separation from app logic and proposed experiment. |
| [Centaur UI V2](GTK4_V2_UI.md) | Current native interface, original artwork, automatic Settings persistence and verification boundary. |
| [Current state](CURRENT.md) | Implemented behaviour, historical validation and next evidence needed. |
| [Development conventions](DEVELOPMENT.md) | How to make, validate and document changes. |

Before implementing a feature, read its requirements and decisions, then inspect the relevant source and current-state entry. Resolve discrepancies explicitly; an implementation detail does not by itself establish a permanent product decision.

## Status language

- **Agreed** means established direction in the owner's handover or explicitly recorded as agreed in existing project documentation. The decision register distinguishes those sources.
- **Proposed** means an option or experiment for evaluation. It does not establish a required implementation or delivery order.
- **Open** means a decision or technical solution is still needed.
- **Implemented** describes the inspected source. **Planned** describes an agreed outcome that has not shipped. Validation claims must identify their revision and environment.

The source snapshot used for this review is `f2f72577b90edf23c8266b15a1a07905e017c066` on `codex/native-prototype`, declaring v0.3.0. The handover's verified v0.2.0 build, `09c573d4feddca55ca49d7641748fff78ffaa775`, remains an earlier baseline. Current evidence belongs in [Current state](CURRENT.md); it should advance as development proceeds.

## Installation and updates

The supported GTK4 preview runs on ARM64 and x86-64 NixOS. Hosts can set up the agent inside Centaur. Guests join by invitation. [Quick start](../README.md#install-on-nixos)

- [Install and update Centaur on NixOS](NIXOS_INSTALL.md)
- [Set up the Centaur agent on NixOS](OMP_NIXOS_SETUP.md)

## Operational guides

- [Qt prototype binary distribution](BINARY_DISTRIBUTION.md)
- [Collaboration over LAN and Iroh](LAN_COLLABORATION.md)
- [Historical MacBook Air testing](TESTING_ON_NIXOS.md)
- [Landline native embedding experiment](LANDLINE_EMBEDDING_TEST.md)
- [GTK4 migration and Casilda experiment](GTK4_MIGRATION.md)
- [GTK4 development project format and service boundary](GTK4_PROJECT_FORMAT.md)
- [Dialogue asset provenance](https://github.com/mattatgit/Centaur/blob/f2f72577b90edf23c8266b15a1a07905e017c066/assets/dialogue/README.md)
- [Inter font provenance](https://github.com/mattatgit/Centaur/blob/f2f72577b90edf23c8266b15a1a07905e017c066/assets/fonts/inter/README.md)

## Documentation maintenance

This repository is the persistent project record. Record new decisions with their rationale and consequences; update requirements, architecture and current-state evidence when a change affects them. Keep experimental ideas labelled Proposed until the owner accepts them. Retain useful historical evidence with its date and revision rather than presenting it as a fresh verification.
