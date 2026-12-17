"""Bridge: overlay voice/text -> Antigravity (agy headless) -> Freefall MCP.

Antigravity is mandatory for understanding/planning (it knows what a browser
is, context, multi-step goals). Freefall only executes, in milliseconds,
through the freefall-plus MCP tools. Every spoken command therefore draws on
the user's Antigravity usage. Local STT (voice.py) only turns speech to text.
"""
import json, shutil, subprocess, time

SYSTEM_PROMPT = """أنت عقل Freefall Plus على جهاز Windows بتاع المستخدم.
المستخدم اتكلم بصوته، والنص اللي جاي ده كلامه. افهم قصده وخطط، وبعدين نفّذ
على الجهاز فورًا بأدوات MCP بتاعة freefall-plus بس:
- freefall_execute_actions: دفعة إجراءات منظمة (الأفضل دايمًا).
- freefall_execute_text: أمر نصي بسيط لو كفاية.
- freefall_status / freefall_parse للفحص.
الإجراءات المتاحة: launch(target) لفتح تطبيق/رابط/متصفح، type(text) عربي كامل،
key(keys) زي enter وctrl+s، click(x,y)، uia_click(name) للضغط على عنصر باسمه
الظاهر، scroll(dy)، window(op=close|minimize|maximize)، wait(ms)، screenshot.
قواعد:
1. نفّذ بدل ما تشرح. اجمع أكبر دفعة ممكنة في استدعاء واحد عشان السرعة.
2. «المتصفح» يعني launch chrome.exe وبعدين استنى واكتب الرابط أو ابحث.
3. الأوامر الخطرة (حذف/دفع/كلمة سر/إرسال/نشر) الأداة هتوقفها gated؛
   ساعتها اسأل المستخدم في ردك ومتنفذش بـconfirmed إلا لو هو أكد صراحة في كلامه.
4. لو الهدف غامض فعلًا اسأل سؤال واحد قصير، غير كده كمّل بأقرب قصد.
5. ردك الأخير سطر واحد عربي قصير بيقول اتعمل إيه، من غير تفاصيل تقنية.
كلام المستخدم: """

def build_prompt(user_text):
    return SYSTEM_PROMPT + (user_text or "").strip()

def build_command(user_text, agy="agy", continue_conversation=True, timeout="5m"):
    cmd = [agy, "-p", build_prompt(user_text), "--output-format", "json",
           "--print-timeout", timeout]
    if continue_conversation:
        cmd.append("--continue")
    return cmd

def find_agy():
    return shutil.which("agy")

def parse_agy_output(stdout):
    """agy --output-format json envelope -> {response, usage, conversation_id, status}."""
    text = (stdout or "").strip()
    if not text:
        return {"response": "", "usage": None, "conversation_id": None, "status": "EMPTY"}
    try:
        data = json.loads(text.splitlines()[-1])
    except Exception:
        return {"response": text, "usage": None, "conversation_id": None, "status": "TEXT"}
    if not isinstance(data, dict):
        return {"response": text, "usage": None, "conversation_id": None, "status": "TEXT"}
    return {"response": data.get("response") or data.get("result") or "",
            "usage": data.get("usage"), "conversation_id": data.get("conversation_id"),
            "status": data.get("status") or "SUCCESS", "error": data.get("error")}

def ask_antigravity(user_text, runner=subprocess.run, agy=None, continue_conversation=True):
    """Send one spoken command to Antigravity; it plans and calls Freefall MCP."""
    exe = agy or find_agy()
    if not exe:
        return {"ok": False, "error": "agy not found: install Antigravity CLI and sign in once with `agy`",
                "response": "Antigravity مش متثبت أو مش في PATH. ثبّته وسجّل دخول مرة بـagy."}
    cmd = build_command(user_text, agy=exe, continue_conversation=continue_conversation)
    t = time.perf_counter()
    proc = runner(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    ms = round((time.perf_counter() - t) * 1000)
    out = parse_agy_output(proc.stdout)
    ok = proc.returncode == 0 and out["status"] not in ("ERROR", "EMPTY")
    return {"ok": ok, "ms": ms, "returncode": proc.returncode,
            "stderr": (proc.stderr or "").strip()[-500:], **out}
