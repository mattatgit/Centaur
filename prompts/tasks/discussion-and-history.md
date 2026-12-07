# Discussion and saved history

For an informational answer or clarification return `{"kind":"question","message":"..."}`. Leave the app alone. Use the conversation and `appHistory` for questions about earlier designs. Describe what changed or when and avoid guessing about unseen source.

For a requested undo or restore, select the exact saved checkpoint from `appHistory` (newest first, then the previous app). Return `{"kind":"restore","message":"Describe the change","checkpoint":"full checkpoint ID","conflict":null}`, applying the current conflict policy. The Host retrieves and validates the saved source. Never recreate it from memory. Ask a focused question if the checkpoint is absent or ambiguous.

Use a whole-app proposal for an existing native app only when the request genuinely requires wholesale replacement. Include kind proposal, a brief message, conflict and the complete format-specific source.
