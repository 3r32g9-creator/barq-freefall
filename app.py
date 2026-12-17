"""Freefall Plus Windows: speak (Arabic/English) -> it executes in ms.

Usage:
  python app.py                 # voice loop (mic)
  python app.py --text "افتح المفكرة ثم اكتب مرحبا"   # typed command
  python app.py --model base    # faster STT, less accurate Arabic
Risky commands (delete/pay/password/send...) ask for spoken confirmation.
Say «وقف» / "stop" to quit. Ctrl+C also quits.
"""
import argparse, sys, time
from freefall_win import WindowsExecutor, MockExecutor, execute_text, is_yes, parse, risk

def speak(msg):
    # Written replies only (Faraj: no voice reply; write on the laptop).
    print(msg, flush=True)

def run_command(text, executor, confirm_fn):
    r = execute_text(text, executor)
    print(f"  parse {r['parse_ms']}ms · risk {r['risk']['score']} {r['risk']['reasons']}")
    if r["gated"]:
        speak(f"الأمر ده خطر ({', '.join(r['risk']['reasons'])}). أقول نعم للتأكيد؟")
        if is_yes(confirm_fn()):
            r = execute_text(text, executor, confirmed=True)
        else:
            speak("اتلغى."); return r
    for res in r["results"]:
        print(f"  {res['action']}: {'ok' if res['ok'] else 'FAILED ' + str(res.get('error'))} ({res['ms']}ms)")
    if r["results"] and all(x["ok"] for x in r["results"]):
        speak("تمام.")
    elif any(x["action"] == "unknown" for x in r["results"]):
        speak("مش فاهم الأمر ده، جرّب: افتح، اكتب، اضغط، اقفل، انسخ، الصق، احفظ.")
    return r

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--text"); ap.add_argument("--model", default="large-v3-turbo")
    ap.add_argument("--mock", action="store_true", help="dry-run, no real input")
    args = ap.parse_args()
    executor = MockExecutor() if args.mock or sys.platform != "win32" else WindowsExecutor()
    if args.text:
        return run_command(args.text, executor, lambda: input("تأكيد؟ "))
    from voice import LocalSTT, listen_once
    print("بيحمّل نموذج الصوت المحلي… (أول مرة بيتنزّل مرة واحدة)")
    stt = LocalSTT(args.model)
    speak("جاهز. اتكلم.")
    while True:
        try:
            text, timing = listen_once(stt)
        except KeyboardInterrupt:
            break
        if not text: continue
        print(f"سمعت: {text}  (تسجيل {timing['record_ms']}ms · فهم {timing['stt_ms']}ms)")
        if text.strip().lower() in {"وقف", "stop", "اقفل البرنامج", "exit"}:
            speak("مع السلامة."); break
        t = time.perf_counter()
        run_command(text, executor, lambda: listen_once(stt)[0])
        print(f"  إجمالي بعد الفهم: {round((time.perf_counter()-t)*1000)}ms")

if __name__ == "__main__":
    main()
