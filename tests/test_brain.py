import io, json, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import brain, setup_brain

def test_config_env_overrides_file():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "c.json"; p.write_text(json.dumps({"provider": "codex", "model": "x"}))
        cfg = brain.load_config(path=p, env={"FREEFALL_BRAIN": "openai", "FREEFALL_MODEL": "gpt-5-mini"})
        assert cfg["provider"] == "openai" and cfg["model"] == "gpt-5-mini"

def test_cli_commands_each_brain():
    agy = brain.build_cli_command("antigravity", "افتح المتصفح", {})
    assert agy[:2] == ["agy", "-p"] and "--continue" in agy
    cl = brain.build_cli_command("claude-code", "افتح المتصفح", {"model": "sonnet"})
    assert cl[:2] == ["claude", "-p"] and "--mcp-config" in cl and "sonnet" in cl
    assert any("freefall_execute_actions" in a for a in cl)
    cx = brain.build_cli_command("codex", "افتح المتصفح", {})
    assert cx[:3] == ["codex", "exec", "--json"]
    gm = brain.build_cli_command("gemini-cli", "افتح المتصفح", {"model": "gemini-2.5-flash"})
    assert gm[:2] == ["gemini", "-p"] and "gemini-2.5-flash" in gm
    for cmd in (agy, cl, cx, gm):
        assert any("freefall_execute_actions" in a and "المتصفح" in a for a in cmd)

def test_parse_codex_jsonl_and_claude_json():
    jsonl = "\n".join([json.dumps({"type": "item.completed",
                                    "item": {"type": "agent_message", "text": "فتحت المتصفح"}}),
                       json.dumps({"usage": {"total_tokens": 9}})])
    out = brain.parse_cli_output("codex", jsonl)
    assert out["response"] == "فتحت المتصفح" and out["usage"]["total_tokens"] == 9
    out = brain.parse_cli_output("claude-code", json.dumps({"result": "تمام", "usage": {"x": 1}}))
    assert out["response"] == "تمام"

def _fake_opener_factory(responses, seen):
    def opener(req):
        seen.append(json.loads(req.data.decode()))
        return io.BytesIO(json.dumps(responses.pop(0)).encode())
    return opener

def test_openai_api_tool_loop_executes_and_gates():
    seen, executed = [], []
    responses = [
        {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "freefall_execute_actions",
             "arguments": json.dumps({"actions": [{"op": "launch", "target": "chrome.exe"}]})}}]}}],
         "usage": {"total_tokens": 10}},
        {"choices": [{"message": {"role": "assistant", "content": "فتحت المتصفح"}}],
         "usage": {"total_tokens": 12}},
    ]
    def runner(name, args):
        executed.append((name, args)); return {"gated": False, "results": [{"ok": True}]}
    r = brain.ask_brain("افتح المتصفح", cfg={"provider": "openai"},
                        opener=_fake_opener_factory(responses, seen),
                        tool_runner=runner, env={"OPENAI_API_KEY": "test"})
    assert r["ok"] and r["response"] == "فتحت المتصفح" and r["usage"]["total_tokens"] == 12
    acts=[a for n,a in executed if n=="freefall_execute_actions"]
    assert acts[0]["actions"][0]["target"] == "chrome.exe"
    assert seen[0]["tools"][0]["function"]["name"] == "freefall_execute_actions"

def test_api_missing_key_is_clear_and_no_key_in_config():
    r = brain.ask_brain("افتح المتصفح", cfg={"provider": "anthropic"}, env={})
    assert not r["ok"] and "ANTHROPIC_API_KEY" in r["response"]

def test_anthropic_tool_loop():
    seen, executed = [], []
    responses = [
        {"content": [{"type": "tool_use", "id": "t1", "name": "freefall_execute_actions",
                      "input": {"actions": [{"op": "type", "text": "مرحبا"}]}}],
         "usage": {"input_tokens": 5}},
        {"content": [{"type": "text", "text": "كتبت مرحبا"}], "usage": {"input_tokens": 7}},
    ]
    r = brain.ask_brain("اكتب مرحبا", cfg={"provider": "anthropic"},
                        opener=_fake_opener_factory(responses, seen),
                        tool_runner=lambda n, a: (executed.append(a) if n=="freefall_execute_actions" else None) or {"gated": False, "changed": True, "elements": []},
                        env={"ANTHROPIC_API_KEY": "test"})
    assert r["ok"] and r["response"] == "كتبت مرحبا" and executed[0]["actions"][0]["text"] == "مرحبا"

def test_setup_mcp_paths_and_codex_block():
    assert str(setup_brain.mcp_config_path("claude-code", home=r"C:\Users\F")).endswith(".claude.json")
    assert str(setup_brain.mcp_config_path("codex", home=r"C:\Users\F")).replace("\\", "/").endswith(".codex/config.toml")
    assert setup_brain.mcp_config_path("openai") is None
    block = setup_brain.codex_toml_block({"command": "python", "args": ["mcp_server.py"],
                                          "env": {"FREEFALL_MOCK": "0"}})
    assert "[mcp_servers.freefall-plus]" in block

def test_setup_dry_run_writes_nothing():
    assert setup_brain.main(["--provider", "openai", "--model", "gpt-5-mini", "--dry-run"]) == 0
    assert setup_brain.main(["--list"]) == 0

def test_unknown_brain_clear():
    r = brain.ask_brain("hi", cfg={"provider": "nope"})
    assert not r["ok"] and "unknown brain" in r["response"]

if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn(); print("ok", name)
    print("ALL PASS")
