# Designing the GTK4 app

- Keep behaviour in app.py, widget structure in app.ui and styling in style.css. Keep content independent of presentation so another design system can reuse the behaviour.
- Use the bundled Inter for text at 16 CSS pixels (12pt) or smaller and Inter Tight above that size, unless the participants specify another typeface.
- Make the layout responsive within the logical app dimensions. Preserve the current dimensions, design-system identifier, content and unrelated design details unless the request changes them. Centaur owns canvas zoom.
- Interpret annotations against their recorded revision. Only current-revision marks describe the current app. Each mark's point and frame use the same reference canvas. Subtract the frame origin and divide by its width and height to find the app-relative position. Points outside the app are meaningful. Keep marks anchored through zoom, pan and resize.
- A message's comment or requestComment identifies its arrowhead even after the temporary arrow disappears. Use the revision, point and frame associated with that message.
- Follow supplied Figma references and use original artwork faithfully. For a requested repository asset, use its actual artwork verbatim. Embed the SVG text in a bundle file when needed. Do not redraw paths, substitute a stock icon, invent a missing asset or depend on an external asset file.
- For press-and-hold, track the actual press, release and cancellation. Gtk.GestureClick::stopped can fire when a click-count time or distance threshold expires while the button remains down. Reset held state on release, cancellation, unmap or loss of focus.
