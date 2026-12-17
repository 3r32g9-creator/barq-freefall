"""Animated companion cursor + on-screen guide drawing (Skydive parity).

Skydive/Freefall show a companion cursor that flies to the target before
acting, and guide mode draws on the screen instead of executing. This module
does both on Windows with a click-through, always-on-top Tk overlay spanning
the whole virtual desktop (all monitors, negative coordinates included):

- fly_to(x, y, label): the companion glides along a curved, eased path
  (duration scales with distance, ~180-450 ms), then pulses a ring on the
  target. Execution waits for arrival only when asked (wait=True); the
  default fire-and-forget keeps the ms execution path untouched.
- draw(annotations): guide annotations -- circle / rect / arrow / label --
  rendered on the transparent overlay with a TTL, then auto-cleared.
  Annotations are pure data (see normalize_annotation) so the model can send
  them through MCP and tests can verify geometry without a display.

Headless/mock (non-Windows or FREEFALL_MOCK=1): everything is recorded in
`history` with computed paths, nothing is drawn. Stdlib only.
"""
import math, os, sys, threading, time

# ---------- pure geometry (unit-tested) ----------
def flight_path(x0, y0, x1, y1, fps=60):
    """Curved eased path from (x0,y0) to (x1,y1): list of (x, y, t_ms).

    Quadratic Bezier with a perpendicular bow (like a hand moving), ease-in-
    out cubic. Duration: 160 ms + 0.28 ms/px, capped 450 ms -- fast enough
    to feel instant, slow enough to follow with the eye.
    """
    dist = math.hypot(x1 - x0, y1 - y0)
    dur = min(450.0, 160.0 + 0.28 * dist) if dist > 4 else 0.0
    if dur == 0:
        return [(x1, y1, 0.0)]
    steps = max(2, int(dur / 1000 * fps))
    # control point: midpoint pushed perpendicular, bow shrinks with distance
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    bow = min(90.0, dist * 0.18)
    ux, uy = (-(y1 - y0) / dist, (x1 - x0) / dist) if dist else (0, 0)
    cx, cy = mx + ux * bow, my + uy * bow
    out = []
    for i in range(steps + 1):
        u = i / steps
        e = 4 * u ** 3 if u < 0.5 else 1 - (-2 * u + 2) ** 3 / 2  # easeInOutCubic
        x = (1 - e) ** 2 * x0 + 2 * (1 - e) * e * cx + e ** 2 * x1
        y = (1 - e) ** 2 * y0 + 2 * (1 - e) * e * cy + e ** 2 * y1
        out.append((round(x, 1), round(y, 1), round(dur * u, 1)))
    out[-1] = (x1, y1, round(dur, 1))
    return out

def normalize_annotation(a):
    """Validate/normalize one guide annotation dict from the model."""
    kind = str(a.get("kind") or a.get("type") or "circle").lower()
    if kind not in ("circle", "rect", "arrow", "label", "point"):
        raise ValueError(f"unknown annotation kind {kind}")
    out = {"kind": kind, "label": str(a.get("label") or a.get("text") or "")[:120],
           "color": str(a.get("color") or "#f59e0b"), "ttl_ms": int(a.get("ttl_ms") or 4000)}
    if kind in ("circle", "point", "label"):
        out["x"], out["y"] = int(a["x"]), int(a["y"])
        out["r"] = int(a.get("r") or (46 if kind == "circle" else 14))
    elif kind == "rect":
        x, y = int(a["x"]), int(a["y"])
        out.update(x=x, y=y, w=int(a.get("w") or 160), h=int(a.get("h") or 80))
    elif kind == "arrow":
        out.update(x=int(a["x"]), y=int(a["y"]),
                   x2=int(a.get("x2", a["x"] + 120)), y2=int(a.get("y2", a["y"] + 80)))
    return out

