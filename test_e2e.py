#!/usr/bin/env python3
"""Smoke-test the real stdio entry point. Uses only our temporary synthetic desktop."""
from base64 import b64decode
import json
from pathlib import Path
import stat
import subprocess
import sys
import time

root = Path(__file__).resolve().parent
server = subprocess.Popen([sys.executable, str(root / "server.py")], text=True,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE)
seq = 0

def rpc(method, params=None):
    global seq
    seq += 1
    request = {"jsonrpc":"2.0", "id":seq, "method":method}
    if params is not None:
        request["params"] = params
    server.stdin.write(json.dumps(request)+"\n")
    server.stdin.flush()
    r = json.loads(server.stdout.readline())
    assert r.get("id") == seq and "result" in r, (method, r.get("error"))
    return r["result"]

def call(name, _error=False, **args):
    ret = rpc("tools/call", {"name":name, "arguments":args})
    assert bool(ret.get("isError")) == _error, (name, ret["content"][0])
    info = ret["content"][0]["text"]
    if _error:
        return info
    info = json.loads(info)
    if name == "snapshot":
        return info, b64decode(ret["content"][1]["data"], validate=True)
    return info

def until(f):
    for _ in range(40):
        if result := f():
            return result
        time.sleep(.15)
    raise AssertionError("Timed out waiting for synthetic fixture.")

try:
    assert rpc("initialize", {"protocolVersion": "2025-11-25"})["capabilities"] == {"tools": {}}
    assert len(rpc("tools/list")["tools"]) == 10
    assert call("status") == {"running": False}
    call("snapshot", _error=True)
    assert call("start")["outputs"] == [{"name":"HEADLESS-1","width":1280,"height":720}]
    runtime = None
    proc = Path(f"/proc/{server.pid}/task/{server.pid}/children")
    for child in proc.read_text().split():
        cwd = Path(f"/proc/{child}/cwd").resolve()
        if cwd.name.startswith("sway-agent-") and (cwd / "runtime").exists():
            runtime = cwd / "runtime"
    assert runtime and stat.S_IMODE(runtime.stat().st_mode) == 0o700
    call("launch", app="not-allowlisted", _error=True)
    call("focus", id="1] exec false", _error=True)
    call("start", display="production", _error=True)
    call("launch", app="demo")
    fixture = runtime / "fixture.bounds"
    def ready():
        wins = [w for w in call("windows") if w["app_id"]=="local.sway.LabFixture"]
        return (wins[0], json.loads(fixture.read_text())) if wins and fixture.exists() else None
    w, bounds = until(ready)
    assert call("focus", id=w["id"]) == {"focused": True}
    call("click", x=0, y=0, frame_id="bogus", _error=True)
    first, before = call("snapshot")
    assert (first["width"], first["height"]) == (1280,720)
    args = {"x": w["rect"]["x"] + bounds["x"], "y": w["rect"]["y"] + bounds["y"], "frame_id":first["frame_id"]}
    assert call("click", **args)["sent"]
    call("click", **args, _error=True)
    receipt = runtime/"fixture.json"
    until(lambda: json.loads(receipt.read_text())["clicks"] == 1)
    call("type", value="Sway-check-47")
    until(lambda: json.loads(receipt.read_text()) == {"clicks":1,"typed":"Sway-check-47"})
    time.sleep(.4)
    second, after = call("snapshot")
    assert before != after and second["frame_id"] != first["frame_id"]
    fresh, reconnect = call("snapshot")
    assert after == reconnect and fresh["frame_id"] != second["frame_id"]
    assert call("stop") == {"running": False} and not runtime.exists()
    call("focus", id=w["id"], _error=True)
    print("PASS: MCP initialization/discovery, virtual display, app/window identity, pointer and full text, before/after/reconnect screenshots, negative guards, workspace cleanup.")
finally:
    server.stdin.close()
    assert server.wait(timeout=8) == 0

