# Freefall Plus — أي نموذج لغوي هو العقل

التصميم: **النموذج اللي تختاره هو العقل** (يفهم يعني إيه متصفح، ويخطط
لأهداف معقدة)، و**Freefall هو الإيد** اللي بتنفذ بالمللي ثانية بنفس أدوات
MCP وبوابات المخاطر أيًا كان النموذج.

```
صوتك → فهم صوت محلي (نص بس) → النموذج المختار (يفهم ويخطط، يسحب من استخدامك)
      → freefall_execute_actions → تنفيذ Windows بالمللي ثانية
```

## اختيار العقل (أمر واحد)
```
connect-brain.bat --list
connect-brain.bat --provider antigravity
connect-brain.bat --provider claude-code
connect-brain.bat --provider codex
connect-brain.bat --provider gemini-cli
connect-brain.bat --provider openai --model gpt-5-mini
connect-brain.bat --provider anthropic --model claude-sonnet-4-5
connect-brain.bat --provider openai-compatible --base-url https://openrouter.ai/api/v1 --model <model>
connect-brain.bat --provider ollama --model qwen2.5:7b
```
بيكتب `freefall.config.json` (المزود/الموديل بس — **مفاتيح API عمرها ما
تتكتب في ملف**، بتتقرا من متغيرات البيئة) وبيثبّت خادم `freefall-plus`
في إعدادات MCP بتاعة أداة النموذج لو CLI. بعدها `run-overlay.bat` واتكلم.
تقدر كمان تبدّل مؤقتًا: `run-overlay.bat --brain codex` أو متغير
`FREEFALL_BRAIN` / `FREEFALL_MODEL`.

## الطريقتين

### 1) نماذج CLI — تسحب من اشتراكك/تسجيل دخولك
| المزود | الأداة | تسجيل الدخول | مكان تثبيت MCP |
|---|---|---|---|
| `antigravity` | `agy -p --continue` | شغّل `agy` مرة | `%USERPROFILE%\.gemini\config\mcp_config.json` |
| `claude-code` | `claude -p --mcp-config` | شغّل `claude` مرة بحساب Claude | `~/.claude.json` + `mcp.claude.json` محلي للوضع headless |
| `codex` | `codex exec --json` | شغّل `codex` مرة بحساب ChatGPT | `~/.codex/config.toml` قسم `[mcp_servers.freefall-plus]` |
| `gemini-cli` | `gemini -p` | شغّل `gemini` مرة | `~/.gemini/settings.json` |

النموذج بينادي أدوات freefall-plus عبر MCP بنفسه. أعد تشغيل الأداة مرة
بعد التوصيل عشان تلقط الخادم. صلاحيات الأدوات في الوضع headless بتتبع
إعداداتك في كل أداة؛ لو أداة اترفضت اسمح لـfreefall-plus من إعداداتها.
أعلام إضافية لأي CLI: حط `"extra_args": [...]` في `freefall.config.json`
(مفيد لو نسختك غيّرت أسماء الأعلام — راجع `--help` بتاع الأداة).

### 2) نماذج API — مفتاح في متغير بيئة
| المزود | المفتاح | ملحوظة |
|---|---|---|
| `openai` | `OPENAI_API_KEY` | موديلات ChatGPT عبر API |
| `anthropic` | `ANTHROPIC_API_KEY` | موديلات Claude عبر API |
| `openai-compatible` | `FREEFALL_API_KEY` (أو `--key-env NAME`) | OpenRouter/Groq/Together/DeepSeek وأي خدمة متوافقة: حدد `--base-url` و`--model` |
| `ollama` | — | محلي أوفلاين على `localhost:11434`، لازم موديل بيدعم tool calling |

```
setx OPENAI_API_KEY "..."
```
هنا `brain.py` بيدير حلقة الأدوات بنفسه وبينفذ نفس
`freefall_execute_actions` محليًا بنفس بوابات المخاطر. اشتراك ChatGPT/Claude
العادي مش هو API: يا تستخدم CLI بتاعه (الطريقة 1) يا مفتاح API مدفوع.

## السرعة والحدود بصراحة
- التنفيذ نفسه مللي ثوانٍ دايمًا؛ الوقت الكلي = فهم صوت محلي (~0.5–1.1
  ثانية) + تفكير النموذج (ثوانٍ حسب الموديل والمهمة) + تنفيذ Freefall.
  موديل أسرع/أصغر = رد أسرع، وموديل أقوى = فهم أعقد.
- الأوامر الخطرة (حذف/دفع/كلمة سر/إرسال/نشر) بتتوقف gated في أداة
  التنفيذ أيًا كان النموذج، ومش هتتنفذ إلا بتأكيد صريح منك.
