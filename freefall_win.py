"""Freefall Plus for Windows: voice -> deterministic parse -> ms batch execution.

No LLM and no cloud in the loop. Speech is transcribed locally (voice.py),
parsed here in <1 ms into an action batch, risk-gated, then executed through
Win32 SendInput / UI Automation in milliseconds. The parser, risk gate and
mock executor are platform-independent and unit-tested on Linux; Win32 calls
only run on Windows (ctypes.windll).
"""
from __future__ import annotations
import re, time, sys, subprocess
from dataclasses import dataclass, field

# ---------- risk gate (Arabic + English) ----------
_RISK = [
    (r"\b(delete|remove|erase|wipe|format|uninstall)\b|(احذف|امسح|فرمت|إلغاء تثبيت)", 45, "destructive"),
    (r"\b(pay|buy|purchase|transfer|checkout)\b|(ادفع|اشتري|حوّل|حول فلوس)", 40, "money"),
    (r"\b(password|credential|token|api key|login)\b|(كلمة السر|كلمة المرور|تسجيل الدخول|رمز التحقق)", 35, "credential"),
    (r"\b(send|email|message|post|publish|upload)\b|(ابعت|أرسل|انشر|ارفع)", 25, "external-send"),
    (r"\b(install|download|shutdown|restart)\b|(ثبّت|ثبت|حمّل|حمل|اطفي|أعد تشغيل)", 20, "system"),
]
def risk(text: str) -> dict:
    score, reasons = 0, []
    low = (text or "").lower()
    for pat, w, why in _RISK:
        if re.search(pat, low):
            score += w; reasons.append(why)
    score = min(score, 100)
    return {"score": score, "reasons": reasons, "requires_confirmation": score >= 25}

# ---------- deterministic command parser (Egyptian Arabic + English) ----------
APPS = {
    "المفكرة": "notepad.exe", "مفكرة": "notepad.exe", "notepad": "notepad.exe",
    "كروم": "chrome.exe", "chrome": "chrome.exe", "المتصفح": "chrome.exe", "browser": "chrome.exe",
    "الحاسبة": "calc.exe", "calculator": "calc.exe", "calc": "calc.exe",
    "الملفات": "explorer.exe", "explorer": "explorer.exe", "files": "explorer.exe",
    "وورد": "winword.exe", "word": "winword.exe", "اكسل": "excel.exe", "إكسل": "excel.exe", "excel": "excel.exe",
    "باور بوينت": "powerpnt.exe", "powerpoint": "powerpnt.exe",
    "الرسام": "mspaint.exe", "paint": "mspaint.exe",
    "التيرمينال": "wt.exe", "terminal": "wt.exe", "cmd": "cmd.exe",
    "الإعدادات": "ms-settings:", "settings": "ms-settings:",
    "واتساب": "whatsapp:", "whatsapp": "whatsapp:", "تيليجرام": "tg:", "telegram": "tg:",
    "سبوتيفاي": "spotify:", "spotify": "spotify:",
}
KEYS = {"انتر": "enter", "إنتر": "enter", "enter": "enter", "مسافة": "space", "space": "space",
        "تاب": "tab", "tab": "tab", "اسكيب": "esc", "escape": "esc", "esc": "esc",
        "حذف": "delete", "delete": "delete", "باك سبيس": "backspace", "backspace": "backspace",
        "فوق": "up", "up": "up", "تحت": "down", "down": "down", "يمين": "right", "right": "right",
        "شمال": "left", "left": "left", "هوم": "home", "home": "home", "اند": "end", "end": "end"}
_SPLIT = re.compile(r"\s*(?:ثم|وبعدين|بعدين|وبعدها|\bthen\b|\band then\b|;|؛)\s*")
_NUM = {"صفر":0,"واحد":1,"اتنين":2,"اثنين":2,"تلاتة":3,"ثلاثة":3,"اربعة":4,"أربعة":4,"خمسة":5,"ستة":6,"سبعة":7,"تمانية":8,"ثمانية":8,"تسعة":9,"عشرة":10}

