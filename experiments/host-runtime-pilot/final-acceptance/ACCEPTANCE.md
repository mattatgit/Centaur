# Host runtime final acceptance checkpoint

**1 December 2026, ARM64 retest.** The disposable machine restarted and the installed executable SHA-256 matched the accepted receipt. In a fresh upstream login, the actual OpenAI authorization request identified its originator as OMP and supplied the exact client ID defined by OpenAI's Codex client. The request omitted both the third-party host identifier and the ChatGPT plan-usage scope. The test closed the login before account entry or callback delivery. This verifies the requested client identity. It leaves the provider's support for OMP using that identity, the work account's entitlement and all authenticated tests open. Resume with provider confirmation covering this route or a supported OMP sign-in that grants access to the intended application. [OpenAI Codex client identity](https://github.com/openai/codex/blob/b0b5cfcab87f5ad0c8a44072a1268ae76de9b996/codex-rs/login/src/auth/manager.rs#L1897) · [OpenAI third-party registration](https://developers.openai.com/siwc/token-sharing-open-source/sign-in)

**30 November 2026. The installation checks passed in staging on both architectures. Work-account acceptance is open.** Use the current published Centaur guides for client installations until Architecture approves distribution and the public command passes from both machines.

## First-time installation

Two new disposable NixOS machines ran the exact, independently pinned OMP 19.3.0 packages. The ARM64 guest used hardware virtualisation and the x86-64 guest used emulation. On each, an ordinary desktop user with the test cache key enrolled ran the shell block extracted from the proposed OMP guide. A private HTTPS server served the installer and a pilot cache supplied the signed package. The staging substitution changes the URL, expected installer checksum, cache and signer. The production variant also ran and stopped at the missing public package. The authenticated account was unnecessary for these tests. [Per-machine observations](results.json) · [Reproducible guide test](check-install.py)

| Check | ARM64 | x86-64 |
|---|---|---|
| Install verified OMP without compilation and discover it at the released app’s search path | Pass | Pass |
| Repeat setup with the same active generation | Pass | Pass |
| Keep a configured executable, an external executable and an existing broken shortcut | Pass | Pass |
| Refuse a modified installer or missing public cache offer before activation | Pass | Pass |
| Open the signed package’s first-use provider picker and reach its OpenAI browser handoff | Pass | Pass |
| Real work-account inference and account lifecycle | Pending | Pending |

The public Cachix metadata matched 47 of 49 reviewed store paths on each architecture. OMP and its native component returned HTTP 404 on both. The signed GTK4 application manifests on GitHub still match the pilot’s saved release IDs, revisions and SHA-256 digests. [Public cache observation](cache-preflight.json) · [Application manifest digests](../evidence/application-feeds.json)

## First sign-in finding

On a new empty profile, released Centaur starts OMP in Settings mode to list providers. Both signed Linux packages exited with status 1 and reported “No default model selected” before replying. The existing Mac OMP 18.12.3 executable gave the same result. This isolates a first-use startup dependency shared by the reference and the new packages. The earlier pilot had configured a test model before exercising Settings. The Mac comparison used the existing executable in a fresh home. It provides a cross-version check with a different OS, not a matched Linux performance comparison. [Settings startup](../../../gtk4/embedding/omp_settings.py) · [Reference and Linux observations](results.json)

The upstream `omp login` command opens the provider picker in an empty home on both signed packages. Selecting ChatGPT starts the browser handoff. The guide draft uses this first-time command. An already connected Host can retain its installation and use Refresh in Centaur. An invited Guest can use Join and skip the runtime. [Proposed README and guides](install-guides.patch)

## Provider acceptance and restrictions

Matt authorised a work account and personal sign-in. He was using Remote and could not see the Mac’s provider prompt. The ARM64 test login was closed before authentication. No work-account tokens were supplied or copied. The authorised comparison still requires fresh sign-in, model selection, a live answer, the precise Inkpad width edit, an image question, recovery, cancellation, observed account renewal and logout. Settings Refresh establishes the available model list. Proving renewal requires an actual successful provider refresh. No claims of parity for this work account, personal subscriptions, API-key accounts or other commercial providers follow from this checkpoint.

There is a concrete provider question for release review. Both exact packages generated an OpenAI HTTPS URL, identified the originator as OMP, and requested the Codex CLI sign-in flow. The sign-in request omitted the host registration and plan-usage permission in OpenAI’s published third-party integration. OpenAI lists upstream Pi as an open-source integration. The entry identifies a different repository from OMP. The provider’s actual consent screen, this account’s workspace permissions and support for this specific upstream route still need verification. A working request by itself would establish technical compatibility only. [OMP’s pinned provider definition](https://github.com/can1357/oh-my-pi/blob/828ffec8b1250c7da95df78d6ce27857ae9a8df7/packages/catalog/src/compat/rules/auth/openai-codex.kdl) · [OpenAI registration and sign-in](https://developers.openai.com/siwc/token-sharing-open-source/sign-in) · [Participating integrations](https://learn.chatgpt.com/docs/sign-in-with-chatgpt)

For the documented third-party flow, eligible plans depend on the integration and Business workspace permissions. OpenAI’s terms for ChatGPT plan usage prohibit fulfilling another user’s requests with one user’s subscription. Architecture should resolve how this applies to distinct people making shared-project requests before advertising Host subscription access to Guests. A one-person disposable workflow test cannot establish this entitlement. [OpenAI workspace and plan guidance](https://help.openai.com/en/articles/20001542-using-your-chatgpt-plan-in-other-apps-and-sites) · [Sign in with ChatGPT terms, §3.1](https://openai.com/policies/sign-in-with-chatgpt-terms/)

## Next verification

Resume with a fresh provider-owned consent screen that identifies the intended use. Use only the disposable work profile and Inkpad revision with SHA-256 `44ee77597c39eb2634478d7d5c4dddfc32fb76e91c562b097b2d74ec00e3f96d`. If the screen grants access only to another client, cancel and seek provider clarification. Run the same owner-directed tasks using the working reference and each signed package. Record the actual selected model and outcomes, including any unavailable capabilities. The prepared workflow check uses Centaur’s bridge and validates the saved app. Its controlled recovery case injects one malformed reply and then allows the real runtime to answer the correction. [Workflow checker](check-workflows.py)

The [distribution proposal](DISTRIBUTION.md) covers signing and durable retention, a content collision check, previous-generation rollback and publication of all three guides independently of the in-app setup work.
