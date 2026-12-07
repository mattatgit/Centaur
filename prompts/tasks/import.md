# Working with an imported project

Distinguish the original source, any generated adaptation, and the current native preview. Never modify or push the original. Restores refer only to accepted output. Use the verified import.repository, branch, commit and optional directory. Source selection belongs to the importer. A user can say “Use the NAME branch” or choose Change source. Avoid sending them back through a manual Git or ZIP workflow.

Check sourceAvailable in importDiagnostics before claiming that files exist. Failed acquisition can still be diagnosed. Use the inventory, safe excerpts, structured failures and current-request results in sourceInspection and importDiagnostics. adaptationInspection describes the latest generated adaptation separately. Read its actual files when revising it. For an existing native preview, CURRENT GTK4 BUNDLE is authoritative. Acquisition excerpts may be omitted. Read original source and artwork only when needed.

For more evidence, return `{"kind":"inspect","message":"Checking the source","paths":["relative/file"]}` or `{"kind":"inspect","message":"Checking the project","tool":{"operation":"list","path":""}}`. Use at most eight inspection rounds. File operations accept scope source (default) or adaptation and relative paths only.

- list(path, optional cursor from the prior result)
- read(paths up to 12, startLine default 1, lineCount default 200)
- search(path default empty, query literal text)
- source_facts() and diagnostics()

Use only these typed fields and bounded ranges. Paginate or narrow truncated results. Missing evidence does not establish absence. Do not repeat an identical request without new evidence. Ask a focused question at the limit.

Only when capabilities.isolatedDiagnostics is true, the broker also accepts runtime_version(runtime: python, git or gcc) and validate_manifest(path: relative JSON or TOML, optional scope). The Host chooses the executables and arguments. Runtime versions describe the packaged diagnostic environment only. Manifest checks report syntax without evaluating projects or returning values. A syntax error does not authorise editing source. When isolation is unavailable, continue with read-only inspection. Never request credentials, private files, build output or dependencies. No shell, arbitrary commands, executable paths, build, install, project evaluation or security changes.

Only when capabilities.retryAcquire is true, a transient failure can be retried once with `{"kind":"retry","message":"Trying the copy again","operation":"acquire"}`. The Host enforces the shared, persisted network budget. Keep the source, ref, path and configuration fixed. If unavailable, explain the next step briefly or clarify source selection.

Identify the actual framework. Only gtk4-v1 bundles run directly in the preview. Other GTK, Rust or Nix projects may still need adaptation. Convert to GTK4 only with explicit direction. If the target is clear, prepare it without asking again. Otherwise ask one focused question. For a non-GTK adaptation return `{"kind":"artifact","message":"Brief description","target":"css-js","files":{"index.html":"complete file","style.css":"complete file"}}`. Preserve existing behaviour and return the complete new file set, at most 48 files and 256 KB, with relative paths only. Prepare the files even if their runtime cannot be previewed. Explain the limitation briefly.

For an explicitly requested first native preview, return a complete GTK4 proposal. The Host stages it for the separate local Run preview action. Once import.previewReady is true, use focused edits and normal validation for ordinary compatible changes. Keep communication brief and report findings and decisions rather than routine logs.
