# Release review: 0.1.0

Headless Sway / A virtual Linux workspace / Developer Tools

A local toolset for a dedicated on-demand Sway desktop on Linux. No purchase flow, accounts, hosted service or reviewer credentials. Public source distribution is separate from submitting to an app directory. This package targets repository/local Codex marketplaces and stdio MCP clients, not a remote web listing.

Positive cases:
1. Start the workspace without an active monitor; get one 1280×720 virtual output.
2. Launch the synthetic demo and focus the window by its ID.
3. Capture a PNG and click the demo button using its frame ID.
4. Type printable text and confirm the app displays the entire value.
5. Capture again via a fresh client process, stop, and verify workspace cleanup.

Negative cases:
1. Snapshot before starting; return an explicit error.
2. Reject an unknown app or non-numeric window selector.
3. Reject reuse of a click's consumed frame ID and malformed tool arguments.

The local integration test is the evidence for the cases above. Official directory submission remains unverified and would require a compatible local-runtime distribution path, verified publisher and public support, privacy, terms, and website URLs, and publisher review/attestations. No public URLs, identity, permissions or attestations are claimed by this draft.

