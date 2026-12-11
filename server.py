#!/usr/bin/env python3
"""Local stdio MCP for a Sway instance owned by this process."""
import atexit
import base64
import json
import os
from pathlib import Path
import secrets
import signal
import stat
import struct
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent
PREFIX = Path(os.environ.get("SWAY_AGENT_TOOL_PREFIX", "/usr")).resolve()
WIDTH, HEIGHT = 1280, 720
MAX_REQUEST = 65536
KEYS = {"Return", "Tab", "Escape", "BackSpace", "Delete", "Left", "Right", "Up", "Down", "Home", "End", "Page_Up", "Page_Down", "space"}


class Fault(Exception):
    pass


class Desktop:
    def __init__(self):
        self.tmp = self.base = self.rt = self.process = self.env = self.socket = self.wayland = self.frame = None
        self.apps = []

    def executable(self, name):
        p = PREFIX / "bin" / name
        if not p.is_file() or not os.access(p, os.X_OK):
            raise Fault(f"Required executable missing: {name}. See README.")
        return str(p)

    def child_env(self):
        self.require()
        return dict(self.env, WAYLAND_DISPLAY=self.wayland)

    def run(self, args, *, child=True, timeout=4):
        env = self.child_env() if child else self.env
        result = subprocess.run(args, env=env, cwd=self.base, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=timeout, check=False)
        if result.returncode:
            raise Fault(f"{Path(args[0]).name} failed (exit {result.returncode}).")
        return result.stdout

    def require(self):
        if not self.process or self.process.poll() is not None or not self.socket or not self.wayland:
            raise Fault("Start the dedicated workspace first.")

    def ipc(self, *args):
        if not self.socket:
            raise Fault("No dedicated Sway socket available.")
        return json.loads(self.run([self.executable("swaymsg"), "-r", "-s", str(self.socket), *args], child=False))

    def start(self):
        if self.process and self.process.poll() is None:
            return self.status()
        self.stop()
        for name in ("sway", "swaymsg", "grim", "wtype"):
            self.executable(name)
        self.tmp = tempfile.TemporaryDirectory(prefix="sway-agent-", dir="/tmp")
        self.base = Path(self.tmp.name)
        self.rt = self.base / "runtime"
        self.rt.mkdir(mode=0o700)
        home = self.base / "home"
        home.mkdir(mode=0o700)
        self.env = {
            "HOME": str(home),
            "PATH": f"{PREFIX / 'bin'}:/usr/bin:/bin", "LANG": "C.UTF-8",
            "XDG_RUNTIME_DIR": str(self.rt), "XDG_CURRENT_DESKTOP": "sway", "XDG_SESSION_TYPE": "wayland",
            "WLR_BACKENDS": "headless", "WLR_HEADLESS_OUTPUTS": "1", "WLR_LIBINPUT_NO_DEVICES": "1",
            "WLR_RENDERER": "pixman", "GDK_BACKEND": "wayland", "GSK_RENDERER": "cairo",
            "GTK_A11Y": "none", "GTK_USE_PORTAL": "0", "GSETTINGS_BACKEND": "memory",
        }
        if PREFIX != Path("/usr"):
            self.env["LD_LIBRARY_PATH"] = str(PREFIX / "lib")
        self.process = subprocess.Popen([self.executable("sway"), "--config", str(ROOT / "sway.conf")],
                                        cwd=self.base, env=self.env, start_new_session=True,
                                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(50):
                if self.process.poll() is not None:
                    break
                sw = [p for p in self.rt.glob("sway-ipc.*.sock") if p.is_socket()]
                wl = [p for p in self.rt.glob("wayland-*") if p.is_socket()]
                if len(sw) == len(wl) == 1:
                    self.socket, self.wayland = sw[0], wl[0].name
                    try:
                        current = self.status()
                        if current.get("outputs") == [{"name": "HEADLESS-1", "width": WIDTH, "height": HEIGHT}]:
                            return current
                    except Fault:
                        pass
                time.sleep(.1)
            raise Fault("Sway did not start a 1280x720 headless output. Check prerequisites.")
        except BaseException:
            self.stop()
            raise

    def status(self):
        if not self.process or self.process.poll() is not None:
            return {"running": False}
        active = self.ipc("-t", "get_outputs")
        return {"running": True, "outputs": [
            {"name": o["name"], "width": o["rect"]["width"], "height": o["rect"]["height"]}
            for o in active if o["active"]
        ]}

    def stop(self):
        for p in self.apps + ([self.process] if self.process else []):
            self.end(p)
        self.apps = []
        if self.tmp:
            self.tmp.cleanup()
        self.tmp = self.base = self.rt = self.process = self.env = self.socket = self.wayland = self.frame = None
        return {"running": False}

    @staticmethod
    def end(p):
        # Clean the process group even if its leader exited before its children.
        try:
            os.killpg(p.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            p.wait(timeout=2)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            p.wait(timeout=2)

    def windows(self):
        self.require()
        def walk(n):
            if isinstance(n.get("app_id"), str):
                yield {"id": n["id"], "title": (n.get("name") or "")[:160], "app_id": n["app_id"][:160],
                       "focused": bool(n.get("focused")), "rect": n["rect"]}
            for child in n.get("nodes", []) + n.get("floating_nodes", []):
                yield from walk(child)
        return list(walk(self.ipc("-t", "get_tree")))[:100]

    def focus(self, id):
        self.require()
        if not any(w["id"] == id for w in self.windows()):
            raise Fault("Window ID not found in the dedicated workspace.")
        if not all(x.get("success") for x in self.ipc(f"[con_id={id}] focus")):
            raise Fault("Sway rejected focus request.")
        self.frame = None
        return {"focused": any(w["id"] == id and w["focused"] for w in self.windows())}

    def launch(self, app):
        self.require()
        if app == "demo":
            argv = [sys.executable, str(ROOT / "fixture.py")]
            private_bus = Path("/usr/bin/dbus-run-session")
            if private_bus.is_file():
                argv = [str(private_bus), "--", *argv]
        else:
            # Only the user (not the caller) can supply these fixed launch specifications.
            config = os.environ.get("SWAY_AGENT_APPS_FILE")
            if not config or not Path(config).is_absolute():
                raise Fault("App not configured. Only the bundled demo is available.")
            p = Path(config)
            if p.is_symlink() or not p.is_file() or p.stat().st_size > 32768:
                raise Fault("App selection file must be a small regular file.")
            st = p.stat()
            if st.st_uid != os.getuid() or st.st_mode & 0o022:
                raise Fault("App selection file must belong to you and not be writable by others.")
            cfg = json.loads(p.read_text(encoding="utf-8"))
            argv = cfg.get(app) if isinstance(cfg, dict) else None
            if not isinstance(argv, list) or not (1 <= len(argv) <= 16) or not all(isinstance(x, str) and len(x) <= 2048 and "\0" not in x for x in argv):
                raise Fault("App not configured or invalid fixed arguments.")
            if not Path(argv[0]).is_absolute():
                raise Fault("Configured executable must use an absolute path.")
        if len(self.apps) >= 8:
            raise Fault("Eight app launches per workspace; stop it before starting a new set.")
        self.apps.append(subprocess.Popen(argv, env=self.child_env(), cwd=Path(self.env["HOME"]),
                                          start_new_session=True, stdin=subprocess.DEVNULL,
                                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        self.frame = None
        return {"launched": app}

    def focused(self):
        w = [w for w in self.windows() if w["focused"]]
        if len(w) != 1:
            raise Fault("Focus a window in the dedicated workspace first.")
        return w[0]

    def snapshot(self):
        self.require()
        data = self.run([self.executable("grim"), "-o", "HEADLESS-1", "-"])
        if len(data) > 5 * 1024 * 1024 or len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n":
            raise Fault("Unexpected screenshot format or size.")
        width, height = struct.unpack(">II", data[16:24])
        if (width, height) != (WIDTH, HEIGHT):
            raise Fault("Unexpected headless display dimensions.")
        focus_id = next((w["id"] for w in self.windows() if w["focused"]), None)
        self.frame = secrets.token_hex(8), time.monotonic(), focus_id
        return [
            {"type": "text", "text": json.dumps({"frame_id": self.frame[0], "width": width, "height": height})},
            {"type": "image", "mimeType": "image/png", "data": base64.b64encode(data).decode("ascii")},
        ]

    def click(self, x, y, frame_id):
        if not self.frame or self.frame[0] != frame_id or time.monotonic() - self.frame[1] > 30:
            raise Fault("Capture a fresh screenshot and use its frame ID before clicking.")
        target = self.focused()
        if target["id"] != self.frame[2]:
            raise Fault("Focus changed. Take a new screenshot.")
        rect = target["rect"]
        if not (rect["x"] <= x < rect["x"]+rect["width"] and rect["y"] <= y < rect["y"]+rect["height"]):
            raise Fault("Focus the intended window before clicking it.")
        binary = ROOT / "pointer" / "target" / "release" / "sway-lab-pointer"
        if not binary.is_file():
            binary = Path.home() / ".local/libexec/headless-sway/sway-lab-pointer"
        if not binary.is_file() or not os.access(binary, os.X_OK):
            raise Fault("Build the Rust pointer helper as shown in README.")
        self.frame = None
        self.run([str(binary), str(x), str(y), str(WIDTH), str(HEIGHT)])
        return {"sent": True}

    def type(self, value):
        self.focused()
        self.frame = None
        self.run([self.executable("wtype"), "-s", "250", "-d", "15", "--", value], timeout=16)
        return {"sent": True}

    def key(self, key):
        self.focused()
        self.frame = None
        self.run([self.executable("wtype"), "-s", "250", "-k", key])
        return {"sent": True}


def tools_spec():
    def spec(name, description, **props):
        return {"name": name, "description": description,
                "inputSchema": {"type": "object", "additionalProperties": False,
                                "properties": props, "required": list(props)}}
    def integer(minimum, maximum):
        return {"type": "integer", "minimum": minimum, "maximum": maximum}
    def string(maximum):
        return {"type": "string", "minLength": 1, "maxLength": maximum}
    return [
        spec("start", "Start a private headless Sway desktop on this Linux machine."),
        spec("status", "Report whether the dedicated virtual workspace is running."),
        spec("stop", "Close the dedicated desktop, apps and disposable workspace files."),
        spec("windows", "List managed windows and IDs on this virtual desktop."),
        spec("focus", "Focus a listed window by its numeric ID.", id=integer(1, 2**53-1)),
        spec("launch", "Launch the demo or an app whose fixed command the owner configured.", app=string(48)),
        spec("snapshot", "Return a PNG of the dedicated screen plus the frame ID for a click."),
        spec("click", "Left-click a pixel in the dedicated screen using a fresh frame ID.",
             x=integer(0, WIDTH-1), y=integer(0, HEIGHT-1), frame_id=string(16)),
        spec("type", "Type up to 512 printable ASCII characters into the focused app.", value=string(512)),
        spec("key", "Send one named navigation key to the focused app.", key={"type": "string", "enum": sorted(KEYS)}),
    ]


def check(schema, args):
    props = schema["properties"]
    if not isinstance(args, dict) or set(args) != set(props):
        raise Fault("Unexpected or missing arguments.")
    for k, p in props.items():
        v = args[k]
        if p["type"] == "integer":
            if type(v) is not int or not p["minimum"] <= v <= p["maximum"]:
                raise Fault(f"Invalid {k}.")
        elif not isinstance(v, str) or ("enum" in p and v not in p["enum"]) or ("maxLength" in p and not 1 <= len(v) <= p["maxLength"]):
            raise Fault(f"Invalid {k}.")
    if "value" in args and not all(32 <= ord(c) < 127 for c in args["value"]):
        raise Fault("Only printable ASCII is supported.")


VERSIONS = {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}
SPECS = {t["name"]: t for t in tools_spec()}
desktop = Desktop()
atexit.register(desktop.stop)

def finish_signal(signum, _):
    raise SystemExit(128 + signum)
signal.signal(signal.SIGTERM, finish_signal)
signal.signal(signal.SIGHUP, finish_signal)


def dispatch(method, params):
    if method == "initialize":
        req_version = params.get("protocolVersion")
        return {"protocolVersion": req_version if req_version in VERSIONS else "2025-11-25",
                "capabilities": {"tools": {}}, "serverInfo": {"name": "headless-sway", "version": "0.1.0"}}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": list(SPECS.values())}
    if method == "tools/call":
        try:
            name = params.get("name")
            if not isinstance(name, str) or name not in SPECS:
                raise Fault("Unknown tool.")
            args = params.get("arguments", {})
            check(SPECS[name]["inputSchema"], args)
            result = getattr(desktop, name)(**args)
            return {"content": result if name == "snapshot" else [{"type": "text", "text": json.dumps(result)}]}
        except (Fault, OSError, subprocess.TimeoutExpired, ValueError) as e:
            return {"isError": True, "content": [{"type": "text", "text": str(e) if isinstance(e, Fault) else "Local workspace operation failed. See README and check prerequisites."}]}
    raise KeyError(method)


def main():
    os.umask(0o077)
    while raw := sys.stdin.buffer.readline(MAX_REQUEST + 1):
        if len(raw) > MAX_REQUEST:
            break
        try:
            msg = json.loads(raw)
            if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
                raise ValueError
        except (ValueError, UnicodeError):
            print(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}}), flush=True)
            continue
        if "id" not in msg:
            continue
        reply = {"jsonrpc": "2.0", "id": msg["id"]}
        try:
            params = msg.get("params", {})
            if not isinstance(params, dict):
                raise ValueError
            reply["result"] = dispatch(msg["method"], params)
        except KeyError:
            reply["error"] = {"code": -32601, "message": "Unknown method"}
        except (ValueError, TypeError):
            reply["error"] = {"code": -32602, "message": "Invalid parameters"}
        print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    main()

