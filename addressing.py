"""Addressing detection: execute only when speech is directed at Freefall.

Directed = wake name at/near start ("يا رع افتح...", "رع، افتح", "freefall open"),
or a follow-up within the conversation window after an addressed turn
(so confirmations like "نعم" and "وكمان اقفل ده" work without repeating
the name). Speech to someone else (no wake name, outside window) is
ignored completely -- no execution, no reply.
"""
from __future__ import annotations
import re, time

WAKE = ["يا رع", "رع", "يا فريفول", "فريفول", "freefall", "hey freefall", "يا مساعد"]
WINDOW_S = 25.0

class Addressing:
    def __init__(self, wake=None, window_s=WINDOW_S, clock=time.monotonic):
        self.wake = wake or WAKE
        self.window_s, self.clock = window_s, clock
        self.last_addressed = None
    def check(self, text: str) -> tuple[bool, str]:
        """Return (directed, command_without_wake_name)."""
        t = (text or "").strip()
        low = t.lower()
        for w in sorted(self.wake, key=len, reverse=True):
            # wake name at start (allow punctuation) or "يا X" anywhere early
            m = re.match(rf"^\s*{re.escape(w)}\b[\s,،:.!؟-]*", low)
            if m:
                self.last_addressed = self.clock()
                return True, t[m.end():].strip()
        if self.last_addressed is not None and self.clock() - self.last_addressed <= self.window_s:
            self.last_addressed = self.clock()
            return True, t
        return False, t
    def note_addressed(self):
        self.last_addressed = self.clock()
