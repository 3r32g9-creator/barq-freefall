"""Universal brain layer for Freefall Plus (Windows).

Any LLM can be the brain; Freefall is always the hands. Two routes:

1. CLI brains (draw on your existing subscription/login, execute through the
   freefall-plus MCP server): antigravity (agy), claude-code (claude),
   codex (codex), gemini-cli (gemini). Install the MCP entry once with
   setup_brain.py, then every spoken command goes: STT text -> CLI plans ->
   MCP freefall_execute_actions -> Windows execution in milliseconds.
2. API brains (key in an environment variable, never in config files):
   openai (ChatGPT models), anthropic (Claude models), openai-compatible
   (OpenRouter/Groq/Together/DeepSeek/... via base_url), ollama (local,
   no key). Here brain.py runs the tool loop itself and executes the same
   freefall tools locally with the same risk gates.

One config chooses the brain: freefall.config.json next to this file, or
FREEFALL_BRAIN / FREEFALL_MODEL environment variables, or overlay --brain.
Stdlib only.
"""
import json, os, shutil, subprocess, time, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG_PATH = HERE / "freefall.config.json"

SYSTEM_PROMPT = """أنت عقل Freefall Plus على جهاز Windows بتاع المستخدم.
المستخدم اتكلم بصوته، والنص اللي جاي ده كلامه. افهم قصده وخطط، وبعدين نفّذ
على الجهاز فورًا بأداة freefall_execute_actions بس (دفعة إجراءات منظمة).
الإجراءات المتاحة: launch{target} لفتح تطبيق/رابط/متصفح، type{text} عربي كامل،
key{keys} زي enter وctrl+s، click{x,y}، move{x,y}، uia_click{name} للضغط على
عنصر باسمه الظاهر، scroll{dy}، window{op: close|minimize|maximize}،
wait{ms}، screenshot{path?}. المؤشر الرفيق بيطير لهدف النقرة تلقائيًا، وفي وضع الإرشاد الإجراءات بتترسم على الشاشة بدل التنفيذ. الشاشات المتعددة: freefall_observe بتقبل monitor (0=الكل، 1=الرئيسية، 2..=باقي الشاشات) وإحداثيات النقر في فضاء سطح المكتب الافتراضي (ممكن تكون سالبة).
قواعد:
1. نفّذ بدل ما تشرح. اجمع أكبر دفعة ممكنة في استدعاء واحد عشان السرعة.
2. «المتصفح» يعني launch chrome.exe ثم wait ثم اكتب الرابط أو ابحث واضغط enter.
3. الأوامر الخطرة (حذف/دفع/كلمة سر/إرسال/نشر) الأداة هتوقفها gated؛
   ساعتها اسأل المستخدم ومتنفذش بـconfirmed إلا لو أكد صراحة في كلامه.
4. لو الهدف غامض فعلًا اسأل سؤال واحد قصير، غير كده كمّل بأقرب قصد.
0. إنت شايف الشاشة: قبل أي إجراء نادِ freefall_observe وبص على اللقطة وجدول العناصر، وبعد كل دفعة نادِها تاني للتحقق إن الهدف اتحقق، ولو لا صحّح وكمل لحد ما يخلص.
5. ردك الأخير سطر واحد عربي قصير بيقول اتعمل إيه، من غير تفاصيل تقنية.
كلام المستخدم: """

PROVIDERS = {
    "antigravity": {"kind": "cli", "exe": "agy", "label": "Antigravity",
                    "install": "ثبّت Antigravity CLI وشغّل agy مرة وسجّل دخول"},
    "claude-code": {"kind": "cli", "exe": "claude", "label": "Claude Code",
                    "install": "ثبّت Claude Code وشغّل claude مرة وسجّل دخول بحساب Claude"},
    "codex": {"kind": "cli", "exe": "codex", "label": "Codex (ChatGPT)",
              "install": "ثبّت Codex CLI وشغّل codex مرة وسجّل دخول بحساب ChatGPT"},
    "gemini-cli": {"kind": "cli", "exe": "gemini", "label": "Gemini CLI",
                   "install": "ثبّت Gemini CLI وشغّل gemini مرة وسجّل دخول"},
    "openai": {"kind": "api", "label": "OpenAI API (ChatGPT)",
               "base_url": "https://api.openai.com/v1", "key_env": "OPENAI_API_KEY",
               "default_model": "gpt-5-mini"},
    "anthropic": {"kind": "api-anthropic", "label": "Anthropic API (Claude)",
                  "base_url": "https://api.anthropic.com/v1", "key_env": "ANTHROPIC_API_KEY",
                  "default_model": "claude-sonnet-4-5"},
    "openai-compatible": {"kind": "api", "label": "OpenAI-compatible API",
                          "base_url": "", "key_env": "FREEFALL_API_KEY", "default_model": ""},
    "ollama": {"kind": "api", "label": "Ollama (محلي)",
               "base_url": "http://localhost:11434/v1", "key_env": "", "default_model": "qwen2.5:7b"},
    "mock": {"kind": "mock", "label": "Mock (تجربة)"},
}

