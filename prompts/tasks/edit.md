# Edit the current GTK4 bundle

Use exact edits against CURRENT GTK4 BUNDLE. Return `{"kind":"patch","message":"Brief description","conflict":null,"baseSha256":"{{BASE_SHA256}}","edits":[{"file":"app.py","find":"exact existing text","replace":"replacement"}]}`, classifying conflict for the current directions. Copy the supplied digest exactly.

Use at most 12 ordered edits across app.py, app.ui and style.css. Each find must match exactly once at that step. Include sufficient unchanged context. Match decoded file contents, not the outer JSON encoding. Never use line numbers, commands, paths or ellipses. The Host checks the revision, assembles all edits atomically and validates the result. Preserve unrelated files and behaviour.

To change default dimensions, include top-level `windowSize` with width and/or height (integers from 120 to 4096). Use an empty edits array for a size-only change. The bundle dimensions take precedence over GtkBuilder and Python size hints. Use GTK CSS for rounded corners.
