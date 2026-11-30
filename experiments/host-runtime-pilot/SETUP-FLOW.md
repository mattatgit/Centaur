# Proposed Host setup in Centaur

A Host who opens Settings → LLM and Model, or submits a first agent request, needs an agent runtime. A Guest can join, chat and send agent requests using the Host’s runtime. Determine the role from the active project's collaboration state each time the user moves between projects.

| What Centaur finds | What the user sees | Action |
|---|---|---|
| Guest project | The existing Host model badge and connection state | Continue via the Host. Skip local discovery, cache access and installation. |
| Explicitly configured executable | Existing provider and model controls | Keep that executable first. If it is unavailable or incompatible, explain how to repair the selected installation. |
| Compatible OMP on the Host’s command path | Existing provider and model controls | Use it and keep its account directory and settings. |
| Previously installed managed runtime | Existing provider and model controls | Use the active verified generation. Offer a tested runtime update separately. |
| New Host with no runtime | **Set up the agent on this device** with the additional download estimate and **Set up agent** / **Later** | Download only on the Host’s explicit action. Keep any draft and attachments. |
| Verified download complete | **Agent ready** and the existing **Connect** or model-selection controls | Recheck discovery, then use the current OMP configuration. Leave sending a waiting draft to the user. |
| Missing cache, untrusted package or interrupted transfer | **Couldn’t install the agent** with **Retry** and **Close** | Retain the prior runtime and draft. Retry the cache transfer. |

The pilot implements discovery and installation as an isolated helper. For product integration, the Host would resolve the managed executable after its present override and PATH lookup, and report that same executable to the existing Settings client. A compatible existing installation always wins. A first launch of an external OMP should use a bounded version/Settings compatibility check, with useful feedback for an old or broken installation.

Run the download outside the GTK main loop. Show bytes received once known. Classify an unreachable cache, insufficient space, an incompatible architecture, a content mismatch and an unavailable preconfigured trust key separately. Discovery and setup should be Host-local. Background reconnection, app updates and ordinary Guest opening must never initiate runtime installation. Serialize profile activation with other runtime operations and wait for active agent and sign-in requests to finish before switching generations.

Use a Centaur-specific runtime profile, separate from Centaur’s application profile and the user’s normal Nix profile. Pin the reviewed full closure and trusted key before fetching anything. Verify the entire closure before switching the profile. An exact path containing different bytes should leave the current generation active and prompt repair. Keep the previous generation reachable for rollback. Centaur needs no access to the contents of OMP’s credential store.

In the disposable machines an administrator enrolls the pilot public key in advance. A future production offer needs a distribution key already trusted by the target Nix daemon, or a documented one-time administrator setup. The proposed button must never grant Nix trust or change system configuration. The pilot's GitHub build archives have limited retention. Persistent hosting and a separately approved manifest are required before a stable in-app offer.
