"""Virtual-Windows end-to-end harness.

No Wine/VM/Windows licence exists in CI, so this fakes the exact Win32
surface the package calls (user32/kernel32 via ctypes.windll, pywinauto
UIA, mss capture, subprocess launch) and drives the REAL code paths:
WindowsExecutor batching/coalescing, Arabic+emoji Unicode typing, negative
multi-monitor clicks, UIA click, window ops, screenshot, risk gate, MCP
stdio protocol (subprocess), brain mock, addressing, screen observe.
Anything that still needs a physical Windows box is listed in README.
Run: python tests/test_virtual_windows.py
"""
import ctypes, json, os, subprocess, sys, types
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["FREEFALL_MOCK"] = "1"
os.environ["FREEFALL_COMPANION"] = "0"

# ---- fake Win32 -------------------------------------------------------
CALLS = {"sendinput": [], "post": [], "show": [], "popen": [], "uia": [], "shot": []}
class FakeUser32:
    def SetProcessDPIAware(self): return 1
    def GetSystemMetrics(self, i):
        return {76: -1920, 77: 0, 78: 3840, 79: 1080}[i]  # 2 monitors, left negative
    def SendInput(self, n, arr, size):
        # arr may be an array instance or byref; normalise via ctypes cast
        try:
            items = [arr[i] for i in range(n)]
        except TypeError:
            items = [ctypes.cast(arr, ctypes.POINTER(type(arr._obj)))[i] for i in range(n)]
        for it in items:
            if it.type == 0:
                CALLS["sendinput"].append(("mouse", it.mi.dx, it.mi.dy, it.mi.mouseData, it.mi.dwFlags))
            else:
                CALLS["sendinput"].append(("key", it.ki.wVk, it.ki.wScan, it.ki.dwFlags))
        return n
    def GetForegroundWindow(self): return 4242
    def PostMessageW(self, hwnd, msg, w, l): CALLS["post"].append((hwnd, msg)); return 1
    def ShowWindow(self, hwnd, cmd): CALLS["show"].append((hwnd, cmd)); return 1
    def GetWindowTextW(self, hwnd, buf, n):
        buf.value = "المفكرة"; return len(buf.value)
class FakeKernel32: pass
ctypes.windll = types.SimpleNamespace(user32=FakeUser32(), kernel32=FakeKernel32())

# fake pywinauto + mss
class _El:
    def wait(self, *a, **k): return self
    def click_input(self): CALLS["uia"].append("clicked")
class _Win:
    def child_window(self, **k): CALLS["uia"].append(k); return _El()
class _Desktop:
    def __init__(self, backend=None): pass
    def window(self, **k): return _Win()
    def windows(self): return []
pywinauto = types.ModuleType("pywinauto"); pywinauto.Desktop = _Desktop
sys.modules["pywinauto"] = pywinauto
class _MSS:
    monitors = [{"left": -1920, "top": 0, "width": 3840, "height": 1080},
                {"left": 0, "top": 0, "width": 1920, "height": 1080},
                {"left": -1920, "top": 0, "width": 1920, "height": 1080}]
    def __enter__(self): return self
    def __exit__(self, *a): pass
    def shot(self, output=None): CALLS["shot"].append(output); return output
mss_mod = types.ModuleType("mss"); mss_mod.mss = _MSS
sys.modules["mss"] = mss_mod

import freefall_win as fw
_REAL_PLATFORM = sys.platform
fw.sys.platform = "win32"  # module-level platform gate only
fw.subprocess = types.SimpleNamespace(
    Popen=lambda args, shell=False: CALLS["popen"].append(args))

ex = fw.WindowsExecutor()

# 1) coalesced batch: click (negative monitor) + Arabic/emoji type + key + scroll
res = ex.batch([
    {"action": "click", "x": -1000, "y": 500},
    {"action": "type", "text": "مرحبا 🎬"},
    {"action": "key", "keys": "ctrl+s"},
    {"action": "scroll", "dy": -600},
])
assert all(r["ok"] for r in res), res
mouse = [c for c in CALLS["sendinput"] if c[0] == "mouse"]
keys = [c for c in CALLS["sendinput"] if c[0] == "key"]
assert mouse[0][1] < 32768, ("negative-monitor click must map left half", mouse[0])
scans = [c[2] for c in keys if c[3] & 0x0004 and not c[3] & 0x0002]
assert scans[:5] == [ord(c) for c in "مرحبا"], scans
# emoji U+1F3AC must arrive as UTF-16 surrogate pair, not overflow wScan
assert 0xD83C in scans and 0xDFAC in scans, ("emoji surrogate pair", scans)
assert any(c[1] == 0x11 for c in keys) and any(c[1] == ord("S") for c in keys)
assert any(c[4] == 0x0800 for c in mouse), "wheel event"
print("ok virtual win32 batch (click/type-arabic-emoji/key/scroll coalesced)")