- اتبنى واتختبر منطق الربط (أوامر CLI الأربعة، حلقة أدوات OpenAI
  وAnthropic، الإعدادات) على Linux؛ التشغيل الحقيقي (كل CLI بمايك
  وSendInput/UIA ونافذة فوق) محتاج تجربة على Windows بتاعك، وأسماء
  أعلام CLI ممكن تختلف بين النسخ — `extra_args` هي مخرجك السريع.
- فك ربط MCP لأي CLI: `connect-brain.bat --provider NAME --uninstall`
  (بيشيل مدخل freefall-plus بس وبيسيب باقي خوادمك، مع نسخة احتياطية).

## Screen perception (Skydive/Freefall parity, 2026-12-17)
The linked model now SEES the screen, not just hears the goal:
- `screen.py`: continuous change-gated capture (FrameGate — unchanged
  frames are not re-sent), downscaled timestamped PNG + foreground
  window UI Automation element table (name/type/rect/centre).
- MCP tool `freefall_observe` returns the screenshot as an image block
  plus elements; the brain prompt orders: observe -> act in one batch
  -> observe again to verify -> correct until done.
- API brains (OpenAI/Anthropic/compatible/Ollama-vision) get the first
  frame as an image in the first message and a fresh `screen_after`
  observation after every execution. Codex gets the frame via `-i`,
  Gemini CLI via `@path`; Antigravity/Claude call `freefall_observe`.
- Overlay modes like upstream: drive / dry-run / guide (button cycles,
  `FREEFALL_MODE`); dry-run and guide plan/point only, execute nothing.
- Any model works: CLI brains draw on your existing login (Antigravity,
  Claude Code, Codex, Gemini CLI — no extra subscription), API brains
  use your key, Ollama is fully local/free. A vision-capable model sees
  pixels; a text-only model still gets the element table.

## Full Skydive parity round (2026-12-17, فرج: «اعمل كل الفروق وما تسيبش حاجة»)
- **Streaming voice** (`voice_stream.py`): partial transcripts while you
  speak (re-decode every ~320 ms, LocalAgreement-2 commits the stable
  prefix, live captions in the overlay), speculation (committed prefix is
  pre-parsed + screen pre-observed in background), adaptive endpoint
  (180 ms silence when speech is long+stable, else safe 280 ms), and
  barge-in (speaking during a turn cancels the stale result instantly).
- **Companion cursor** (`companion.py`): animated cursor flies a curved
  eased path to every click/move target (160-450 ms by distance, capped
  cross-monitor) and pulses on arrival; fire-and-forget so execution stays
  ms. `FREEFALL_COMPANION=0` disables. MCP: `freefall_companion`.
- **Multi-monitor**: `freefall_monitors`, `freefall_observe(monitor=0|1|2..)`
  (0 = whole virtual desktop), virtual-desktop coordinates (negative on
  secondary screens), `image_to_screen()` mapping for downscaled frames.
- **Guide drawing**: guide mode now actually draws on screen (transparent
  click-through overlay over the whole virtual desktop): circles/rects/
  arrows/labels with TTL + companion flight. MCP: `freefall_guide`.
- **Speed (measured on Linux mock, `bench.py`)**: parse 0.015 ms, risk
  0.011 ms, flight-path math 0.05 ms, sampled frame hash 0.029 ms vs full
  sha256 2.17 ms (~75x), JPEG q72 720p encode 2.6 ms vs PNG 1080p 53.6 ms
  (~20x), cached observe 0.033 ms (was 9.2 ms), persistent mss handle,
  elements cached 300 ms, monitor list cached 2 s, consecutive input
  actions coalesced into ONE SendInput syscall, cached INPUT structs.
  End-to-end latency is now dominated by the chosen model's thinking --
  same as Skydive -- with leaner endpoint/perception/execution around it.
- Tests: `tests/test_parity2.py` (flight geometry, companion/guide mock,
  multi-monitor mapping, guide-mode drawing, streaming stabilizer +
  adaptive endpoint 180/280 ms, speculator, speed primitives) + all prior
  suites pass; `bench.py` reproduces the numbers.
- Honest remaining limits: no cloud realtime voice model (local whisper
  partials approximate it; final decode still ~0.2-0.8 s), companion/guide
  rendering + real capture/SendInput/mic still untested on فرج's Windows
  machine, text-only models get the element table not pixels.

## Speech model + addressing (2026-12-17, Faraj)
- Default STT is now **large-v3-turbo** (faster-whisper, int8): best
  multilingual/dialect understanding (Egyptian + all Arabic dialects +
  other languages) at near-small speed; `install.bat` downloads it once
  (~1.6 GB), then fully offline. `--model small|base` remains for weak PCs.
- **No voice replies.** Replies are written in the floating overlay on
  the laptop (pyttsx3 removed).
- **Addressing detection** (`addressing.py`): it acts only when speech is
  directed at it — wake name «يا رع…» / «رع،…» / "freefall …", or a
  follow-up within 25 s of an addressed turn. Speech to someone else is
  ignored completely: no execution, no reply.
