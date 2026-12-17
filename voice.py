"""Local fast speech: mic -> energy VAD endpointing -> faster-whisper (offline).

Speed design: no cloud, no LLM. Endpoint silence is 280 ms (vs ~500 ms in
voice-agent benches), decoding is beam=1 int8 on CPU with a command-vocab
prompt, and the parsed batch then executes in milliseconds. Honest limit:
understanding speech cannot take milliseconds -- a short command typically
transcribes in ~0.2-0.8 s on a modern CPU with the small model (faster with
base/tiny, less accurate Arabic). Everything after understanding is ms.
"""
from __future__ import annotations
import math, struct, time

RATE = 16000
PROMPT = ("أوامر كمبيوتر: افتح، اكتب، اضغط، دوس، اقفل، انسخ، الصق، احفظ، "
          "المفكرة، كروم، الحاسبة، انتر، ثم، وبعدين. open, type, click, close, save, then")

class Endpointer:
    """Pure-python energy VAD, unit-tested on synthetic audio."""
    def __init__(self, silence_ms=280, min_speech_ms=250, threshold=0.012):
        self.silence_ms, self.min_speech_ms, self.threshold = silence_ms, min_speech_ms, threshold
        self.reset()
    def reset(self):
        self.speech_ms = 0; self.silence_run = 0; self.started = False
    def feed(self, pcm16: bytes, frame_ms: int = 20) -> bool:
        """Feed one frame; return True when the utterance has ended."""
        n = len(pcm16) // 2
        if not n: return False
        samples = struct.unpack(f"<{n}h", pcm16[: n * 2])
        rms = math.sqrt(sum(s * s for s in samples) / n) / 32768.0
        if rms >= self.threshold:
            self.started = True; self.speech_ms += frame_ms; self.silence_run = 0
        elif self.started:
            self.silence_run += frame_ms
            if self.silence_run >= self.silence_ms and self.speech_ms >= self.min_speech_ms:
                return True
        return False

class LocalSTT:
    """faster-whisper wrapper. Model downloads once (~240 MB small int8), then offline."""
    def __init__(self, model="large-v3-turbo", device="cpu", compute="int8"):
        from faster_whisper import WhisperModel
        self.model = WhisperModel(model, device=device, compute_type=compute)
    def transcribe(self, pcm16: bytes) -> tuple[str, float]:
        import numpy as np
        t = time.perf_counter()
        audio = np.frombuffer(pcm16, dtype=np.int16).astype(np.float32) / 32768.0
        segments, _info = self.model.transcribe(
            audio, language=None, beam_size=1, vad_filter=False,
            initial_prompt=PROMPT, condition_on_previous_text=False)
        text = " ".join(s.text.strip() for s in segments).strip()
        return text, (time.perf_counter() - t) * 1000
    def transcribe_file(self, path: str) -> tuple[str, float]:
        t = time.perf_counter()
        segments, _ = self.model.transcribe(path, beam_size=1, initial_prompt=PROMPT)
        return " ".join(s.text.strip() for s in segments).strip(), (time.perf_counter() - t) * 1000

def listen_once(stt: LocalSTT, max_s: float = 15.0) -> tuple[str, dict]:
    """Record one utterance from the mic and transcribe it. Returns (text, timings)."""
    import sounddevice as sd
    ep = Endpointer(); buf = bytearray(); t0 = time.perf_counter(); first_voice = None
    frame = RATE * 20 // 1000
    with sd.RawInputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=frame) as stream:
        while time.perf_counter() - t0 < max_s:
            data, _ = stream.read(frame); data = bytes(data)
            if ep.started or True: buf += data
            if ep.started and first_voice is None: first_voice = time.perf_counter()
            if ep.feed(data): break
            if not ep.started and len(buf) > RATE * 2: buf = buf[-RATE:]  # keep 0.5s pre-roll
    text, stt_ms = stt.transcribe(bytes(buf))
    return text, {"record_ms": round((time.perf_counter() - t0) * 1000), "stt_ms": round(stt_ms)}