CONFIRM_WORDS = ("أكد", "اكد", "نعم نفذ", "أيوه نفذ", "ايوه نفذ", "confirmed", "confirm and execute")

def load_config(path=None, env=None):
    env = os.environ if env is None else env
    cfg = {}
    p = Path(path or CONFIG_PATH)
    if p.exists():
        try:
            cfg = json.loads(p.read_text(encoding="utf-8")) or {}
        except Exception:
            cfg = {}
    if env.get("FREEFALL_BRAIN"):
        cfg["provider"] = env["FREEFALL_BRAIN"]
    if env.get("FREEFALL_MODEL"):
        cfg["model"] = env["FREEFALL_MODEL"]
    if env.get("FREEFALL_BASE_URL"):
        cfg["base_url"] = env["FREEFALL_BASE_URL"]
    cfg.setdefault("provider", "antigravity")
    return cfg

def provider_info(cfg):
    name = (cfg.get("provider") or "antigravity").strip().lower()
    if name not in PROVIDERS:
        raise ValueError(f"unknown brain '{name}'; choose one of: {', '.join(PROVIDERS)}")
    return name, PROVIDERS[name]

def build_prompt(user_text):
    return SYSTEM_PROMPT + (user_text or "").strip()

# ---------- CLI brains ----------
def build_cli_command(name, user_text, cfg=None, exe=None):
    cfg = cfg or {}
    prompt = build_prompt(user_text)
    model = cfg.get("model") or ""
    extra = list(cfg.get("extra_args") or [])
    if name == "antigravity":
        cmd = [exe or "agy", "-p", prompt, "--output-format", "json",
               "--print-timeout", cfg.get("timeout", "5m"), "--continue"]
    elif name == "claude-code":
        cmd = [exe or "claude", "-p", prompt, "--output-format", "json",
               "--mcp-config", str(HERE / "mcp.claude.json"),
               "--allowedTools", "mcp__freefall-plus__freefall_execute_actions,"
                                 "mcp__freefall-plus__freefall_observe," "mcp__freefall-plus__freefall_execute_text,"
                                 "mcp__freefall-plus__freefall_status"]
        if model:
            cmd += ["--model", model]
    elif name == "codex":
        obs = _observe(force=True)
        cmd = [exe or "codex", "exec", "--json"]
        if obs.get("image_path"):
            cmd += ["-i", obs["image_path"]]
        cmd += [prompt + "\n[لقطة الشاشة مرفقة؛ عناصر: " +
                json.dumps(obs.get("elements", [])[:30], ensure_ascii=False) + "]"]
        if model:
            cmd += ["--model", model]
    elif name == "gemini-cli":
        obs = _observe(force=True)
        cmd = [exe or "gemini", "-p", prompt + " @" + str(obs.get("image_path", ""))]
        if model:
            cmd += ["--model", model]
    else:
        raise ValueError(f"not a CLI brain: {name}")
    return cmd + extra

def parse_cli_output(name, stdout):
    text = (stdout or "").strip()
    if not text:
        return {"response": "", "usage": None, "status": "EMPTY"}
    if name == "codex":  # JSONL events; last agent_message wins
        response, usage = "", None
        for line in text.splitlines():
            try:
                ev = json.loads(line)
            except Exception:
                continue
            item = ev.get("item") or {}
            if item.get("type") == "agent_message" and item.get("text"):
                response = item["text"]
            if ev.get("usage"):
                usage = ev["usage"]
        return {"response": response or text[-500:], "usage": usage, "status": "SUCCESS"}
    try:
        data = json.loads(text.splitlines()[-1])
    except Exception:
        return {"response": text, "usage": None, "status": "TEXT"}
    if not isinstance(data, dict):
        return {"response": text, "usage": None, "status": "TEXT"}
    return {"response": data.get("response") or data.get("result") or data.get("text") or "",
            "usage": data.get("usage"), "status": data.get("status") or "SUCCESS",
            "error": data.get("error")}

