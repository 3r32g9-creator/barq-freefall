import json, math, os, struct, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["FREEFALL_MOCK"] = "1"
import companion, screen, mcp_server
from voice_stream import LocalAgreement, AdaptiveEndpointer, Speculator

def frame(rms, ms=20):
    n = 16000 * ms // 1000
    v = int(rms * 32768)
    return struct.pack(f"<{n}h", *([v] * n))

def test_flight_path():
    p = companion.flight_path(0, 0, 1000, 500)
    assert p[0][2] == 0 and p[-1][:2] == (1000, 500)
    assert 160 < p[-1][2] <= 450, p[-1]
    ts = [t for _, _, t in p]
    assert ts == sorted(ts) and len(p) >= 10
    # curved: some midpoint is off the straight line
    assert any(abs(y - x / 2) > 5 for x, y, _ in p[2:-2])
    assert companion.flight_path(5, 5, 6, 6)[-1][2] == 0  # already there
    far = companion.flight_path(-1900, 0, 1900, 1000)
    assert far[-1][2] <= 450  # cross-monitor flight still capped

def test_companion_mock_and_guide():
    c = companion.Companion(mock=True)
    rec = c.fly_to(475, 98, "ابحث", wait=True)
    assert rec["to"] == [475, 98] and c.pos == (475, 98)
    anns = companion.annotations_for_actions(
        [{"action": "click", "x": 475, "y": 98},
         {"action": "type", "text": "مرحبا"},
         {"action": "launch", "target": "chrome.exe"}])
    assert [a["kind"] for a in anns] == ["circle", "label", "label"]
    drawn = c.draw([{"kind": "rect", "x": -1800, "y": 100, "w": 300, "h": 120,
                     "label": "هنا"}])
    assert drawn["annotations"][0]["x"] == -1800  # secondary monitor coords
    assert c.pos == (-1800, 100)  # companion flew to the guide target
    try:
        companion.normalize_annotation({"kind": "scribble", "x": 1, "y": 2})
        raise AssertionError("bad kind accepted")
    except ValueError:
        pass

def test_multi_monitor():
    mons = screen.list_monitors()
    assert len(mons) == 3 and mons[0]["virtual"] and mons[1]["primary"]
    assert screen.monitor_at(-1000, 500)["index"] == 2
    assert screen.monitor_at(1000, 500)["index"] == 1
    assert screen.monitor_at(99999, 500) is None
    obs = screen.observe(force=True, monitor=2)
    assert obs["monitor"]["index"] == 2 and len(obs["monitors"]) == 3
    # image point -> virtual pixels: centre of secondary screen image
    x, y = screen.image_to_screen(obs["width"] // 2, obs["height"] // 2, obs)
    assert -1920 <= x < 0 and 0 <= y < 1080, (x, y)
    r = mcp_server.call_tool("freefall_monitors", {})
    assert len(r["monitors"]) == 3

def test_guide_mode_draws():
    os.environ["FREEFALL_MODE"] = "guide"
    r = mcp_server.call_tool("freefall_execute_actions",
                             {"actions": [{"action": "click", "x": 475, "y": 98}]})
    assert r["mode"] == "guide" and r["results"] == []
    assert r["drawn"]["annotations"][0]["kind"] == "circle"
    os.environ["FREEFALL_MODE"] = "drive"
    g = mcp_server.call_tool("freefall_guide",
                             {"annotations": [{"kind": "arrow", "x": 10, "y": 10,
                                               "x2": 200, "y2": 90, "label": "دوس"}]})
    assert g["annotations"][0]["kind"] == "arrow"
    f = mcp_server.call_tool("freefall_companion", {"x": 300, "y": 200, "label": "هنا"})
    assert f["to"] == [300, 200]

def test_streaming_logic():
    la = LocalAgreement()
    c1, _ = la.feed("افتح المتصفح")
    c2, latest = la.feed("افتح المتصفح وابحث")
    c3, latest = la.feed("افتح المتصفح وابحث عن كورس")
    assert c1 == "" and c2 == "افتح المتصفح" and c3 == "افتح المتصفح وابحث"
    assert latest.endswith("كورس")
    # adaptive endpoint: long+stable -> 180ms; short -> safe 280ms
    ep = AdaptiveEndpointer(); ep.transcript_stable = True
    ended_at = None
    for i in range(50):  # 1000 ms speech
        assert not ep.feed(frame(0.2))
    for i in range(20):
        if ep.feed(frame(0.0)):
            ended_at = (i + 1) * 20; break
    assert ended_at == 180, ended_at
    ep2 = AdaptiveEndpointer()
    for i in range(15):  # 300 ms speech, unstable
        ep2.feed(frame(0.2))
    ended2 = None
    for i in range(20):
        if ep2.feed(frame(0.0)):
            ended2 = (i + 1) * 20; break
    assert ended2 == 280, ended2

def test_speculator():
    sp = Speculator(observe_fn=lambda: {"changed": False})
    e = sp.speculate("افتح المتصفح")
    assert e["parsed"]["actions"][0]["action"] == "launch"
    assert sp.take("افتح المتصفح وابحث عن كذا") is e  # prefix hit
    assert sp.hits == 1 and sp.speculate("افتح المتصفح") is e  # cached

def test_speed_primitives():
    # sampled frame hash vs full sha256 on a 2 MB frame
    import hashlib
    data = os.urandom(2_000_000)
    t = time.perf_counter()
    for _ in range(50):
        screen.frame_hash(data)
    sampled = (time.perf_counter() - t) / 50 * 1000
    t = time.perf_counter()
    for _ in range(50):
        hashlib.sha256(data).hexdigest()
    full = (time.perf_counter() - t) / 50 * 1000
    assert sampled < full, (sampled, full)
    # companion path math is sub-ms
    t = time.perf_counter()
    for _ in range(200):
        companion.flight_path(0, 0, 1500, 800)
    assert (time.perf_counter() - t) / 200 * 1000 < 1.0

if __name__ == "__main__":
    test_flight_path(); test_companion_mock_and_guide(); test_multi_monitor()
    test_guide_mode_draws(); test_streaming_logic(); test_speculator()
    test_speed_primitives()
    print("parity2 tests OK")
