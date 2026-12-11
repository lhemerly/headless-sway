# Headless Sway

Give a Linux agent its own screen. **Headless Sway** starts a dedicated 1280×720 Wayland desktop on demand, with a virtual display instead of a physical monitor. The agent can launch an owner-approved app, find and focus its window by ID, take a PNG, click, and type. It reconnects to the live workspace across tool calls.

This is a **local Codex/MCP plugin**. It runs on the Linux computer that launches its server. Select it in a local task to open its dedicated workspace.

## Install

Prerequisites: Linux, Sway 1.12 (the tested version), `swaymsg`, `grim`, `wtype`, Python 3, Cargo and a Rust compiler with edition 2024 support. For the demo install GTK 4, PyGObject, and D-Bus's `dbus-run-session`. This package requires no administrator privileges once the dependencies are installed. CachyOS/Arch package names typically include `sway grim wtype python-gobject gtk4 dbus rust`. Use your system's normal package manager.

From this checkout, build and install only the Rust pointer client into your user directory:

```sh
build_dir="$(mktemp -d)"
cargo build --release --locked --manifest-path pointer/Cargo.toml --target-dir "$build_dir"
install -Dm755 "$build_dir/release/sway-lab-pointer" "$HOME/.local/libexec/headless-sway/sway-lab-pointer"
rm -rf "$build_dir"
```

Then add the repository's local marketplace and install the plugin from Codex:

```sh
codex plugin marketplace add "$PWD"
codex plugin add headless-sway@headless-sway-local
```

Or connect the same local stdio server directly in an MCP client:

```sh
codex mcp add headless-sway -- python3 "$PWD/server.py"
```

Select Headless Sway in a new local Codex task if needed. Prompt: **“Start Headless Sway, open the demo, click ‘Verify click,’ type Hello, and show me the result.”** The `snapshot` tool returns the image and a frame ID. The `click` tool uses a fresh frame ID and checks that the intended window is still focused. Take a new snapshot after each action.

## Use with another app

By default only the bundled demo is launchable. To add an app, the **owner** creates a user-owned JSON file with a fixed executable and fixed arguments for each name, and sets `SWAY_AGENT_APPS_FILE` to its absolute path in the MCP server configuration. Example for an installed Wayland-capable calculator:

```json
{"calculator":["/usr/bin/gnome-calculator"]}
```

Then call `launch(app="calculator")`. The tool accepts a configured app name, not commands or runtime arguments. Use only trusted apps that can run with a disposable home. Some apps need a session bus or GPU configuration. The demo uses a private D-Bus session; general apps are not guaranteed to work.

## Workspace lifetime

`start` starts the desktop; `status` lists its virtual output; `stop` closes the apps and removes the temporary workspace. The desktop belongs to the MCP process. Disconnecting individual screenshot/input clients does not stop the desktop; exiting the MCP server does. Save any results you need before stopping. The default workspace has no physical input devices, X11, or imported browser sessions.

## Scope and data

The server uses local stdio and private Wayland/IPC Unix sockets; it starts no network listener. It does not upload itself or launch a remote access service. Screenshots are returned to the calling MCP client, which may transmit or retain them according to that client's settings. Tool use and screenshots should be limited to data you intend to share with that client. The disposable home and separate compositor are workspace separation, **not a sandbox for untrusted executables**: configured programs still have your user's OS privileges and can access the network if they choose. Do not point the launcher at your day-to-day browser profile.

## Verify

```sh
cargo build --release --locked --manifest-path pointer/Cargo.toml
python3 test_e2e.py
```

The test drives the real MCP entry point: dedicated virtual display, window ID/focus, pointer click, the full typed string, before/after screenshots, a repeated screenshot through fresh client processes, negative cases, and cleanup. It does not use your regular desktop or open a signed-in app. Tested on CachyOS with Sway 1.12, grim 1.5 and wtype 0.4.

See [Review notes](REVIEW.md) for verified behavior and public-review gaps.

