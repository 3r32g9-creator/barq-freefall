"""Measured speed bench for Freefall Plus (run anywhere; mock-safe).

Compares the new fast paths against the old ones on this machine and
prints p50s. The point: every non-model step is sub-ms to a few ms, so
end-to-end latency is dominated by the chosen model's thinking, exactly
like Skydive -- except our endpoint/execution/perception are leaner.
"""
import hashlib, io, os, statistics, sys, time
os.environ.setdefault("FREEFALL_MOCK", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

def bench(fn, n=100):
    fn()
    ts = []
    for _ in range(n):
        t = time.perf_counter(); fn(); ts.append((time.perf_counter() - t) * 1000)
    return round(statistics.median(ts), 3)

def main():
    import companion, screen
    from freefall_win import parse, risk
    from voice_stream import LocalAgreement, Speculator
    out = {}
    out["parse_ms"] = bench(lambda: parse("افتح المتصفح ثم اكتب مرحبا وبعدين دوس انتر"))
    out["risk_ms"] = bench(lambda: risk("افتح المتصفح وابحث عن كورس"))
    out["flight_path_ms"] = bench(lambda: companion.flight_path(0, 0, 1500, 800))
    frame = os.urandom(2_000_000)
    out["frame_hash_sampled_ms"] = bench(lambda: screen.frame_hash(frame), 50)
    out["frame_hash_full_sha256_ms"] = bench(
        lambda: hashlib.sha256(frame).hexdigest(), 50)
    la = LocalAgreement()
    out["local_agreement_ms"] = bench(lambda: la.feed("افتح المتصفح وابحث عن كورس إنجليزي"))
    sp = Speculator(observe_fn=lambda: screen.observe())
    out["speculate_warm_ms"] = bench(lambda: sp.speculate("افتح المتصفح"), 20)
    try:
        from PIL import Image
        img = Image.new("RGB", (1920, 1080), (30, 60, 90))
        def enc(fmt, **kw):
            b = io.BytesIO(); img.save(b, fmt, **kw); return len(b.getvalue())
        out["encode_png_1080p_ms"] = bench(lambda: enc("PNG"), 10)
        out["encode_jpeg_q72_1080p_ms"] = bench(lambda: enc("JPEG", quality=72), 10)
        small = img.resize((1280, 720), Image.BILINEAR)
        def enc_small():
            b = io.BytesIO(); small.save(b, "JPEG", quality=72); return len(b.getvalue())
        out["encode_jpeg_q72_720p_ms"] = bench(enc_small, 10)
        out["jpeg_720p_kb"] = round(enc_small() / 1024)
        out["png_1080p_kb"] = round(enc("PNG") / 1024)
    except Exception as e:
        out["encode_error"] = str(e)
    out["observe_cached_ms"] = bench(lambda: screen.observe(), 20)
    for k, v in out.items():
        print(f"{k}: {v}")
    return out

if __name__ == "__main__":
    main()