def _clean(s): return " ".join((s or "").strip(" .،!?؟").split())

def parse(text: str) -> list[dict]:
    """Utterance -> action batch. Unknown fragments become {'action':'unknown'}."""
    actions = []
    for part in _SPLIT.split(_clean(text)):
        if part: actions.extend(_parse_one(_clean(part)))
    return actions

def _parse_one(p: str) -> list[dict]:
    low = p.lower()
    # open app / افتح X
    m = re.match(r"(?:افتح|شغّل|شغل|open|launch|start)\s+(.+)", low)
    if m:
        name = _clean(m.group(1)).removeprefix("ال").strip()
        for alias, exe in APPS.items():
            if name == alias.removeprefix("ال") or name == alias:
                return [{"action": "launch", "target": exe}]
        if re.match(r"https?://|www\.", name):
            return [{"action": "launch", "target": name if name.startswith("http") else "https://" + name}]
        return [{"action": "launch", "target": name}]  # Start-menu search fallback in executor
    # type / اكتب X
    m = re.match(r"(?:اكتب|type|write)\s+(.+)", p, re.I)
    if m: return [{"action": "type", "text": _clean(m.group(1))}]
    # search web / ابحث عن X
    m = re.match(r"(?:ابحث عن|دور على|search(?: for)?)\s+(.+)", p, re.I)
    if m:
        from urllib.parse import quote_plus
        return [{"action": "launch", "target": "https://www.google.com/search?q=" + quote_plus(_clean(m.group(1)))}]
    # click coordinates / اضغط 500 300
    m = re.match(r"(?:اضغط|دوس|click)(?:\s+عند|\s+at)?\s+(\d+)[ ,x]+(\d+)", low)
    if m: return [{"action": "click", "x": int(m.group(1)), "y": int(m.group(2))}]
    # click element by name / اضغط على حفظ
    m = re.match(r"(?:اضغط|دوس|click)(?:\s+على|\s+on)?\s+(.+)", p, re.I)
    if m:
        name = _clean(m.group(1))
        if name.lower() in KEYS: return [{"action": "key", "keys": KEYS[name.lower()]}]
        return [{"action": "uia_click", "name": name}]
    # press key / دوس انتر, ctrl+s
    m = re.match(r"(?:دوس|اضغط|press)\s+([\w+ ]+)", low)
    if m and m.group(1).strip() in KEYS:
        return [{"action": "key", "keys": KEYS[m.group(1).strip()]}]
    if re.fullmatch(r"(ctrl|alt|shift|win)(\+\w+)+", low.replace(" ", "")):
        return [{"action": "key", "keys": low.replace(" ", "")}]
    # scroll
    if re.search(r"(انزل|نزّل|scroll down)", low): return [{"action": "scroll", "dy": -600}]
    if re.search(r"(اطلع|طلّع|scroll up)", low): return [{"action": "scroll", "dy": 600}]
    # clipboard / edit
    if re.search(r"^(انسخ|copy)$", low): return [{"action": "key", "keys": "ctrl+c"}]
    if re.search(r"^(الصق|paste)$", low): return [{"action": "key", "keys": "ctrl+v"}]
    if re.search(r"^(اقص|قص|cut)$", low): return [{"action": "key", "keys": "ctrl+x"}]
    if re.search(r"(حدد الكل|select all)", low): return [{"action": "key", "keys": "ctrl+a"}]
    if re.search(r"(احفظ|save)", low) and len(low) < 12: return [{"action": "key", "keys": "ctrl+s"}]
    if re.search(r"(تراجع|undo)", low): return [{"action": "key", "keys": "ctrl+z"}]
    # window ops
    if re.search(r"(اقفل النافذة|اقفل|close window|close)", low): return [{"action": "window", "op": "close"}]
    if re.search(r"(صغّر|صغر|minimize)", low): return [{"action": "window", "op": "minimize"}]
    if re.search(r"(كبّر|كبر|maximize)", low): return [{"action": "window", "op": "maximize"}]
    if re.search(r"(بدّل النافذة|النافذة اللي بعدها|switch window)", low): return [{"action": "key", "keys": "alt+tab"}]
    if re.search(r"(سطح المكتب|show desktop)", low): return [{"action": "key", "keys": "win+d"}]
    if re.search(r"(لقطة شاشة|سكرين شوت|screenshot)", low): return [{"action": "screenshot"}]
    if re.search(r"(استنى|انتظر|wait)\s*(\d+)?", low):
        m = re.search(r"(\d+)", low); return [{"action": "wait", "ms": int(m.group(1)) * 1000 if m else 1000}]
    return [{"action": "unknown", "text": p}]