def ask_cli(name, info, user_text, cfg, runner=subprocess.run, exe=None):
    found = exe or shutil.which(info["exe"])
    if not found:
        return {"ok": False, "provider": name,
                "error": f"{info['exe']} not found in PATH",
                "response": f"{info['label']} مش متثبت أو مش في PATH. {info.get('install', '')}."}
    cmd = build_cli_command(name, user_text, cfg, exe=found)
    t = time.perf_counter()
    proc = runner(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    ms = round((time.perf_counter() - t) * 1000)
    out = parse_cli_output(name, proc.stdout)
    ok = proc.returncode == 0 and out["status"] not in ("ERROR", "EMPTY")
    return {"ok": ok, "provider": name, "ms": ms, "returncode": proc.returncode,
            "stderr": (proc.stderr or "").strip()[-500:], **out}

# ---------- API brains (tool loop runs here, same gates) ----------
TOOL_SCHEMA = {
    "name": "freefall_execute_actions",
    "description": "Execute a structured action batch on the user's Windows PC in milliseconds. "
                   "Actions: launch{target}, type{text}, key{keys}, click{x,y}, move{x,y}, "
                   "uia_click{name}, scroll{dy}, window{op}, wait{ms}, screenshot{path?}. "
                   "Risky batches are gated unless confirmed=true (only after explicit user confirmation).",
    "parameters": {"type": "object", "properties": {
        "actions": {"type": "array", "items": {"type": "object"}},
        "confirmed": {"type": "boolean", "default": False}},
        "required": ["actions"]},
}

def _http_json(url, payload, headers, opener=None):
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json", **headers},
                                 method="POST")
    open_fn = opener or urllib.request.urlopen
    with open_fn(req) as resp:
        return json.loads(resp.read().decode("utf-8"))

OBSERVE_SCHEMA = {
    "name": "freefall_observe",
    "description": "See the screen: change-gated screenshot + foreground UI element table. Call before acting and after each batch to verify.",
    "parameters": {"type": "object", "properties": {"force": {"type": "boolean", "default": False}}},
}

def _observe(tool_runner=None, force=False):
    try:
        if tool_runner is not None:
            return tool_runner("freefall_observe", {"force": force})
        import screen
        return screen.observe(force=force)
    except Exception as e:
        return {"changed": False, "elements": [], "error": str(e)}

def _execute_tool(args, user_confirmed, tool_runner=None):
    args = dict(args or {})
    if user_confirmed:
        args["confirmed"] = True
    if tool_runner is not None:
        return tool_runner("freefall_execute_actions", args)
    import mcp_server
    return mcp_server.call_tool("freefall_execute_actions", args)

