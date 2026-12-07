![Centaur](assets/branding/centaur-readme-banner.png)

# Centaur

Centaur is a native, collaborative workspace for building GTK4 applications. Each project combines a live app preview, canvas drawing and comments, a shared conversation, and Git-backed history.

Create an application, import an existing GitHub repository or local folder, and invite others to build with you. Centaur's AI agent helps investigate projects and make changes through conversation.

**Centaur is preview software.** The signed GTK4 preview for ARM64 and x86-64 NixOS is **V0.4.1**. It includes managed agent setup and an updater in Settings. The design-system library and macOS releases are planned. [Release evidence](docs/CURRENT.md#v041-app-updater-and-sidebar-version-chip)

## Install on NixOS

Run these commands from a terminal in your graphical desktop, as your normal user. You'll need Nix, `curl` and access to `sudo` for the initial cache setup.

No source checkout or Cachix account is required.

### 1. Configure the binary cache

This is a one-time setup so Nix can download Centaur's signed, precompiled packages.

```sh
curl -fsSL https://raw.githubusercontent.com/mattatgit/Centaur/main/scripts/centaur-cache-setup.sh \
  -o "$HOME/centaur-cache-setup.sh"

bash "$HOME/centaur-cache-setup.sh" check
sudo bash "$HOME/centaur-cache-setup.sh" enable
```

The check makes no changes. Enabling the cache restarts the Nix daemon but does not rebuild NixOS.

If the check rejects your system configuration, don't force it. You can instead use the [Centaur NixOS cache module](packaging/centaur-cache.nix) with your existing declarative configuration.

### 2. Install Centaur

Use the installation guide to download the signed preview to your regular Centaur profile. The same command works on both architectures. [Install the current preview](docs/NIXOS_INSTALL.md#2-install-the-current-preview)

### 3. Launch Centaur

```sh
"$HOME/.local/state/nix/profiles/centaur-gtk4/bin/centaur-gtk4"
```

After the first launch, you can open **Centaur GTK4** from your desktop application menu. Projects normally live in `~/.local/share/Centaur/GTK4`.

### 4. Host or join a project

**To host**, choose **Set up agent** in Projects. In **Settings → LLM and Model**, click **Install** to download managed OMP 19.3.0. Connect your provider, select a model, then return to **Projects → Create**. If Centaur finds a compatible OMP installation, you can go straight to provider and model selection. [Host agent setup](docs/OMP_NIXOS_SETUP.md)

**To join**, choose **Join a project** on the empty Projects screen or **Join project** in its dropdown. Paste your Host’s invitation and join. You can chat and ask the Host’s agent to build without installing OMP or connecting a provider on your computer.

## Getting started

From Projects, choose **Create**, **Import** or **Join**.

Within a project, use **Interact** to operate the running application or **Build** to draw, comment and request changes. Mention `@centaur` in chat when you want the agent to work on the application.

To collaborate across computers, use **Invite** to generate a secure, single-use invitation code.

## Updating Centaur

Click the version chip below your name to open **Settings → App**. A green dot means an update is available. Choose **Update** and confirm when you are ready to restart. On an earlier version, open **Settings → App → Update app**. [Update instructions](docs/NIXOS_INSTALL.md#update-from-centaur)

Updates download verified packages, restart Centaur and preserve your existing project data.

## Documentation

See the [project documentation](docs/README.md) for architecture and development information, or [Current state](docs/CURRENT.md) for the latest verified implementation and known limitations.
