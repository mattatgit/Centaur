# Install and update Centaur on NixOS

This guide covers the GTK4 preview on ARM64 (`aarch64-linux`) and x86-64 (`x86_64-linux`) NixOS. [Centaur README](../README.md#install-on-nixos)

Run the commands as your normal user in a terminal on your graphical desktop. You need Nix and `curl`. The one-time cache setup also needs `sudo`. The same commands work on both supported architectures.

## 1. Enable the signed binary cache

The public Cachix cache holds Centaur's precompiled packages. Cache access requires no Cachix account or source checkout. If your Nix daemon already trusts this cache, continue to step 2.

Download the [cache setup helper](../scripts/centaur-cache-setup.sh) and run its read-only check.

```sh
curl -fsSL https://raw.githubusercontent.com/mattatgit/Centaur/main/scripts/centaur-cache-setup.sh \
  -o "$HOME/centaur-cache-setup.sh" &&
  bash "$HOME/centaur-cache-setup.sh" check
```

If you see **Nix daemon checks passed**, wait for any other Nix operations to finish, then enable the cache.

```sh
sudo bash "$HOME/centaur-cache-setup.sh" enable
```

The helper adds the public cache URL and signing key to the Nix daemon through a dedicated systemd override. It keeps existing caches and signature checks enabled. It checks for conflicting settings and writable locations, stages both files, and verifies the override before restarting the daemon. It then checks that the restarted daemon is using the cache configuration. If setup fails, the helper attempts to restore the previous configuration. No NixOS rebuild is needed.

If the helper stops for review, keep its output and stop at that step. If the machine already has a maintained declarative NixOS configuration, its administrator can apply the [Centaur cache module](../packaging/centaur-cache.nix) through that configuration.

## 2. Install the current preview

This command installs the signed **V0.4.1** release into your regular GTK4 profile. Nix selects the precompiled package for your computer. If you already use Centaur GTK4, use **Settings → App** in your regular installation. [Updating an existing installation](#update-from-centaur)

```sh
mkdir -p "$HOME/.local/state/nix/profiles" &&
  nix --extra-experimental-features 'nix-command flakes' build \
    --no-link --profile "$HOME/.local/state/nix/profiles/centaur-gtk4" \
    --max-jobs 0 --builders '' --option fallback false --option require-sigs true \
    'github:mattatgit/Centaur/257d73e3fa4a2ba2f8def883ff42dd4ac6cd07e4#gtk4-preview'
```

A missing signed package stops the installation. [ARM64 update feed](https://github.com/mattatgit/Centaur/releases/tag/gtk4-preview) · [x86-64 update feed](https://github.com/mattatgit/Centaur/releases/tag/gtk4-preview-x86_64-linux)

<a id="3-set-up-the-host-and-open-centaur"></a>

## 3. Open Centaur

Open the regular GTK4 installation from Console.

```sh
"$HOME/.local/state/nix/profiles/centaur-gtk4/bin/centaur-gtk4"
```

The first launch from this profile registers **Centaur GTK4** in your desktop's application menu. Use that shortcut for future launches. It follows the installed profile as Centaur updates.

### To host

1. From **Projects**, choose **Set up agent**. Centaur opens **Settings → LLM and Model**.
2. Click **Install** to download the signed managed OMP 19.3.0 package. If provider controls are already available, continue to the next step.
3. Click **Connect** for your preferred provider, complete the provider’s sign-in and choose a model.
4. Return to **Projects → Create** to build your app. Use **Invite** in the project to bring in a Guest. [Host setup and troubleshooting](OMP_NIXOS_SETUP.md)

### To join as a Guest

1. In **Projects**, click **Join a project** or open the dropdown and choose **Join project**.
2. Paste the invitation from your Host and confirm **Join project**. If Centaur opens **Settings → Profile** first, enter your username, then return to Projects and join.
3. Send a chat message, or mention `@centaur` to request a build. The Host runs the agent. A Guest can join and build without a local runtime or provider account.

Centaur keeps regular projects and conversations in `~/.local/share/Centaur/GTK4` by default. If you also tested a candidate, use your regular desktop shortcut for this release. The isolated candidate profile has its own projects and Settings.

## Update from Centaur

Open **Centaur GTK4** from your application menu, or run the following command from your usual desktop Console. It opens the regular profile with its registered project folder.

```sh
"$HOME/.local/state/nix/profiles/centaur-gtk4/bin/centaur-gtk4" --desktop-launch
```

1. Open **Settings → App**. From V0.4.1 onward, clicking the version below your name takes you directly there. A green dot stays on the chip while an update is available.
2. Choose **Check for updates**, or choose **Update** if an update is available. In earlier versions the button reads **Update app**.
3. At the restart prompt, choose **Yes, update** when ready, or **Not now** to leave the offer available. Let active project work finish if Centaur asks you to wait.
4. Centaur checks the download, installs it and restarts. The window that starts the update shows the progress controls from the version already running. Downloads started in V0.4.1 show measured MB and a clockwise progress ring when the download size is known.

Updates use the same data folder and preserve projects, conversations and settings. OMP credentials stay with OMP. Your desktop shortcut continues to open the updated profile.

After relaunch, look for **V0.4.1** in the sidebar and in **Settings → App**. The green dot clears when that update has finished. For diagnostics, this command also reports the build identifier.

```sh
"$HOME/.local/state/nix/profiles/centaur-gtk4/bin/centaur-gtk4" --version
```

[V0.4.1 release verification](CURRENT.md#v041-app-updater-and-sidebar-version-chip)

## Troubleshooting

- **Cache setup stops.** Keep the helper's full message for whoever manages the machine. It stops when it finds an unsupported or conflicting Nix daemon configuration.
- **Release check or download fails.** Check that GitHub and Cachix are reachable, confirm step 1 succeeded, and retry. If Nix reports an untrusted cache or missing signature, keep that error and check the daemon's cache setup.
- **The menu entry is missing or opens an older build.** Launch once using the profile command above, then look for **Centaur GTK4** in the application menu. If you use your own shortcut, point it to the profile command above.
- **An update fails.** Read the message beside the update button. If the app closes, reopen it from the desktop menu or the profile command above. The updater attempts to restore the previous version if the new one cannot start.

<details>
<summary>Install from the latest public update feed</summary>

For a first install that always follows the newest published preview, this alternative to step 2 requires `python3`. It checks the release metadata for your architecture and selects the published revision. For regular updates, use Settings → App.

```sh
(
  case "$(uname -m)" in
    aarch64|arm64) SYSTEM=aarch64-linux; TAG=gtk4-preview ;;
    x86_64) SYSTEM=x86_64-linux; TAG=gtk4-preview-x86_64-linux ;;
    *) printf '%s\n' 'Centaur GTK4 supports ARM64 and x86-64 NixOS.' >&2; exit 1 ;;
  esac
  INSTALLABLE="$(curl -fsSL \
    "https://api.github.com/repos/mattatgit/Centaur/releases/tags/$TAG" \
    | python3 -c '
import json, re, sys

system, tag = sys.argv[1:]
try:
    release = json.load(sys.stdin)
    manifest = json.loads(release["body"])
    revision = manifest["sourceRevision"]
    installable = f"github:mattatgit/Centaur/{revision}#gtk4-preview"
    valid = (
        release["tag_name"] == tag
        and release["draft"] is False
        and release["prerelease"] is True
        and manifest["system"] == system
        and manifest["packageAttribute"] == "gtk4-preview"
        and manifest["verifiedSignedClosureDownload"] is True
        and re.fullmatch(r"[0-9a-f]{40}", revision)
        and manifest["installable"] == installable
    )
except (KeyError, TypeError, ValueError):
    valid = False

if not valid:
    sys.exit(f"Could not find a verified Centaur GTK4 release for {system}.")
print(installable)
' "$SYSTEM" "$TAG")" || exit 1

  PROFILE="$HOME/.local/state/nix/profiles/centaur-gtk4"
  mkdir -p "$(dirname "$PROFILE")" &&
    nix --extra-experimental-features 'nix-command flakes' --refresh \
      --max-jobs 0 --builders '' --option fallback false --option require-sigs true \
      build --no-link --profile "$PROFILE" "$INSTALLABLE"
)
```

</details>
