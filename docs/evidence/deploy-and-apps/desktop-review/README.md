# Deploy and Apps desktop review

The review candidate is `0.4.0-preview+84f524c`. It follows owner acceptance of the deployment lifecycle on the ARM64 VM and physical Framework at `fa2d7ce`. [Candidate source](https://github.com/mattatgit/Centaur/commit/84f524c830763e572f8071c6b149d0b3ef9cab63) · [Candidate CI](https://github.com/mattatgit/Centaur/actions/runs/46578101419)

## Deploy and Apps

| Check | Observation |
|---|---|
| Guest request | A Guest requested both targets over Iroh while the Host had a different project open. Approval appeared automatically on the Host and both targets remained checked. Dismissing the modal preserved the current project. The request remained available from its conversation card. The release appeared after explicit Host approval. |
| Deploy targets and Apps tiles | The native GTK test moved the pointer onto the enabled target checkbox, the available release's download arrow, and the installed app icon. GTK reported hover and the before/after pixels for each control were identical. The download arrow still opened the installation prompt. |
| Confirmation modals | The install and uninstall cards use a 288-pixel minimum size, a 128-pixel illustration area and 112 × 32 buttons. The initial secondary button has no focus outline. Keyboard navigation retains visible focus. |
| Show source | The GTK menu opened the local directory containing the displayed release through the system folder handler. Temporarily withholding both matching copies of the source in the disposable profile disabled the item. |

The comparison used Figma's Deploy form and approval references and the two installation decision frames. [Deploy form](https://www.figma.com/design/9RnuP79pD007wjhTdXZ5WW/Centaur?node-id=59-1555) · [Host approval](https://www.figma.com/design/9RnuP79pD007wjhTdXZ5WW/Centaur?node-id=58-2686)

[Host approval on a different open project](approval.png) · [Install](install.png) · [Uninstall](uninstall.png)

## Standalone Inkpad

The previous launcher declared no Markdown association or file argument, and standalone windows reused the undecorated preview frame. The candidate gives standalone windows native GTK decoration. During isolated installation validation, it checks whether the application's own Open command requests Markdown files. Qualified apps appear in GNOME's **Open With** and expose **Open document…**. Opening a file from GNOME grants the selected document through the desktop portal.

The VM user's exact keyboard mapping was unavailable. The previous chooser bridge also discarded Wayland window handles containing punctuation, which Mutter can supply. The evidence does not identify which condition prevented the original VM chooser from appearing.

The desktop check started with the accepted 600 × 842 editor, then deployed the fixture's 20-pixel width change. Mutter measured the installed V2 window at 620 × 842, with shadow margins of 14 pixels on the left, 12 at the top, 14 on the right and 17 at the bottom on both ARM64 and emulated x86-64 NixOS. The test exercised Ctrl+O, Super+O, **Open document…** and opening a selected file through the registered Markdown handler. Each path loaded the named file. F1 and the GNOME **About** action opened the installed release details. The **System** tab includes the full source revision.

[Standalone Inkpad on ARM64](standalone.png) · [Standalone Inkpad on x86-64](standalone-x86.png) · [About the installed V2 release](about.png)

A separate ARM64 run kept V1 installed after the Guest chose **Not now** for V2. The Guest received the deferred receipt. GNOME launched V1 at 600 × 842 and it opened Markdown using both shortcuts and **Open With**. The verified V2 screenshot in this report reads `V2 57267f3`, matching the installed source revision `57267f310e231c29acd54bc0b826f55d0840efc8`.

## Regression evidence

The pinned package reported `84f524c` on both NixOS engineering machines. ARM64 passed all 117 Python tests. Emulated x86-64 passed 116 and skipped the ARM64-only import containment test. Both passed the GTK approval, dismissal, folder launch and hover pixel comparisons. Both also passed the native empty state, Deploy form, cancellation during preparation, **Not now** and available-tile checks.

GitHub's native ARM64 and x86-64 jobs passed on the exact candidate, including core, network, Iroh, GTK embedding, signed transfer and two-profile integration. The branch workflow completed successfully. [GitHub integration results](https://github.com/mattatgit/Centaur/actions/runs/46578101419)

## Acceptance boundary

An existing installed app retains its own runtime. Deploying and installing a new release of the disposable app exercises the revised desktop integration. The production runtime cache and publication remain subject to Architecture approval. Separate physical ARM64 hardware remains unavailable.
