"""Merge Freefall Plus into Google Antigravity's MCP config (Windows).

Default config: %USERPROFILE%\\.gemini\\config\\mcp_config.json
Preserves other servers, backs up before writing, supports --dry-run/--uninstall.
Stdlib only. Run: python antigravity_setup.py [--dry-run|--uninstall] [--config PATH]
"""
import argparse, json, os, shutil, sys, time
from pathlib import Path

SERVER_NAME = "freefall-plus"

def default_config_path(home=None):
    return Path(home or Path.home()) / ".gemini" / "config" / "mcp_config.json"

def server_entry(python_exe=None, server_path=None, mock=False):
    here = Path(__file__).resolve().parent
    entry = {
        "command": str(python_exe or sys.executable),
        "args": [str(server_path or here / "mcp_server.py")],
        "env": {"FREEFALL_MOCK": "1" if mock else "0"},
    }
    return entry

def load_config(path):
    if not Path(path).exists():
        return {}
    text = Path(path).read_text(encoding="utf-8").strip()
    if not text:
        return {}
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("mcp_config.json root must be a JSON object")
    return data

def merge_config(config, entry, name=SERVER_NAME):
    out = dict(config)
    servers = dict(out.get("mcpServers") or {})
    servers[name] = entry
    out["mcpServers"] = servers
    return out

def remove_config(config, name=SERVER_NAME):
    out = dict(config)
    servers = dict(out.get("mcpServers") or {})
    servers.pop(name, None)
    out["mcpServers"] = servers
    return out

def write_config(path, config):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    backup = None
    if path.exists():
        backup = path.with_suffix(f".json.bak-{int(time.time())}")
        shutil.copy2(path, backup)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return backup

def main(argv=None):
    ap = argparse.ArgumentParser(description="Connect Freefall Plus to Antigravity via MCP")
    ap.add_argument("--config", default=str(default_config_path()))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--uninstall", action="store_true")
    ap.add_argument("--mock", action="store_true", help="dry-run executor inside MCP server")
    args = ap.parse_args(argv)
    path = Path(args.config)
    config = load_config(path)
    new = remove_config(config) if args.uninstall else merge_config(config, server_entry(mock=args.mock))
    print(f"Config: {path}")
    print(json.dumps(new, ensure_ascii=False, indent=2))
    if args.dry_run:
        print("Dry run: nothing written.")
        return 0
    backup = write_config(path, new)
    print("Removed." if args.uninstall else "Connected. Restart Antigravity, then check Settings > Customizations > Installed > MCP Servers.")
    if backup:
        print(f"Backup: {backup}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
