"""Choose the Freefall Plus brain and install its MCP entry (Windows).

Usage:
  python setup_brain.py --list
  python setup_brain.py --provider claude-code [--model NAME] [--dry-run]
  python setup_brain.py --provider openai --model gpt-5-mini
  python setup_brain.py --provider openai-compatible --base-url URL --model NAME
  python setup_brain.py --provider ollama --model qwen2.5:7b
  python setup_brain.py --provider antigravity --uninstall   (remove MCP entry)

Writes freefall.config.json (provider/model/base_url only — API keys stay in
environment variables, never in files) and, for CLI brains, merges the
freefall-plus MCP server into that tool's own config, preserving other
servers and backing up before writing. Stdlib only.
"""
import argparse, json, os, shutil, sys, time
from pathlib import Path

from brain import PROVIDERS, CONFIG_PATH, HERE
from antigravity_setup import merge_config, remove_config, server_entry, load_config as load_json

def mcp_config_path(provider, home=None):
    home = Path(home or Path.home())
    return {
        "antigravity": home / ".gemini" / "config" / "mcp_config.json",
        "claude-code": home / ".claude.json",
        "gemini-cli": home / ".gemini" / "settings.json",
        "codex": home / ".codex" / "config.toml",
    }.get(provider)

def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    backup = None
    if path.exists():
        backup = path.with_suffix(path.suffix + f".bak-{int(time.time())}")
        shutil.copy2(path, backup)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return backup

def codex_toml_block(entry):
    args = ", ".join(json.dumps(a) for a in entry["args"])
    return ('\n[mcp_servers.freefall-plus]\n'
            f'command = {json.dumps(entry["command"])}\n'
            f'args = [{args}]\n'
            '[mcp_servers.freefall-plus.env]\n'
            f'FREEFALL_MOCK = {json.dumps(entry["env"]["FREEFALL_MOCK"])}\n')

def install_mcp(provider, dry_run=False, uninstall=False, home=None, mock=False):
    """Merge/remove freefall-plus in the CLI brain's own MCP config."""
    path = mcp_config_path(provider, home)
    if path is None:
        return None  # API brains need no MCP install; brain.py runs the loop
    entry = server_entry(mock=mock)
    if provider == "codex":
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        block = codex_toml_block(entry)
        if uninstall:
            new = text.replace(block, "\n")
        elif "[mcp_servers.freefall-plus]" in text:
            new = text  # already installed; leave user edits alone
        else:
            new = text.rstrip() + "\n" + block
        print(f"Codex config: {path}\n{block}")
        if not dry_run and new != text:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists():
                shutil.copy2(path, path.with_suffix(f".toml.bak-{int(time.time())}"))
            path.write_text(new, encoding="utf-8")
        return path
    config = load_json(path)
    new = remove_config(config) if uninstall else merge_config(config, entry)
    print(f"{provider} MCP config: {path}")
    print(json.dumps(new.get("mcpServers", {}).get("freefall-plus"), ensure_ascii=False, indent=2))
    if provider == "claude-code" and not uninstall:
        # brain.py also passes --mcp-config explicitly, so headless runs work
        # even before Claude Code picks up the user-scope entry.
        local = HERE / "mcp.claude.json"
        print(f"Claude headless MCP file: {local}")
        if not dry_run:
            write_json(local, {"mcpServers": {"freefall-plus": entry}})
    if not dry_run:
        backup = write_json(path, new)
        if backup:
            print(f"Backup: {backup}")
    return path

def main(argv=None):
    ap = argparse.ArgumentParser(description="Choose the Freefall Plus brain (any LLM)")
    ap.add_argument("--provider", choices=sorted(PROVIDERS))
    ap.add_argument("--model", default="")
    ap.add_argument("--base-url", default="")
    ap.add_argument("--key-env", default="", help="env var NAME holding the API key (never the key itself)")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--uninstall", action="store_true", help="remove MCP entry for a CLI brain")
    ap.add_argument("--mock", action="store_true")
    args = ap.parse_args(argv)
    if args.list or not args.provider:
        print("Brains (provider: kind — label):")
        for name, info in PROVIDERS.items():
            print(f"  {name}: {info['kind']} — {info['label']}")
        if not args.provider:
            return 0
    info = PROVIDERS[args.provider]
    cfg = {"provider": args.provider}
    if args.model:
        cfg["model"] = args.model
    if args.base_url:
        cfg["base_url"] = args.base_url
    if args.key_env:
        cfg["key_env"] = args.key_env
    print(f"Brain config: {CONFIG_PATH}\n{json.dumps(cfg, ensure_ascii=False, indent=2)}")
    if info["kind"].startswith("api"):
        key_env = args.key_env or info.get("key_env") or ""
        if key_env:
            print(f"حط مفتاحك في متغير البيئة {key_env} (مش في أي ملف):  setx {key_env} \"...\"")
    install_mcp(args.provider, dry_run=args.dry_run, uninstall=args.uninstall, mock=args.mock)
    if args.dry_run:
        print("Dry run: nothing written.")
        return 0
    if not args.uninstall:
        write_json(CONFIG_PATH, cfg)
        print(f"تمام: العقل بقى {info['label']}. شغّل run-overlay.bat واتكلم.")
        if info["kind"] == "cli":
            print("أعد تشغيل أداة النموذج مرة عشان تلقط خادم freefall-plus.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