def annotations_for_actions(actions):
    """Guide mode: turn a planned batch into drawings (no execution)."""
    out = []
    for a in actions or []:
        act = a.get("action")
        if act in ("click", "move") and "x" in a:
            out.append({"kind": "circle", "x": a["x"], "y": a["y"],
                        "label": a.get("label") or ("اضغط هنا" if act == "click" else "")})
        elif act == "uia_click":
            out.append({"kind": "label", "x": a.get("x", 120), "y": a.get("y", 120),
                        "label": f"اضغط: {a.get('name','')}"})
        elif act == "type":
            out.append({"kind": "label", "x": a.get("x", 120), "y": a.get("y", 170),
                        "label": f"اكتب: {str(a.get('text',''))[:40]}"})
        elif act == "launch":
            out.append({"kind": "label", "x": 120, "y": 220,
                        "label": f"افتح: {a.get('target','')}"})
    return [normalize_annotation(x) for x in out]

# ---------- companion (draws on Windows, records elsewhere) ----------
class Companion:
    def __init__(self, mock=None):
        self.mock = (sys.platform != "win32" or os.environ.get("FREEFALL_MOCK") == "1") \
            if mock is None else mock
        self.pos = (80, 80)
        self.history = []          # every flight/drawing, for tests + audit
        self._root = None; self._canvas = None; self._origin = (0, 0)
        self._lock = threading.Lock()
        self._gen = 0              # cancels in-flight animation on new target

    # -- virtual desktop geometry (all monitors) --
    @staticmethod
    def virtual_desktop():
        if sys.platform == "win32" and os.environ.get("FREEFALL_MOCK") != "1":
            try:
                import ctypes
                u = ctypes.windll.user32
                return {"x": u.GetSystemMetrics(76), "y": u.GetSystemMetrics(77),
                        "w": u.GetSystemMetrics(78), "h": u.GetSystemMetrics(79)}
            except Exception:
                pass
        return {"x": -1920, "y": 0, "w": 3840, "h": 1080}  # mock dual-monitor

    def _ensure_window(self):
        if self.mock or self._root is not None:
            return
        import tkinter as tk
        vd = self.virtual_desktop(); self._origin = (vd["x"], vd["y"])
        root = tk.Tk(); root.overrideredirect(True); root.attributes("-topmost", True)
        root.geometry(f"{vd['w']}x{vd['h']}+{vd['x']}+{vd['y']}")
        try:  # magenta key = transparent + click-through on Windows
            root.attributes("-transparentcolor", "#ff00ff")
            root.configure(bg="#ff00ff")
            import ctypes
            hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
            ex = ctypes.windll.user32.GetWindowLongW(hwnd, -20)
            ctypes.windll.user32.SetWindowLongW(hwnd, -20, ex | 0x20 | 0x80000)  # TRANSPARENT|LAYERED
        except Exception:
            root.attributes("-alpha", 0.85); root.configure(bg="black")
        self._canvas = tk.Canvas(root, bg=root.cget("bg"), highlightthickness=0)
        self._canvas.pack(fill="both", expand=True)
        self._root = root
        threading.Thread(target=root.mainloop, daemon=True).start()

    def _xy(self, x, y):
        return x - self._origin[0], y - self._origin[1]

    def fly_to(self, x, y, label="", wait=False):
        """Glide the companion to (x, y) and pulse. Returns flight info."""
        path = flight_path(self.pos[0], self.pos[1], int(x), int(y))
        dur = path[-1][2]
        rec = {"kind": "fly", "to": [int(x), int(y)], "label": label,
               "duration_ms": dur, "frames": len(path), "ts": time.time()}
        with self._lock:
            self.history.append(rec); self.pos = (int(x), int(y)); self._gen += 1
            gen = self._gen
        if not self.mock:
            self._ensure_window()
            t = threading.Thread(target=self._animate, args=(path, label, gen), daemon=True)
            t.start()
            if wait:
                t.join(timeout=dur / 1000 + 0.6)
        elif wait:
            pass  # mock: no real delay, path math is the product
        return rec

    def _animate(self, path, label, gen):
        c = self._canvas
        if c is None:
            return
        t0 = time.perf_counter()
        for (x, y, t_ms) in path:
            if gen != self._gen:
                return
            wait_s = t0 + t_ms / 1000 - time.perf_counter()
            if wait_s > 0:
                time.sleep(wait_s)
            cx, cy = self._xy(x, y)
            def draw(cx=cx, cy=cy):
                c.delete("companion")
                c.create_oval(cx - 16, cy - 16, cx + 16, cy + 16,
                              outline="#38bdf8", width=3, tags="companion")
                c.create_polygon(cx, cy, cx + 18, cy + 18, cx + 7, cy + 18,
                                 cx + 11, cy + 28, cx + 6, cy + 30, cx + 2, cy + 20,
                                 cx - 4, cy + 26, fill="#f9fafb", outline="#111827",
                                 tags="companion")
                if label:
                    c.create_text(cx + 24, cy - 22, text=label, anchor="w",
                                  fill="#f9fafb", font=("Segoe UI", 12, "bold"),
                                  tags="companion")
            try:
                self._root.after(0, draw)
            except Exception:
                return
        for r in (20, 30, 42):  # arrival pulse
            if gen != self._gen:
                return
            cx, cy = self._xy(path[-1][0], path[-1][1])
            try:
                self._root.after(0, lambda r=r: (c.delete("pulse"),
                    c.create_oval(cx - r, cy - r, cx + r, cy + r,
                                  outline="#f59e0b", width=3, tags="pulse")))
            except Exception:
                return
            time.sleep(0.07)
        try:
            self._root.after(900, lambda: c.delete("pulse"))
        except Exception:
            pass

    def draw(self, annotations, ttl_ms=None):
        """Guide drawing: render annotations on the overlay, auto-clear."""
        anns = [normalize_annotation(a) for a in annotations or []]
        rec = {"kind": "guide", "annotations": anns, "ts": time.time()}
        with self._lock:
            self.history.append(rec)
        if anns and not self.mock:
            self._ensure_window()
            ttl = ttl_ms or max(a["ttl_ms"] for a in anns)
            def render():
                c = self._canvas; c.delete("guide")
                for a in anns:
                    col = a["color"]
                    if a["kind"] in ("circle", "point"):
                        x, y = self._xy(a["x"], a["y"]); r = a["r"]
                        c.create_oval(x - r, y - r, x + r, y + r, outline=col,
                                      width=4, tags="guide")
                    elif a["kind"] == "rect":
                        x, y = self._xy(a["x"], a["y"])
                        c.create_rectangle(x, y, x + a["w"], y + a["h"],
                                           outline=col, width=4, tags="guide")
                    elif a["kind"] == "arrow":
                        x, y = self._xy(a["x"], a["y"]); x2, y2 = self._xy(a["x2"], a["y2"])
                        c.create_line(x, y, x2, y2, fill=col, width=4,
                                      arrow="last", tags="guide")
                    if a["label"]:
                        lx, ly = self._xy(a["x"], a["y"])
                        c.create_text(lx, ly - a.get("r", 20) - 18, text=a["label"],
                                      fill="#f9fafb", font=("Segoe UI", 13, "bold"),
                                      tags="guide")
                self._root.after(ttl, lambda: c.delete("guide"))
            try:
                self._root.after(0, render)
            except Exception:
                pass
        # companion visits the first target so the eye lands there
        if anns:
            self.fly_to(anns[0]["x"], anns[0]["y"], anns[0].get("label", ""))
        return rec

    def hide(self):
        with self._lock:
            self._gen += 1
        if self._root is not None:
            try:
                self._root.after(0, lambda: self._canvas.delete("all"))
            except Exception:
                pass

_companion = None
def companion():
    global _companion
    if _companion is None:
        _companion = Companion()
    return _companion
