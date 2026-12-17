"""Freefall Plus floating overlay (always on top) — any-LLM-brained.

Speak or type -> local STT -> chosen brain (Antigravity/Claude/Codex/
ChatGPT/Gemini/Ollama/... via brain.py, draws on that model usage)
understands/plans -> Freefall executes in ms. No standalone smart mode:
without an LLM it cannot understand goals like "افتح المتصفح وابحث عن...".
Choose the brain: python setup_brain.py --provider NAME (see MODELS.md).
Run: python overlay.py [--model large-v3-turbo] [--brain NAME] [--mock]
"""
import argparse, os, sys, threading, tkinter as tk
from brain import ask_brain, load_config, provider_info, PROVIDERS
from addressing import Addressing

STATES = {"idle": ("جاهز — اتكلم", "#22c55e"), "listening": ("بيسمعك…", "#eab308"),
          "thinking": ("النموذج بيفهم وينفّذ…", "#38bdf8"),
          "done": ("تمام ✓", "#22c55e"), "error": ("حصلت مشكلة", "#ef4444")}

class Overlay:
    def __init__(self, model="large-v3-turbo", mock=False, brain=None):
        self.model, self.mock, self.stt, self.busy = model, mock, None, False
        self.cfg = load_config()
        if brain:
            self.cfg["provider"] = brain
        if mock:
            self.cfg["provider"] = "mock"
        try:
            self.brain_label = PROVIDERS[provider_info(self.cfg)[0]]["label"]
        except Exception:
            self.brain_label = str(self.cfg.get("provider"))
        self.root = tk.Tk()
        self.root.title("Freefall Plus")
        self.root.attributes("-topmost", True)
        self.root.overrideredirect(True)
        self.root.configure(bg="#111827")
        w, h = 420, 168
        sw = self.root.winfo_screenwidth()
        self.root.geometry(f"{w}x{h}+{sw - w - 24}+24")
        self.dot = tk.Label(self.root, text="●", fg=STATES["idle"][1], bg="#111827", font=("Segoe UI", 16))
        self.dot.place(x=14, y=10)
        self.status = tk.Label(self.root, text=STATES["idle"][0], fg="#f9fafb", bg="#111827",
                               font=("Segoe UI", 12, "bold"), anchor="w")
        self.status.place(x=42, y=13)
        self.last = tk.Label(self.root, text=f"العقل: {self.brain_label} — غيّره بـsetup_brain.py",
                             fg="#9ca3af", bg="#111827", font=("Segoe UI", 9), anchor="w", wraplength=390, justify="left")
        self.last.place(x=14, y=44)
        self.entry = tk.Entry(self.root, font=("Segoe UI", 11), bg="#1f2937", fg="#f9fafb",
                              insertbackground="#f9fafb", relief="flat")
        self.entry.place(x=14, y=92, width=292, height=32)
        self.entry.bind("<Return>", lambda e: self.submit_text())
        self.mic = tk.Button(self.root, text="🎙 اتكلم", command=self.listen, bg="#2563eb", fg="white",
                             font=("Segoe UI", 11, "bold"), relief="flat")
        self.mic.place(x=314, y=92, width=92, height=32)
        tk.Button(self.root, text="✕", command=self.root.destroy, bg="#111827", fg="#9ca3af",
                  relief="flat", font=("Segoe UI", 11)).place(x=388, y=6, width=24, height=24)
        self.mode = os.environ.get("FREEFALL_MODE", "drive")
        self.mode_btn = tk.Button(self.root, text="الوضع: تنفيذ", command=self.cycle_mode,
                                  bg="#1f2937", fg="#f9fafb", relief="flat", font=("Segoe UI", 9))
        self.mode_btn.place(x=14, y=130, width=110, height=24)
        try:
            from screen import ScreenWatcher
            self.watcher = ScreenWatcher(250)
            self.watcher.start()  # continuous change-gated screen perception
        except Exception:
            self.watcher = None
        tk.Label(self.root, text="اسحب من هنا · الفهم والتخطيط للنموذج المختار · التنفيذ Freefall بالمللي ثانية",
                 fg="#6b7280", bg="#111827", font=("Segoe UI", 8)).place(x=14, y=136)
        for widget in (self.root, self.status, self.dot):
            widget.bind("<ButtonPress-1>", self._drag_start)
            widget.bind("<B1-Motion>", self._drag_move)
        self.gen = 0  # barge-in generation: stale brain results are dropped
        self.addressing = Addressing()  # only act when speech is directed at us
        self.root.after(400, self.listen)  # streaming listener, starts now

    def cycle_mode(self):
        order = ["drive", "dry-run", "guide"]
        labels = {"drive": "الوضع: تنفيذ", "dry-run": "الوضع: تجريبي", "guide": "الوضع: إرشاد"}
        self.mode = order[(order.index(self.mode) + 1) % 3]
        os.environ["FREEFALL_MODE"] = self.mode
        self.mode_btn.config(text=labels[self.mode])

    def _drag_start(self, e): self._dx, self._dy = e.x, e.y
    def _drag_move(self, e):
        self.root.geometry(f"+{self.root.winfo_x() + e.x - self._dx}+{self.root.winfo_y() + e.y - self._dy}")

    def set_state(self, state, detail=None):
        text, color = STATES[state]
        self.root.after(0, lambda: (self.status.config(text=text), self.dot.config(fg=color),
                                    detail and self.last.config(text=detail)))

    def submit_text(self):
        text = self.entry.get().strip()
        if text and not self.busy:
            self.entry.delete(0, "end")
            self.addressing.note_addressed()
            threading.Thread(target=self.handle, args=(text,), daemon=True).start()

    def listen(self):
        """Streaming voice: live partial captions while speaking, adaptive
        endpoint, barge-in cancels the in-flight turn. Falls back to the
        one-shot listener if streaming deps are missing."""
        if getattr(self, "_streaming", False):
            return
        self._streaming = True
        threading.Thread(target=self._stream, daemon=True).start()

    def _stream(self):
        try:
            from voice import LocalSTT
            from voice_stream import StreamingListener
            if self.stt is None:
                self.set_state("thinking", "بيحمّل نموذج الصوت المحلي…")
                self.stt = LocalSTT(self.model)
            self.set_state("listening")
            def on_partial(committed, latest):
                self.set_state("listening", latest or committed)
            def on_barge_in():
                self.gen += 1  # cancel stale turn
                self.busy = False
                self.set_state("listening", "تمام، سامعك…")
            def on_final(text, timings, warm):
                directed, command = self.addressing.check(text)
                if not directed:
                    self.set_state("listening", "سمعت كلام مش موجه لي — مش هنفذ حاجة. ناديني: يا رع…")
                    return
                self.handle(command or text)
            StreamingListener(self.stt, on_partial=on_partial,
                              on_barge_in=on_barge_in, on_final=on_final,
                              busy_fn=lambda: self.busy).run()
        except Exception as e:
            self._streaming = False
            self.set_state("error", f"الصوت: {e}")

    def reply_written(self, msg):
        """Replies are written on the laptop overlay, never spoken."""
        self.set_state("done", msg[:300])

    def handle(self, text, directed=True):
        if not directed:
            return  # speech to someone else: do nothing at all
        self.busy = True
        gen = self.gen
        try:
            self.set_state("thinking", f"سمعت: {text}")
            result = ask_brain(text, cfg=self.cfg)
            if gen != self.gen:
                return  # barged in: user already gave a newer command
            detail = result.get("response") or result.get("error") or result.get("stderr") or ""
            if result.get("ms"):
                detail += f"  ({result['ms']}ms شامل فهم {self.brain_label}؛ تنفيذ Freefall مللي ثوانٍ)"
            self.set_state("done" if result.get("ok") else "error", detail[:300])
        finally:
            if gen == self.gen:
                self.busy = False
                self.set_state("listening")

    def run(self):
        self.root.mainloop()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="large-v3-turbo")
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--brain", default=None, help="antigravity|claude-code|codex|gemini-cli|openai|anthropic|openai-compatible|ollama")
    args = ap.parse_args()
    Overlay(args.model, args.mock, brain=args.brain).run()

if __name__ == "__main__":
    main()
