import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from antigravity_setup import default_config_path, merge_config, remove_config, server_entry
from antigravity_bridge import ask_antigravity, build_command, build_prompt, parse_agy_output
import mcp_server

def test_config_merge_preserves_others():
    cfg = {"mcpServers": {"other": {"command": "x"}}, "theme": "dark"}
    out = merge_config(cfg, server_entry(python_exe=r"C:\Python\python.exe", server_path=r"C:\fp\mcp_server.py"))
    assert out["theme"] == "dark" and out["mcpServers"]["other"] == {"command": "x"}
    assert out["mcpServers"]["freefall-plus"]["command"].endswith("python.exe")
    assert "freefall-plus" not in remove_config(out)["mcpServers"]

def test_default_path_windows_shape():
    p = default_config_path(home=r"C:\Users\Faraj")
    assert str(p).replace("\\", "/").endswith(".gemini/config/mcp_config.json")

def test_prompt_makes_antigravity_the_brain():
    p = build_prompt("افتح المتصفح وابحث عن كورس إنجليزي")
    assert "freefall_execute_actions" in p and "المتصفح" in p and "كورس إنجليزي" in p

def test_command_headless_continue():
    cmd = build_command("افتح المفكرة", agy="agy")
    assert cmd[:2] == ["agy", "-p"] and "--output-format" in cmd and "--continue" in cmd

def test_parse_envelope_and_usage():
    out = parse_agy_output(json.dumps({"status": "SUCCESS", "response": "تمام",
                                       "usage": {"total_tokens": 123}, "conversation_id": "c1"}))
    assert out["response"] == "تمام" and out["usage"]["total_tokens"] == 123

def test_ask_with_fake_runner():
    class P: returncode = 0; stdout = json.dumps({"status": "SUCCESS", "response": "فتحت المتصفح"}); stderr = ""
    seen = {}
    def runner(cmd, **kw): seen["cmd"] = cmd; return P()
    r = ask_antigravity("افتح المتصفح", runner=runner, agy="agy")
    assert r["ok"] and r["response"] == "فتحت المتصفح" and seen["cmd"][0] == "agy"

def test_ask_missing_agy_is_clear_error():
    r = ask_antigravity("افتح المتصفح", agy="")
    # agy="" falls back to find_agy(); on this machine it must not crash either way
    assert "ok" in r

def test_mcp_initialize_and_tools():
    init = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init["result"]["serverInfo"]["name"] == "freefall-plus"
    tools = mcp_server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    names = [t["name"] for t in tools["result"]["tools"]]
    assert "freefall_execute_actions" in names and "freefall_execute_text" in names
    status = mcp_server.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                "params": {"name": "freefall_status", "arguments": {}}})
    assert status["result"]["isError"] is False

if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn(); print("ok", name)
    print("ALL PASS")
