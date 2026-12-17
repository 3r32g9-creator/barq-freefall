import sys, time, struct, math
sys.path.insert(0, "..")
sys.path.insert(0, ".")
from freefall_win import parse, risk, execute_text, MockExecutor, is_yes
from voice import Endpointer

def check(text, expected):
    got = parse(text)
    assert got == expected, f"{text!r}\n got={got}\n exp={expected}"

check("افتح المفكرة", [{"action": "launch", "target": "notepad.exe"}])
check("open chrome", [{"action": "launch", "target": "chrome.exe"}])
check("افتح المفكرة ثم اكتب مرحبا فرج وبعدين دوس انتر",
      [{"action": "launch", "target": "notepad.exe"},
       {"action": "type", "text": "مرحبا فرج"},
       {"action": "key", "keys": "enter"}])
check("اضغط على حفظ", [{"action": "uia_click", "name": "حفظ"}])
check("click Save", [{"action": "uia_click", "name": "Save"}])
check("اضغط 500 300", [{"action": "click", "x": 500, "y": 300}])
check("انزل", [{"action": "scroll", "dy": -600}])
check("انسخ ثم الصق", [{"action": "key", "keys": "ctrl+c"}, {"action": "key", "keys": "ctrl+v"}])
check("اقفل النافذة", [{"action": "window", "op": "close"}])
check("احفظ", [{"action": "key", "keys": "ctrl+s"}])
assert parse("ابحث عن كورس انجليزي")[0]["target"].startswith("https://www.google.com/search?q=")
assert parse("كلام مش مفهوم خالص")[0]["action"] == "unknown"

# risk gates
assert risk("احذف الملف")["requires_confirmation"]
assert risk("ادفع الفاتورة")["requires_confirmation"]
assert risk("ابعت الإيميل")["requires_confirmation"]
assert not risk("افتح المفكرة واكتب مرحبا")["requires_confirmation"]
ex = MockExecutor()
r = execute_text("احذف كل حاجة", ex)
assert r["gated"] and ex.done == [], "gated batch must not execute"
r = execute_text("افتح المفكرة ثم اكتب مرحبا ثم دوس انتر", ex)
assert not r["gated"] and len(ex.done) == 3 and r["exec_ms"] < 50
assert is_yes("أيوه نفذ") and is_yes("yes") and not is_yes("لا")

# endpointer on synthetic audio: 0.6s tone + silence -> ends after ~280ms silence
ep = Endpointer(); ended_at = None
tone = b"".join(struct.pack("<h", int(12000 * math.sin(2 * math.pi * 440 * i / 16000))) for i in range(320))
silence = b"\x00\x00" * 320
for i in range(30):
    assert not ep.feed(tone)
for i in range(30):
    if ep.feed(silence):
        ended_at = (i + 1) * 20; break
assert ended_at is not None and 260 <= ended_at <= 320, ended_at

# parse speed: 1000 parses
cmds = ["افتح المفكرة ثم اكتب مرحبا فرج وبعدين دوس انتر", "اضغط على حفظ", "open chrome then type hello"]
t = time.perf_counter()
for _ in range(1000):
    for c in cmds: parse(c)
per = (time.perf_counter() - t) * 1000 / 3000
print(f"ALL TESTS PASS · parse {per:.3f} ms/command · endpoint after {ended_at} ms silence")
assert per < 1.0