def ask_openai_compatible(name, info, user_text, cfg, opener=None, tool_runner=None, env=None):
    env = os.environ if env is None else env
    base = (cfg.get("base_url") or info.get("base_url") or "").rstrip("/")
    model = cfg.get("model") or info.get("default_model") or ""
    if not base or not model:
        return {"ok": False, "provider": name,
                "response": "لازم تحدد base_url وmodel في freefall.config.json للمزود ده."}
    key_env = cfg.get("key_env") or info.get("key_env") or ""
    key = env.get(key_env, "") if key_env else ""
    if key_env and not key:
        return {"ok": False, "provider": name,
                "response": f"مفتاح API مش موجود: حط {key_env} في متغيرات البيئة (مش في ملف)."}
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    confirmed = any(w in (user_text or "") for w in CONFIRM_WORDS)
    obs = _observe(tool_runner, force=True)
    user_content = [{"type": "text", "text": (user_text or "").strip() +
                     "\n[الشاشة دلوقتي: " + str(obs.get("active_window")) +
                     " عناصر: " + json.dumps(obs.get("elements", [])[:30], ensure_ascii=False) + "]"}]
    if obs.get("image_b64"):
        user_content.append({"type": "image_url", "image_url": {
            "url": "data:" + obs.get("mime","image/png") + ";base64," + obs["image_b64"]}})
    messages = [{"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_content}]
    tools = [{"type": "function", "function": TOOL_SCHEMA},
             {"type": "function", "function": OBSERVE_SCHEMA}]
    t = time.perf_counter()
    usage = None
    for _ in range(8):
        data = _http_json(f"{base}/chat/completions",
                          {"model": model, "messages": messages, "tools": tools}, headers, opener)
        usage = data.get("usage") or usage
        msg = ((data.get("choices") or [{}])[0].get("message") or {})
        calls = msg.get("tool_calls") or []
        if not calls:
            return {"ok": True, "provider": name, "model": model, "usage": usage,
                    "ms": round((time.perf_counter() - t) * 1000),
                    "response": msg.get("content") or ""}
        messages.append(msg)
        for call in calls:
            fn = call.get("function") or {}
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except Exception:
                args = {}
            if fn.get("name") == "freefall_observe":
                result = _observe(tool_runner, force=bool(args.get("force")))
            else:
                result = _execute_tool(args, confirmed, tool_runner)
                fresh = _observe(tool_runner)
                result = {"exec": result, "screen_after": {
                    k: fresh.get(k) for k in ("changed", "active_window", "elements", "frame_hash")}}
            slim = {k: v for k, v in result.items() if k != "image_b64"} if isinstance(result, dict) else result
            messages.append({"role": "tool", "tool_call_id": call.get("id", ""),
                             "content": json.dumps(slim, ensure_ascii=False)})
    return {"ok": False, "provider": name, "response": "النموذج فضل ينادي أدوات من غير ما يخلص."}

def ask_anthropic(name, info, user_text, cfg, opener=None, tool_runner=None, env=None):
    env = os.environ if env is None else env
    base = (cfg.get("base_url") or info["base_url"]).rstrip("/")
    model = cfg.get("model") or info["default_model"]
    key_env = cfg.get("key_env") or info["key_env"]
    key = env.get(key_env, "")
    if not key:
        return {"ok": False, "provider": name,
                "response": f"مفتاح API مش موجود: حط {key_env} في متغيرات البيئة (مش في ملف)."}
    headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
    confirmed = any(w in (user_text or "") for w in CONFIRM_WORDS)
    tool = {"name": TOOL_SCHEMA["name"], "description": TOOL_SCHEMA["description"],
            "input_schema": TOOL_SCHEMA["parameters"]}
    obs_tool = {"name": OBSERVE_SCHEMA["name"], "description": OBSERVE_SCHEMA["description"],
                "input_schema": OBSERVE_SCHEMA["parameters"]}
    obs = _observe(tool_runner, force=True)
    content = [{"type": "text", "text": (user_text or "").strip() +
                "\n[الشاشة: " + str(obs.get("active_window")) + " عناصر: " +
                json.dumps(obs.get("elements", [])[:30], ensure_ascii=False) + "]"}]
    if obs.get("image_b64"):
        content.insert(0, {"type": "image", "source": {"type": "base64",
                           "media_type": obs.get("mime","image/png"), "data": obs["image_b64"]}})
    messages = [{"role": "user", "content": content}]
    t = time.perf_counter()
    usage = None
    for _ in range(8):
        data = _http_json(f"{base}/messages",
                          {"model": model, "max_tokens": 1024, "system": SYSTEM_PROMPT,
                           "messages": messages, "tools": [tool, obs_tool]}, headers, opener)
        usage = data.get("usage") or usage
        blocks = data.get("content") or []
        calls = [b for b in blocks if b.get("type") == "tool_use"]
        if not calls:
            text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
            return {"ok": True, "provider": name, "model": model, "usage": usage,
                    "ms": round((time.perf_counter() - t) * 1000), "response": text}
        messages.append({"role": "assistant", "content": blocks})
        results = []
        for call in calls:
            if call.get("name") == "freefall_observe":
                result = _observe(tool_runner, force=bool((call.get("input") or {}).get("force")))
            else:
                result = _execute_tool(call.get("input") or {}, confirmed, tool_runner)
                fresh = _observe(tool_runner)
                result = {"exec": result, "screen_after": {
                    k: fresh.get(k) for k in ("changed", "active_window", "elements", "frame_hash")}}
            slim = {k: v for k, v in result.items() if k != "image_b64"} if isinstance(result, dict) else result
            blocks_out = [{"type": "text", "text": json.dumps(slim, ensure_ascii=False)}]
            if isinstance(result, dict) and result.get("image_b64"):
                blocks_out.insert(0, {"type": "image", "source": {"type": "base64",
                    "media_type": result.get("mime","image/png"), "data": result["image_b64"]}})
            results.append({"type": "tool_result", "tool_use_id": call.get("id", ""),
                            "content": blocks_out})
        messages.append({"role": "user", "content": results})
    return {"ok": False, "provider": name, "response": "النموذج فضل ينادي أدوات من غير ما يخلص."}

def ask_brain(user_text, cfg=None, runner=subprocess.run, opener=None, tool_runner=None, env=None):
    cfg = cfg if cfg is not None else load_config(env=env)
    try:
        name, info = provider_info(cfg)
    except ValueError as e:
        return {"ok": False, "provider": cfg.get("provider"), "response": str(e)}
    if info["kind"] == "mock":
        return {"ok": True, "provider": name, "ms": 0,
                "response": f"[mock] النموذج كان هيفهم وينفّذ: {user_text}"}
    if info["kind"] == "cli":
        return ask_cli(name, info, user_text, cfg, runner=runner)
    if info["kind"] == "api-anthropic":
        return ask_anthropic(name, info, user_text, cfg, opener=opener,
                             tool_runner=tool_runner, env=env)
    return ask_openai_compatible(name, info, user_text, cfg, opener=opener,
                                 tool_runner=tool_runner, env=env)
