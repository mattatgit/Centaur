# Live draft creation and the default GTK window

**Review candidate** [`7e9fcae41085778eab108955be04dedb6925adb4`](https://github.com/mattatgit/Centaur/commit/7e9fcae41085778eab108955be04dedb6925adb4), on the experimental Phase 3B.1 branch. Production remains V0.4.2.

The candidate displays a validated first screen as soon as the model supplies its interface. In a scripted three-step notebook creation, the first draft painted at 1.68 seconds on the native ARM64 runner and 4.06 seconds in the x86-64 NixOS VM. The interactive editor followed at 4.75 and 10.62 seconds respectively. The original owner session lacks the events needed to attribute its minute-long wait.

The editable window scaffold uses the amended 12/6/6 geometry. An opaque background remains the default. An app can opt into a 90% fill, and GTK’s high-contrast setting restores the solid background. The same fixture was rendered privately, embedded in Centaur, and launched independently in GNOME. [Compare the three views](evidence/live-draft-corrections/aarch64-linux/surfaces/90-three-views.png)

## The Framework writing-app session

Installer launched the experimental canvas at `d0e2c29380fb49d58adabf071696d1838aebef58`. The owner used GPT-6.2 Sol with the normal Create form. They saw approximately one minute of Thinking, then Responding. The first recognisable screen looked finished. Typing, word count and canvas placement worked. The owner did not notice a Draft preview label.

The retained Installer handback contains observations. It has no per-request routing record, tool timestamps, frame receipts or display captures for this run. The pinned launch command enabled the canvas and supplied its checker. It also retained normal OMP discovery. A successful launch with a working model did not establish the OMP protocol version.

| Question about the owner’s run | Finding |
| --- | --- |
| Which path ran? | Undetermined. The controlled path required OMP 19.3.0, a current empty GTK project, an executable checker and an eligible request. A discovered older OMP could still answer via the direct path. |
| When did the first create_app call arrive? | Unrecorded. Thinking and Responding can occur on either path. |
| When did native validation and capture run? | Unrecorded. The controlled path needed a complete initial tool payload and successful native validation before it could capture. |
| Did the Host withhold, reject or deliver an image? | Unrecorded. Delivery also required a current local viewer, a bounded image of the right size and matching project state. |
| Did GTK receive and paint any draft? | Unrecorded. An unnoticed label does not establish whether a frame was painted. |
| How long was the draft visible before the interactive preview? | Unknown. The reported minute was the wait for recognisable content. |

The old contract made the model finish all three initial source files before the Host could validate any pixels. It permitted a single complete application on the first tool call. That is a proven source of late visibility when the controlled path runs. A direct fallback, late tool call and a short-lived or missed capture remain distinct explanations for this session.

## Draft visibility correction

The controlled creation tool accepts the real GtkBuilder interface as soon as it supports a useful interaction. It supplies an editable Python entry point and empty stylesheet when omitted. The model can provide the initial typography and palette on that call, then add independent functionality with checked edits. A complete simple application can still submit after one check. There is no timer holding a draft onscreen.

Ordinary local GTK creation now records routing decisions and elapsed milestones. The Host writes to its private profile under `diagnostics/creations`. The journal records a random run ID in the filename, monotonic milliseconds, stage names and draft numbers. The Host retains the latest 16 files and stops appending around 16 KiB per file. Only the local Host diagnostic reader consumes these records.

For the experimental launcher, pass `-- --last-creation` to read the latest journal without opening the app or contacting the model. The report distinguishes complete tool-call arrival, technical validation, local capture, socket delivery, GTK receipt and an after-paint callback following the matching viewport snapshot. It also records the first interactive Host frame after the accepted native child has painted. These are local GTK frame timings. They cannot measure physical display scanout or the owner’s attention. Model inspection still requires its own request-scoped grant.

## Window scaffold

Centaur materialises the versioned scaffold in editable gtk4-v1 source during first creation, ahead of validation. Both creation paths use the same resources. The saved bundle includes its own close control and CSS, which travel with the private release. The loader does not retrofit existing projects.

The default surface has a 12-logical-pixel radius. A native, keyboard-accessible GTK close button sits 6 pixels inside the top and right edges and has a 6-pixel backing radius. A leading title shares its row with the control. Other layouts reserve space above the content. The close control sits inside the existing content surface. The app author can change the saved source or select an intentional custom window treatment at creation. Standalone GTK supplies its native decorations and application lifecycle. An embedded close leaves the editor open with a Reopen preview action.

Private X11 capture preserves the window’s alpha when available. The draft picture uses the embedded compositor’s silhouette shadow settings, with a 6-pixel blur, a 2-pixel vertical offset and 12% black tint. Native desktop shadow appearance depends on the compositor. The accepted GTK client and independent Host validator retain their existing execution boundaries.

## Canvas and surface presentation

The light-grey dots use the same application origin, zoom, pan and spacing as the optional alignment guides. The default spacing is 8 logical points. Changing the grid spacing moves both patterns together. At very small Fit scales the renderer skips whole intersections to keep the pattern legible. The dots are a single repeated GTK drawing underneath the app. The optional guides keep their original editing overlay. The image attached to an agent request retains its clean backdrop and includes the app and its annotations.

New apps start with an opaque surface. A design can opt in by adding the `centaur-translucent` CSS class to its GtkWindow. The editable scaffold then uses a 90% background fill. Authors can set `--centaur-window-fill` to another RGBA colour, with `--centaur-window-ink` and `--centaur-window-solid` available for foreground and fallback colours. Text, controls and explicitly painted content retain their own opacity. The scaffold switches an opted-in window to its readable solid colour on a high-contrast or non-composited display.

The isolated X11 capture reads the mapped window before compositing. A 32-bit surface is converted from premultiplied BGRA into straight RGBA. A 24-bit visual has no source alpha and is encoded with a fully opaque alpha channel. The same 192 KiB PNG limit, surface bounds and separate local display apply to both. The Host forwards those checked PNG bytes to its canvas. An authorised model inspection remains a separate operation.

### Background opacity comparison

The four variants use the same app, text, controls, dimensions and desktop placement. Only the window fill changes. In the embedded view, the dots are deliberately subtle. The blue desktop makes partial opacity easier to see in the standalone comparison.

| Embedded on Centaur’s dotted canvas | Standalone on the GNOME desktop |
| --- | --- |
| ![Embedded window at opaque, 85%, 90% and 95%](evidence/live-draft-corrections/aarch64-linux/surfaces/embedded-comparison.png) | ![Standalone window at opaque, 85%, 90% and 95%](evidence/live-draft-corrections/aarch64-linux/surfaces/standalone-comparison.png) |

The table samples the empty centre of the window. Alpha runs from 0 (transparent) to 255 (opaque). The two canvas layers include the window’s shadow underneath the client, which slightly increases their effective alpha. In GNOME the desktop and window are already composited, so the last column reports the visible RGB triplet. Values are reported once when the architectures agree, or ARM64 / x86-64 if they differ.

| Window fill | Private X11 alpha | Draft layer alpha | Casilda layer alpha | GNOME pixel (RGB) |
| --- | ---: | ---: | ---: | --- |
| Opaque | 255 | 255 | 255 | 246, 245, 244 |
| 85% | 217 | 221 | 221 | 209, 218, 228 |
| 90% | 230 | 233 | 233 | 222, 227, 233 |
| 95% | 243 | 244 | 244 | 234, 236, 238 |
| High contrast (90% requested) | 255 | 255 | 255 | 246, 245, 244 |

The raw private PNGs retain fully opaque pixels in the text and close backing. At 75% and 125% zoom, including a 42-pixel pan, the measured dot centres coincide with the optional grid intersections. Sampling 625 pixels inside each background verifies that the window composites over the dots. The opaque design masks them completely. The high-contrast run requests the same 90% fill, enables GTK’s high-contrast preference, and renders a solid background across all three routes. The fallback for a non-compositing display follows GDK’s capability report and was not separately exercised on physical hardware.

[All three rendered views at 90%](evidence/live-draft-corrections/aarch64-linux/surfaces/90-three-views.png) · [Private RGBA image at 90%](evidence/live-draft-corrections/aarch64-linux/surfaces/90/private.png) · [Interactive preview at 90%](evidence/live-draft-corrections/aarch64-linux/surfaces/90/embedded.png) · [High-contrast fallback in GNOME](evidence/live-draft-corrections/aarch64-linux/surfaces/fallback/standalone.png) · [ARM64 pixel measurements](evidence/live-draft-corrections/aarch64-linux/surfaces/measurements.json) · [x86-64 pixel measurements](evidence/live-draft-corrections/x86_64-linux/surfaces/measurements.json)

## Changes for independent review

| Correction | Source changes |
| --- | --- |
| Creation timing and the first useful screen | [Routing and paint witnesses](https://github.com/mattatgit/Centaur/commit/a4cc8a3), [short initial interface](https://github.com/mattatgit/Centaur/commit/435cd65), [timing reader and fallback test](https://github.com/mattatgit/Centaur/commit/7df1b7c), [superseded or cleared frames](https://github.com/mattatgit/Centaur/commit/1ded6de) |
| Default window treatment | [Editable scaffold and preview shadow](https://github.com/mattatgit/Centaur/commit/e78721e), [native close and reopen checks](https://github.com/mattatgit/Centaur/commit/791fbcb), [corner, shadow and font checks](https://github.com/mattatgit/Centaur/commit/0d510fe), [heading placement](https://github.com/mattatgit/Centaur/commit/b42c67b) |
| Canvas and surface amendment | [Geometry and coordinates](https://github.com/mattatgit/Centaur/commit/e0afd77), [native opacity comparisons](https://github.com/mattatgit/Centaur/commit/73dc9f9), [contrast fallback](https://github.com/mattatgit/Centaur/commit/4f7a8c7), [dot renderer](https://github.com/mattatgit/Centaur/commit/8339e05), [clean image for model requests](https://github.com/mattatgit/Centaur/commit/7e9fcae) |

The timing experiment uses the pinned OMP protocol with a scripted local responder. The simple case creates an editable writing screen and commits once. The notebook case establishes its writing screen before two separate checked changes. Other cases exercise existing apps, project switching, reconnection, Stop before and after a draft, invalid first source and rejection during final Host validation. These checks establish when Centaur can display a frame. They cannot predict when the owner's configured provider will choose to send its first tool call.

## Architecture visual review

The screenshots show the disposable Field notes writing app. The first two canvases below use Centaur’s 75% zoom. The GNOME image includes 20 desktop pixels around the standalone window so its native shadow is visible. The private renderer’s unscaled [520 × 460 capture](evidence/live-draft-corrections/aarch64-linux/private.png) retains transparency.

| First private draft on the canvas | Accepted embedded app | Standalone desktop app |
| --- | --- | --- |
| ![Private draft on the ARM64 canvas](evidence/live-draft-corrections/aarch64-linux/draft.png) | ![Interactive embedded preview on ARM64](evidence/live-draft-corrections/aarch64-linux/embedded.png) | ![Standalone application in GNOME on ARM64](evidence/live-draft-corrections/aarch64-linux/standalone.png) |

The x86-64 run captured the same three views. Its original images are available at full resolution. [First draft](evidence/live-draft-corrections/x86_64-linux/draft.png) · [Embedded](evidence/live-draft-corrections/x86_64-linux/embedded.png) · [Standalone](evidence/live-draft-corrections/x86_64-linux/standalone.png)

The multi-step notebook example retains each genuinely changed screen from one scripted request. [First writing surface](evidence/live-draft-corrections/aarch64-linux/notebook-1.png) · [Second draft](evidence/live-draft-corrections/aarch64-linux/notebook-2.png) · [Third draft](evidence/live-draft-corrections/aarch64-linux/notebook-3.png)

The standalone test opens a private, temporary installed generation through the shipped launcher. Its app bundle has SHA-256 `b4b73f43e7fd52fb55ccd179e8236ee7c48c745ee8580c31450dd8db9661b187`. CI compares that digest against the simple app produced and committed by the ordinary creation flow. The screenshot comes from the uninstrumented bundle. A separate measurement run inspects GTK’s painted text, close-button bounds and accessible role, and observes a normal GTK close request and process exit.

On both native GNOME test desktops, a pointer present before GTK connected clicked the visible × and the standalone app exited normally. Centaur’s embedded test clicked the close control, observed the editor’s Reopen preview action and reopened the same project in a new app process. The private draft is a non-interactive picture. Its close control represents the current draft’s appearance.

## Deterministic results

Both controlled-tool and rendering jobs and both GTK4 product and service regression jobs passed at the review candidate. The release job was skipped on the experimental branch.

Each time is in milliseconds from the ordinary Host request start. A painted frame passed both the matching viewport snapshot and its GTK after-paint callback.

| System | Creation | First complete create_app call | GTK draft paints | Interactive paint | First draft to interactive |
| --- | --- | ---: | ---: | ---: | ---: |
| aarch64-linux | simple | 791 | 2063 | 3089 | 1026 |
| aarch64-linux | notebook | 521 | 1681, 2764, 3801 | 4746 | 3065 |
| x86_64-linux | simple | 2519 | 5864 | 8252 | 2388 |
| x86_64-linux | notebook | 1129 | 4061, 6304, 8553 | 10624 | 6563 |

All three renderers measured 520 × 460 logical pixels and 6-pixel top and right close-button insets. The label and editing area cleared the button. GTK reported the same resolved Inter Tight title and Inter body font files in the private X11 worker, embedded Wayland preview and standalone GNOME app. All four private corner pixels were transparent. In the native screenshots each corner retained the desktop colour through its shadow. The nine sampled draft and embedded shadow positions had zero RGB channel difference on both architectures. [ARM64 measurements](evidence/live-draft-corrections/aarch64-linux/checks.json) · [x86-64 measurements](evidence/live-draft-corrections/x86_64-linux/checks.json)

The x86-64 controlled workflows ran in NixOS under KVM. The ARM64 workflow ran the packaged programs on a native Linux CI runner. Separate disposable GNOME Wayland sessions exercised the shipped standalone launcher on both architectures. The measurements use synthetic projects and a local responder. Owner-perceived timing, the original Framework session and hands-on behaviour with the configured provider remain unverified. [Controlled-tool and rendering checks](https://github.com/mattatgit/Centaur/actions/runs/48214156924) · [GTK4 integration](https://github.com/mattatgit/Centaur/actions/runs/48214156965)
