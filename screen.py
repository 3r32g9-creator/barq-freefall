"""Screen perception for Freefall Plus (the Skydive/Freefall 'eyes').

Continuous, change-gated capture: a watcher thread grabs frames, hashes
them, and only keeps/sends a frame when the screen actually changed
(like upstream Freefall's FrameGate). observe() returns one bundle:
timestamped downscaled PNG (base64) + the foreground window's UI
Automation element table (name/type/rect/centre) so the linked model
can ground clicks by name or coordinates and verify results.

Windows capture via mss; anywhere else (or FREEFALL_MOCK=1) a synthetic
PNG is produced so the whole loop is testable offline. Stdlib only,
Pillow used opportunistically for downscaling when present.
"""
import base64, hashlib, io, os, struct, sys, threading, time, zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
SHOT_PATH = HERE / "freefall-screen.png"

def _png(width, height, rgb_rows):
    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xffffffff)
    raw = b"".join(b"\x00" + row for row in rgb_rows)
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))

def synthetic_png(width=640, height=400, seed=0):
    rows = []
    for y in range(height):
        row = bytearray()
        for x in range(width):
            row += bytes(((x + seed) % 256, (y * 255 // max(height, 1)), 180))
        rows.append(bytes(row))
    return _png(width, height, rows)

# ---------- multi-monitor ----------
_mon_cache = {"ts": 0.0, "data": None}
def list_monitors(max_age_ms=2000):
    """All displays: [{index, x, y, w, h, primary}]. Index 0 = whole virtual
    desktop (all monitors stitched, mss convention); 1..n = physical screens.
    Coordinates are virtual-desktop pixels (secondary screens can be negative).
    Cached 2 s (display topology rarely changes; mss enum is not free).
    """
    now = time.time()
    if _mon_cache["data"] is not None and (now - _mon_cache["ts"]) * 1000 <= max_age_ms:
        return _mon_cache["data"]
    data = _list_monitors_uncached()
    _mon_cache.update(ts=now, data=data)
    return data

def _list_monitors_uncached():
    if sys.platform == "win32" and os.environ.get("FREEFALL_MOCK") != "1":
        try:
            import mss
            with mss.mss() as s:
                mons = s.monitors
            out = []
            for i, m in enumerate(mons):
                out.append({"index": i, "x": m["left"], "y": m["top"],
                            "w": m["width"], "h": m["height"],
                            "primary": i == 1, "virtual": i == 0})
            return out
        except Exception:
            pass
    return [{"index": 0, "x": -1920, "y": 0, "w": 3840, "h": 1080,
             "primary": False, "virtual": True},
            {"index": 1, "x": 0, "y": 0, "w": 1920, "h": 1080,
             "primary": True, "virtual": False},
            {"index": 2, "x": -1920, "y": 0, "w": 1920, "h": 1080,
             "primary": False, "virtual": False}]

def monitor_at(x, y, monitors=None):
    """Physical monitor containing virtual point (x, y), or None."""
    for m in (monitors or list_monitors())[1:]:
        if m["x"] <= x < m["x"] + m["w"] and m["y"] <= y < m["y"] + m["h"]:
            return m
    return None

def image_to_screen(ix, iy, obs):
    """Map a point in the (downscaled) observed image back to virtual-desktop
    pixels the executor clicks. obs carries monitor rect + image size."""
    mon = obs.get("monitor") or {"x": 0, "y": 0, "w": obs.get("width", 1),
                                  "h": obs.get("height", 1)}
    sx = mon["w"] / max(obs.get("width", mon["w"]), 1)
    sy = mon["h"] / max(obs.get("height", mon["h"]), 1)
    return round(mon["x"] + ix * sx), round(mon["y"] + iy * sy)

_thread = threading.local()
def _mss():
    """Reuse one mss handle per thread (recreating it costs ~10-30 ms)."""
    if not hasattr(_thread, "sct"):
        import mss
        _thread.sct = mss.mss()
    return _thread.sct

def capture_png(max_width=1280, monitor=1, fmt="jpeg"):
    """Return (bytes, width, height, monitor_rect, mime).

    Speed: persistent mss handle, JPEG q72 instead of PNG when Pillow is
    present (several x faster to encode + smaller payload for the model),
    downscale to max_width. monitor=0 captures the whole virtual desktop.
    """
    mons = list_monitors()
    mon = next((m for m in mons if m["index"] == monitor), mons[1] if len(mons) > 1 else mons[0])
    if sys.platform == "win32" and os.environ.get("FREEFALL_MOCK") != "1":
        s = _mss()
        shot = s.grab(s.monitors[mon["index"]])
        w, h = shot.size
        try:
            from PIL import Image
            img = Image.frombytes("RGB", shot.size, shot.rgb)
            if img.width > max_width:
                img = img.resize((max_width, round(img.height * max_width / img.width)),
                                 Image.BILINEAR)
            buf = io.BytesIO()
            if fmt == "jpeg":
                img.save(buf, "JPEG", quality=72)
                return buf.getvalue(), img.width, img.height, mon, "image/jpeg"
            img.save(buf, "PNG", optimize=False)
            return buf.getvalue(), img.width, img.height, mon, "image/png"
        except Exception:
            png = __import__("mss").tools.to_png(shot.rgb, shot.size)
            return png, w, h, mon, "image/png"
    png = synthetic_png()
    return png, 640, 400, mon, "image/png"

def frame_hash(data):
    """Sampled hash: first/middle/last 8 KB only -- full sha256 of a large
    frame was pure overhead in the watcher loop; change detection does not
    need cryptographic coverage."""
    n = len(data)
    sample = data[:8192] + data[n // 2:n // 2 + 8192] + data[-8192:] if n > 24576 else data
    return hashlib.sha256(sample).hexdigest()[:16]

class FrameGate:
    """Only pass frames that changed enough (upstream FrameGate idea)."""
    def __init__(self, min_interval_ms=80):
        self.last_hash = None; self.last_ts = 0.0
        self.min_interval_ms = min_interval_ms
        self.seen = 0; self.passed = 0
    def check(self, png, now=None):
        now = time.time() if now is None else now
        self.seen += 1
        h = frame_hash(png)
        changed = h != self.last_hash
        due = (now - self.last_ts) * 1000 >= self.min_interval_ms
        if changed and (due or self.last_hash is None):
            self.last_hash = h; self.last_ts = now; self.passed += 1
            return True, h
        return False, h

_el_cache = {"ts": 0.0, "data": None}
def elements(limit=80, max_age_ms=300):
    """Foreground-window UIA element table (Windows); [] elsewhere.
    Cached 300 ms: UIA tree walks are the slowest perception step."""
    now = time.time()
    if _el_cache["data"] is not None and (now - _el_cache["ts"]) * 1000 <= max_age_ms:
        return _el_cache["data"]
    data = _elements_uncached(limit)
    _el_cache.update(ts=now, data=data)
    return data

def _elements_uncached(limit=80):
    if sys.platform != "win32" or os.environ.get("FREEFALL_MOCK") == "1":
        return [{"name": "بحث", "type": "Edit", "rect": [100, 80, 420, 116], "center": [260, 98]},
                {"name": "ابحث", "type": "Button", "rect": [430, 80, 520, 116], "center": [475, 98]}]
    try:
        from pywinauto import Desktop
        win = Desktop(backend="uia").window(active_only=True)
        out = []
        for el in win.descendants():
            try:
                name = (el.window_text() or "").strip()
                r = el.rectangle()
                if not name or r.width() <= 0 or r.height() <= 0:
                    continue
                out.append({"name": name[:80], "type": el.friendly_class_name(),
                            "rect": [r.left, r.top, r.right, r.bottom],
                            "center": [(r.left + r.right) // 2, (r.top + r.bottom) // 2]})
                if len(out) >= limit:
                    break
            except Exception:
                continue
        return out
    except Exception:
        return []

def active_window_title():
    if sys.platform != "win32":
        return "Mock Window"
    try:
        import ctypes
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        buf = ctypes.create_unicode_buffer(256)
        ctypes.windll.user32.GetWindowTextW(hwnd, buf, 256)
        return buf.value
    except Exception:
        return ""

_gate = FrameGate()
_latest = {"png": None, "hash": None, "ts": 0.0, "w": 0, "h": 0}
_lock = threading.Lock()

def observe(include_image=True, force=False, monitor=1, max_age_ms=150):
    """One perception bundle for the model. Change-gated: unchanged
    screens report changed=false and skip the image payload. A watcher
    frame younger than max_age_ms is reused instead of recapturing."""
    now = time.time()
    with _lock:
        fresh = (_latest["png"] is not None and not force
                 and (now - _latest["ts"]) * 1000 <= max_age_ms
                 and _latest.get("monitor", 1) == monitor)
        cached = dict(_latest) if fresh else None
    if cached:
        png, w, h = cached["png"], cached["w"], cached["h"]
        mon = cached.get("mon") or list_monitors()[1]
        mime = cached.get("mime", "image/png")
        passed, fh = _gate.check(png)
        changed = passed
    else:
        png, w, h, mon, mime = capture_png(monitor=monitor)
        passed, fh = _gate.check(png)
        changed = passed or force
        with _lock:
            _latest.update(png=png, hash=fh, ts=time.time(), w=w, h=h,
                           monitor=monitor, mon=mon, mime=mime)
    if not cached:  # watcher/capture already persisted this frame
        try:
            SHOT_PATH.write_bytes(png)
        except Exception:
            pass
    out = {"ts": round(time.time(), 3), "width": w, "height": h,
           "changed": changed, "frame_hash": fh,
           "active_window": active_window_title(),
           "elements": elements(), "image_path": str(SHOT_PATH),
           "monitor": mon, "monitors": list_monitors()}
    if include_image and changed:
        out["image_b64"] = base64.b64encode(png).decode()
        out["mime"] = mime
    return out

class ScreenWatcher(threading.Thread):
    """Continuous perception: poll, keep only changed frames."""
    def __init__(self, interval_ms=120, on_change=None, monitor=1):
        super().__init__(daemon=True)
        self.interval = interval_ms / 1000
        self.on_change = on_change
        self.gate = FrameGate(min_interval_ms=interval_ms)
        self.monitor = monitor
        self.stop_flag = threading.Event()
        self.frames = 0; self.changes = 0
    def run(self):
        while not self.stop_flag.is_set():
            png, w, h, mon, mime = capture_png(monitor=self.monitor)
            self.frames += 1
            passed, fh = self.gate.check(png)
            if passed:
                self.changes += 1
                with _lock:
                    _latest.update(png=png, hash=fh, ts=time.time(), w=w, h=h, monitor=self.monitor, mon=mon, mime=mime)
                if self.on_change:
                    self.on_change({"hash": fh, "w": w, "h": h, "ts": time.time()})
            self.stop_flag.wait(self.interval)
    def stop(self):
        self.stop_flag.set()
