# Set up the Centaur agent on NixOS

A Host runs the agent that answers questions and builds apps for the project. A Guest can install Centaur, choose **Join project** and use the Host’s agent without a local OMP installation or provider account. [Install Centaur or join a project](NIXOS_INSTALL.md)

## Install OMP on the host

1. Launch **Centaur GTK4** and choose **Set up agent** in Projects. Both the primary button and the menu item open **Settings → LLM and Model**.
2. Click **Install** in the agent row. Centaur downloads and verifies the signed OMP 19.3.0 package for your computer. If Centaur already shows provider controls, go straight to connecting your provider.
3. You can leave Settings during the download and return to see its progress. While **Cancel** is available, you can stop the download and use **Retry** later. Once installation finishes, the provider controls appear in the same section.

The managed runtime uses a dedicated Nix profile. Its download requires the same cache trust as Centaur and has local compilation disabled. [Set up the signed cache](NIXOS_INSTALL.md#1-enable-the-signed-binary-cache)

## Connect a provider and choose a model

1. In **Settings → LLM and Model**, click **Connect** beside your provider. Follow its sign-in instructions. For browser sign-in, return to Centaur when the provider confirms. If your provider asks you to paste a code, use **Enter code manually**.
2. Choose an available model in the provider’s menu. The list depends on the account and provider.
3. Return to **Projects → Create**. To check your setup, give the new project a name and ask it to build a small notes app.

OMP manages the Host’s provider credentials. Guests send requests through the Host. If your provider requires setup outside Centaur, follow its supported OMP instructions, then reopen Settings to refresh the list.

## Troubleshooting

- **The download stops.** Read the message in the agent row, address the stated issue, and choose **Retry**. For a trust error, check the Nix daemon’s Centaur cache setup. [Cache setup](NIXOS_INSTALL.md#1-enable-the-signed-binary-cache)
- **No models appear.** Confirm that browser sign-in finished for the intended account, then reopen Settings. Choose **Retry** if Centaur reports a provider read error.
- **A request fails.** Record the selected model, the outcome and timing shown in **Request details**, and whether you were the Host or Guest. A Guest also needs a connection to the Host.

## Advanced use with an existing external OMP installation

Centaur can reuse a compatible OMP already available to the desktop user. It checks an explicit `CENTAUR_AGENT` override first, then the desktop executable path and `~/.local/bin`, followed by its managed runtime. A broken explicit override needs to be corrected or removed.

For an external OMP on your shell’s path, `omp --version` reports its version. For the managed installation, you can check the dedicated executable directly:

```sh
"${XDG_STATE_HOME:-$HOME/.local/state}/nix/profiles/centaur-omp/bin/omp" --version
```

The managed package reports `omp/19.3.0`. Existing OMP accounts and model configuration stay under their original user account. [Upstream OMP](https://github.com/can1357/oh-my-pi)