# 2) launch / uia / window / screenshot / wait
res = ex.batch([
    {"action": "launch", "target": "notepad.exe"},
    {"action": "launch", "target": "https://example.com/?a=1&b=2"},
    {"action": "uia_click", "name": "حفظ"},
    {"action": "window", "op": "minimize"},
    {"action": "screenshot", "path": "shot.png"},
    {"action": "wait", "ms": 1},
])
assert all(r["ok"] for r in res), res
assert CALLS["popen"][0] == ["notepad.exe"]
assert CALLS["popen"][1][:3] == ["cmd", "/c", "start"]
assert "clicked" in CALLS["uia"] and CALLS["show"] == [(4242, 6)]
assert CALLS["shot"] == ["shot.png"]
print("ok launch/uia/window/screenshot")

# 3) unknown action fails the batch and stops; risk gate blocks unconfirmed
res = ex.batch([{"action": "unknown", "text": "؟؟"}, {"action": "key", "keys": "enter"}])
assert len(res) == 1 and not res[0]["ok"]
r = fw.execute_text("احذف الملف وادفع", ex)
assert r["gated"] and not r["results"]
r = fw.execute_text("افتح المفكرة ثم اكتب مرحبا", ex)
assert not r["gated"] and all(x["ok"] for x in r["results"]), r
print("ok unknown-stop + risk gate + arabic compound command")

# 4) MCP stdio protocol end-to-end (real subprocess, mock executor)
here = os.path.join(os.path.dirname(__file__), "..")
reqs = [
    {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
    {"jsonrpc": "2.0", "method": "notifications/initialized"},
    {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "freefall_status", "arguments": {}}},
    {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "freefall_execute_actions",
        "arguments": {"actions": [{"action": "type", "text": "مرحبا"}, {"action": "key", "keys": "enter"}]}}},
    {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "freefall_execute_text",
        "arguments": {"text": "احذف كل حاجة"}}},
    {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "freefall_observe",
        "arguments": {"force": True, "monitor": 2}}},
    {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "freefall_monitors", "arguments": {}}},
    {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "nope", "arguments": {}}},
]
env = dict(os.environ, FREEFALL_MOCK="1")
p = subprocess.run([sys.executable, os.path.join(here, "mcp_server.py")],
                   input="\n".join(json.dumps(q, ensure_ascii=False) for q in reqs),
                   capture_output=True, text=True, env=env, timeout=60)
assert p.returncode == 0, p.stderr
out = {json.loads(l)["id"]: json.loads(l) for l in p.stdout.strip().splitlines()}
assert len(out[2]["result"]["tools"]) == 8
assert out[3]["result"]["structuredContent"]["mock"] is True
assert all(x["ok"] for x in out[4]["result"]["structuredContent"]["results"])
assert out[5]["result"]["structuredContent"]["gated"] is True
assert out[6]["result"]["content"][0]["type"] == "image"
assert len(out[7]["result"]["structuredContent"]["monitors"]) == 3
assert out[8]["result"]["isError"] is True
print("ok MCP stdio end-to-end (8 tools, gated, observe image)")

# 5) addressing + brain mock + screen observe
sys.platform = _REAL_PLATFORM  # restore: brain/shutil need real platform
from addressing import Addressing
a = Addressing()
assert a.check("افتح المتصفح")[0] is False          # not directed at us
ok, cmd = a.check("يا رع افتح المتصفح")
assert ok and "المتصفح" in cmd
assert a.check("وكمان اقفل ده")[0] is True           # follow-up window
from brain import ask_brain
r = ask_brain("افتح المفكرة", cfg={"provider": "mock"})
assert r.get("ok") is not False, r
print("ok addressing + brain mock")

print("VIRTUAL WINDOWS E2E: ALL PASS")
