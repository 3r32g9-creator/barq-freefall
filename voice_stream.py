"""Streaming local voice (realtime feel, no cloud, no realtime model).

Skydive streams speech through a realtime model. We get the same *feel*
locally, faster end-to-end for commands:

- Partial transcripts WHILE you speak: every ~320 ms of new speech the
  growing utterance is re-decoded (faster-whisper, beam=1) and a
  LocalAgreement-2 stabilizer commits the prefix two consecutive decodes
  agree on -- the overlay shows live text, like realtime captions.
- Speculation: each newly committed prefix is pre-parsed and the screen is
  pre-observed in the background, so at endpoint the final dispatch has
  ~zero cold work left (parse/observe already done).
- Adaptive endpoint: 180 ms of silence ends the utterance once speech is
  long + stable (vs 280 ms before, ~500 ms in voice-agent benches);
  short/unstable speech keeps the safe 280 ms.
- Barge-in: speech starting while the brain is thinking / TTS is speaking
  fires on_barge_in immediately; the overlay cancels the stale turn.

Pure logic (stabilizer, adaptive endpointer, speculation cache) is
unit-tested on synthetic audio/text; mic + whisper only run on the PC.
"""
import threading, time
from voice import Endpointer, RATE

def _words(s):
    return (s or "").strip().split()

class LocalAgreement:
    """Commit the longest prefix two consecutive partial decodes agree on."""
    def __init__(self):
        self.prev = []; self.committed = []; self.latest = ""
    def feed(self, partial):
        w = _words(partial); self.latest = (partial or "").strip()
        agree = 0
        for a, b in zip(self.prev, w):
            if a != b:
                break
            agree += 1
        if agree > len(self.committed):
            self.committed = w[:agree]
        self.prev = w
        return " ".join(self.committed), self.latest
    @property
    def stable(self):
        return bool(self.committed) and len(self.committed) >= max(1, len(self.prev) - 1)

class AdaptiveEndpointer(Endpointer):
    """180 ms endpoint when speech is long and the transcript is stable."""
    def __init__(self, fast_ms=180, safe_ms=280, **kw):
        super().__init__(silence_ms=safe_ms, **kw)
        self.fast_ms, self.safe_ms = fast_ms, safe_ms
        self.transcript_stable = False
    def feed(self, pcm16, frame_ms=20):
        self.silence_ms = self.fast_ms if (self.speech_ms >= 800
                                           and self.transcript_stable) else self.safe_ms
        return super().feed(pcm16, frame_ms)

class Speculator:
    """Pre-parse + pre-observe on committed partials; final dispatch is warm."""
    def __init__(self, parse_fn=None, observe_fn=None):
        self._parse = parse_fn; self._observe = observe_fn
        self.cache = {}; self.hits = 0; self.runs = 0
        self._lock = threading.Lock()
    def _do_parse(self, text):
        if self._parse is None:
            from freefall_win import parse, risk
            return {"actions": parse(text), "risk": risk(text)}
        return self._parse(text)
    def speculate(self, committed_text):
        text = (committed_text or "").strip()
        if len(text) < 3:
            return None
        with self._lock:
            if text in self.cache:
                return self.cache[text]
        t = time.perf_counter()
        entry = {"text": text, "parsed": self._do_parse(text),
                 "observed": None, "ms": 0}
        if self._observe is not None:
            try:
                entry["observed"] = self._observe()
            except Exception:
                pass
        entry["ms"] = round((time.perf_counter() - t) * 1000, 3)
        with self._lock:
            self.cache[text] = entry; self.runs += 1
        return entry
    def take(self, final_text):
        """Warm entry for the final transcript (exact or longest prefix)."""
        text = (final_text or "").strip()
        with self._lock:
            if text in self.cache:
                self.hits += 1; return self.cache[text]
            best = None
            for k, v in self.cache.items():
                if text.startswith(k) and (best is None or len(k) > len(best["text"])):
                    best = v
            if best is not None:
                self.hits += 1
            return best

class StreamingListener:
    """Mic loop: partials + barge-in + adaptive endpoint -> final text.

    Callbacks: on_partial(committed, latest), on_barge_in(), on_final(text,
    timings). `busy_fn()` tells whether a brain/TTS turn is in flight (for
    barge-in). Runs until stop(). Decode of partials happens on a worker
    thread so the mic loop never stalls.
    """
    def __init__(self, stt, on_partial=None, on_barge_in=None, on_final=None,
                 busy_fn=None, partial_every_ms=320):
        self.stt = stt; self.on_partial = on_partial
        self.on_barge_in = on_barge_in; self.on_final = on_final
        self.busy_fn = busy_fn or (lambda: False)
        self.partial_every_ms = partial_every_ms
        self.speculator = Speculator(observe_fn=self._pre_observe)
        self._stop = threading.Event(); self._decode_lock = threading.Lock()
    @staticmethod
    def _pre_observe():
        import screen
        return screen.observe()  # change-gated: cheap when nothing moved
    def stop(self):
        self._stop.set()
    def _decode_partial(self, audio, agree, ep):
        if not self._decode_lock.acquire(blocking=False):
            return
        try:
            text, _ms = self.stt.transcribe(audio)
            committed, latest = agree.feed(text)
            ep.transcript_stable = agree.stable
            if self.on_partial:
                self.on_partial(committed, latest)
            if committed:
                threading.Thread(target=self.speculator.speculate,
                                 args=(committed,), daemon=True).start()
        except Exception:
            pass
        finally:
            self._decode_lock.release()
    def run(self, max_utterance_s=20.0):
        import sounddevice as sd
        frame = RATE * 20 // 1000
        with sd.RawInputStream(samplerate=RATE, channels=1, dtype="int16",
                               blocksize=frame) as stream:
            while not self._stop.is_set():
                ep = AdaptiveEndpointer(); agree = LocalAgreement()
                buf = bytearray(); t0 = time.perf_counter(); last_partial = 0
                barged = False
                while not self._stop.is_set():
                    data, _ = stream.read(frame); data = bytes(data)
                    was_started = ep.started
                    buf += data
                    ended = ep.feed(data)
                    if ep.started and not was_started and self.busy_fn() and not barged:
                        barged = True
                        if self.on_barge_in:
                            self.on_barge_in()
                    if not ep.started and len(buf) > RATE * 2:
                        buf = buf[-RATE:]  # 0.5 s pre-roll
                    now = time.perf_counter()
                    if (ep.started and (now - last_partial) * 1000 >= self.partial_every_ms
                            and ep.speech_ms >= 400):
                        last_partial = now
                        threading.Thread(target=self._decode_partial,
                                         args=(bytes(buf), agree, ep),
                                         daemon=True).start()
                    if ended or now - t0 > max_utterance_s:
                        break
                if not ep.started:
                    continue
                t1 = time.perf_counter()
                text, stt_ms = self.stt.transcribe(bytes(buf))
                warm = self.speculator.take(text)
                timings = {"endpoint_ms": ep.silence_ms, "stt_ms": round(stt_ms),
                           "speculated": bool(warm),
                           "finalize_ms": round((time.perf_counter() - t1) * 1000)}
                if text and self.on_final:
                    self.on_final(text, timings, warm)