CONFIRM_YES = {"نعم", "أيوه", "ايوه", "اه", "آه", "تمام", "yes", "yeah", "ok", "اوك", "موافق", "نفذ", "نفّذ"}
def is_yes(text: str) -> bool:
    return bool(set(re.findall(r"[\w\u0600-\u06FF]+", (text or "").lower())) & CONFIRM_YES)

# ---------- executors ----------
class MockExecutor:
    """Records actions with timings; used in Linux tests/bench."""
    def __init__(self): self.done = []
    def batch(self, actions):
        out = []
        for a in actions:
            t = time.perf_counter(); self.done.append(a)
            out.append({**a, "ms": round((time.perf_counter() - t) * 1000, 3), "ok": a["action"] != "unknown"})
        return out

class WindowsExecutor:
    """Real Windows control: SendInput (mouse/keys/Unicode), UIA element click,
    window ops, clipboard, screenshot. Stdlib ctypes + optional pywinauto/mss."""
    def __init__(self):
        if sys.platform != "win32": raise RuntimeError("WindowsExecutor needs Windows")
        import ctypes
        self.ct = ctypes; self.u32 = ctypes.windll.user32; self.k32 = ctypes.windll.kernel32
        try: self.u32.SetProcessDPIAware()
        except Exception: pass
    # -- low level SendInput (structs cached once; inputs coalesced) --
    _structs = None
    def _input_structs(self):
        if WindowsExecutor._structs is None:
            ct = self.ct
            class MI(ct.Structure): _fields_ = [("dx", ct.c_long), ("dy", ct.c_long), ("mouseData", ct.c_ulong), ("dwFlags", ct.c_ulong), ("time", ct.c_ulong), ("dwExtraInfo", ct.c_size_t)]
            class KI(ct.Structure): _fields_ = [("wVk", ct.c_ushort), ("wScan", ct.c_ushort), ("dwFlags", ct.c_ulong), ("time", ct.c_ulong), ("dwExtraInfo", ct.c_size_t)]
            class U(ct.Union): _fields_ = [("mi", MI), ("ki", KI)]
            class IN(ct.Structure): _anonymous_ = ("u",); _fields_ = [("type", ct.c_ulong), ("u", U)]
            WindowsExecutor._structs = (MI, KI, IN)
        return WindowsExecutor._structs
    def _send(self, inputs):
        """inputs: (kind, a, b, flags[, mouseData]). One SendInput syscall
        for the whole list -- batch() coalesces consecutive input actions
        into a single call instead of one syscall per action."""
        if not inputs:
            return
        ct = self.ct
        MI, KI, IN = self._input_structs()
        arr = (IN * len(inputs))()
        for i, item in enumerate(inputs):
            kind, a, b, flags = item[:4]
            arr[i].type = kind
            if kind == 0: arr[i].mi = MI(a, b, item[4] if len(item) > 4 else 0, flags, 0, 0)
            else: arr[i].ki = KI(a, b, flags, 0, 0)
        self.u32.SendInput(len(inputs), arr, ct.sizeof(IN))
    def _inputs_for(self, a):
        """Action -> raw input tuples, or None if not a pure-input action."""
        act = a["action"]
        if act == "click":
            x, y = self._abs(a["x"], a["y"]); F = 0x8000 | 0x4000 | 0x0001
            return [(0, x, y, F), (0, x, y, F | 0x0002), (0, x, y, F | 0x0004)]
        if act == "move":
            x, y = self._abs(a["x"], a["y"])
            return [(0, x, y, 0x8000 | 0x4000 | 0x0001)]
        if act == "scroll":
            return [(0, 0, 0, 0x0800, a.get("dy", -600) & 0xFFFFFFFF)]
        if act == "type":
            # KEYEVENTF_UNICODE takes UTF-16 code units: encode so emoji /
            # astral chars arrive as surrogate pairs instead of truncating.
            units = a["text"].encode("utf-16-le", "surrogatepass")
            out = []
            for i in range(0, len(units), 2):
                u = units[i] | (units[i + 1] << 8)
                out += [(1, 0, u, 0x0004), (1, 0, u, 0x0004 | 0x0002)]
            return out
        if act == "key":
            vks = [self.VK[p.strip()] for p in a["keys"].lower().split("+")]
            return [(1, v, 0, 0) for v in vks] + [(1, v, 0, 0x0002) for v in reversed(vks)]
        return None
    def _abs(self, x, y):
        u = self.u32
        vx, vy = u.GetSystemMetrics(76), u.GetSystemMetrics(77)
        vw, vh = max(u.GetSystemMetrics(78) - 1, 1), max(u.GetSystemMetrics(79) - 1, 1)
        return int((x - vx) * 65535 / vw), int((y - vy) * 65535 / vh)
    VK = {"enter":0x0D,"space":0x20,"tab":0x09,"esc":0x1B,"delete":0x2E,"backspace":0x08,"up":0x26,"down":0x28,
          "left":0x25,"right":0x27,"home":0x24,"end":0x23,"ctrl":0x11,"alt":0x12,"shift":0x10,"win":0x5B,
          **{c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz0123456789"}}
    def do(self, a):
        act = a["action"]
        inputs = self._inputs_for(a) if act in ("click", "move", "scroll", "type", "key") else None
        if inputs is not None:
            if act in ("click", "move"):
                self._fly_companion(a)
            for i in range(0, len(inputs), 400):
                self._send(inputs[i:i + 400])
            return
        if act == "click":
            x, y = self._abs(a["x"], a["y"]); F = 0x8000 | 0x4000 | 0x0001
            self._send([(0, x, y, F), (0, x, y, F | 0x0002), (0, x, y, F | 0x0004)])
        elif act == "move":
            x, y = self._abs(a["x"], a["y"]); self._send([(0, x, y, 0x8000 | 0x4000 | 0x0001)])
        elif act == "scroll":
            # wheel needs mouseData: use direct struct path
            ct = self.ct
            class MI(ct.Structure): _fields_ = [("dx", ct.c_long), ("dy", ct.c_long), ("mouseData", ct.c_ulong), ("dwFlags", ct.c_ulong), ("time", ct.c_ulong), ("dwExtraInfo", ct.c_size_t)]
            class KI(ct.Structure): _fields_ = [("wVk", ct.c_ushort), ("wScan", ct.c_ushort), ("dwFlags", ct.c_ulong), ("time", ct.c_ulong), ("dwExtraInfo", ct.c_size_t)]
            class U(ct.Union): _fields_ = [("mi", MI), ("ki", KI)]
            class IN(ct.Structure): _anonymous_ = ("u",); _fields_ = [("type", ct.c_ulong), ("u", U)]
            inp = IN(); inp.type = 0; inp.mi = MI(0, 0, a.get("dy", -600) & 0xFFFFFFFF, 0x0800, 0, 0)
            self.u32.SendInput(1, ct.byref(inp), ct.sizeof(IN))
        elif act == "type":  # KEYEVENTF_UNICODE: full Arabic/Unicode, one batch
            inputs = []
            for ch in a["text"]:
                inputs += [(1, 0, ord(ch), 0x0004), (1, 0, ord(ch), 0x0004 | 0x0002)]
            for i in range(0, len(inputs), 200): self._send(inputs[i:i+200])
        elif act == "key":
            parts = [p.strip() for p in a["keys"].lower().split("+")]
            vks = [self.VK[p] for p in parts]
            self._send([(1, v, 0, 0) for v in vks] + [(1, v, 0, 0x0002) for v in reversed(vks)])
        elif act == "launch":
            t = a["target"]
            if t.endswith(":") or t.startswith("http"):
                subprocess.Popen(["cmd", "/c", "start", "", t], shell=False)
            else:
                try: subprocess.Popen([t], shell=False)
                except OSError:  # Start-menu search fallback
                    self.do({"action": "key", "keys": "win"}); time.sleep(0.35)
                    self.do({"action": "type", "text": t}); time.sleep(0.35)
                    self.do({"action": "key", "keys": "enter"})
        elif act == "uia_click": self._uia_click(a["name"])
        elif act == "window":
            hwnd = self.u32.GetForegroundWindow()
            if a["op"] == "close": self.u32.PostMessageW(hwnd, 0x0010, 0, 0)
            elif a["op"] == "minimize": self.u32.ShowWindow(hwnd, 6)
            elif a["op"] == "maximize": self.u32.ShowWindow(hwnd, 3)
        elif act == "wait": time.sleep(a.get("ms", 1000) / 1000)
        elif act == "screenshot":
            import mss  # optional dep, installed by install.bat
            with mss.mss() as s: s.shot(output=a.get("path", "freefall-shot.png"))
        elif act == "unknown": raise ValueError(f"unknown command: {a.get('text')}")
        else: raise ValueError(f"unsupported action {act}")
    def _uia_click(self, name):
        """Find a visible element by name via UI Automation (pywinauto) and click it."""
        from pywinauto import Desktop
        el = Desktop(backend="uia").window(active_only=False).child_window(title_re=f".*{re.escape(name)}.*", found_index=0)
        el.wait("visible", timeout=3); el.click_input()
    def _fly_companion(self, a):
        """Companion cursor flies to the click target (fire-and-forget:
        never blocks the ms execution path; FREEFALL_COMPANION=0 disables)."""
        import os
        if os.environ.get("FREEFALL_COMPANION") == "0":
            return
        try:
            import companion
            companion.companion().fly_to(a["x"], a["y"], a.get("label", ""))
        except Exception:
            pass
    def batch(self, actions):
        """Consecutive pure-input actions coalesce into ONE SendInput call;
        other actions (launch/uia/window/wait) flush the buffer in order."""
        out = []; pending = []; pending_idx = []
        def flush():
            if pending:
                for i in range(0, len(pending), 400):
                    self._send(pending[i:i + 400])
                pending.clear(); pending_idx.clear()
        for a in actions:
            t = time.perf_counter()
            try:
                inputs = self._inputs_for(a) if a["action"] in \
                    ("click", "move", "scroll", "type", "key") else None
                if inputs is not None:
                    if a["action"] in ("click", "move"):
                        self._fly_companion(a)
                    pending.extend(inputs); pending_idx.append(len(out))
                    out.append({**a, "ok": True, "error": None, "coalesced": True,
                                "ms": round((time.perf_counter() - t) * 1000, 3)})
                    continue
                flush(); self.do(a); ok, err = True, None
            except Exception as e:
                ok, err = False, str(e)
            out.append({**a, "ok": ok, "error": err,
                        "ms": round((time.perf_counter() - t) * 1000, 3)})
            if not ok:
                break
        try:
            flush()
        except Exception as e:
            for i in pending_idx:
                out[i]["ok"] = False; out[i]["error"] = str(e)
        return out

def execute_text(text: str, executor, confirmed: bool = False) -> dict:
    """Parse + risk-gate + execute. Returns timings; gated batches don't run."""
    t0 = time.perf_counter(); actions = parse(text); parse_ms = (time.perf_counter() - t0) * 1000
    r = risk(text)
    if r["requires_confirmation"] and not confirmed:
        return {"text": text, "actions": actions, "risk": r, "gated": True,
                "parse_ms": round(parse_ms, 3), "results": []}
    t1 = time.perf_counter(); results = executor.batch(actions)
    return {"text": text, "actions": actions, "risk": r, "gated": False,
            "parse_ms": round(parse_ms, 3), "exec_ms": round((time.perf_counter() - t1) * 1000, 3),
            "results": results}
