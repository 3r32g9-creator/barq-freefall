"""Freefall Plus MCP stdio server for Google Antigravity (and any MCP client).

Tools: freefall_status, freefall_parse, freefall_execute_text.
Risky text is gated unless confirmed=true. FREEFALL_MOCK=1 = dry-run executor.
Stdlib JSON-RPC over stdio; freefall_win is imported lazily on first tool call
that needs it, so initialize/tools/list work anywhere.
"""
import json, os, sys

TOOLS = [
    {"name": "freefall_status", "description": "Freefall Plus status and mode (standalone executor exposed to Antigravity).",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "freefall_parse", "description": "Parse an Arabic/English voice-style command into an action batch without executing.",
     "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}},
    {"name": "freefall_execute_actions",
     "description": "Execute a structured action batch planned by Antigravity on this Windows PC in milliseconds. Actions: launch{target}, type{text}, key{keys}, click{x,y}, move{x,y}, uia_click{name}, scroll{dy}, window{op}, wait{ms}, screenshot{path?}. Risky batches are gated unless confirmed=true.",
     "inputSchema": {"type": "object", "properties": {
         "actions": {"type": "array", "items": {"type": "object"}},
         "confirmed": {"type": "boolean", "default": False}},
         "required": ["actions"]}},
    {"name": "freefall_observe",
     "description": "SEE the screen like Skydive/Freefall: returns a change-gated screenshot image plus the foreground window UI element table (name/type/rect/centre) and the monitor list. monitor: 0=whole virtual desktop (all screens), 1=primary, 2..=other screens. Click coordinates are virtual-desktop pixels (can be negative on secondary screens). Call BEFORE acting and after each batch to verify. Unchanged screens return changed=false with no image.",
     "inputSchema": {"type": "object", "properties": {
         "force": {"type": "boolean", "default": False},
         "monitor": {"type": "integer", "default": 1}}}},
    {"name": "freefall_monitors",
     "description": "List all displays (index/x/y/w/h/primary). Index 0 is the whole virtual desktop.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "freefall_guide",
     "description": "GUIDE mode drawing: render annotations ON the user's screen (circle/rect/arrow/label/point with x,y and label) and fly the companion cursor to the first target. Executes nothing. Use to show the user where to click.",
     "inputSchema": {"type": "object", "properties": {
         "annotations": {"type": "array", "items": {"type": "object"}}},
         "required": ["annotations"]}},
    {"name": "freefall_companion",
     "description": "Fly the animated companion cursor to (x, y) with an optional label, pulsing on arrival. Executes nothing.",
     "inputSchema": {"type": "object", "properties": {
         "x": {"type": "integer"}, "y": {"type": "integer"},
         "label": {"type": "string", "default": ""}},
         "required": ["x", "y"]}},
    {"name": "freefall_execute_text",
     "description": "Execute an Arabic/English command batch on this Windows PC in milliseconds. Risky commands (delete/pay/password/send) are gated unless confirmed=true.",
     "inputSchema": {"type": "object", "properties": {
         "text": {"type": "string"}, "confirmed": {"type": "boolean", "default": False}},
         "required": ["text"]}},
]

def _executor():
    from freefall_win import MockExecutor, WindowsExecutor
    if os.environ.get("FREEFALL_MOCK") == "1" or sys.platform != "win32":
        return MockExecutor()
    return WindowsExecutor()

_EXECUTOR = None
def call_tool(name, args):
    global _EXECUTOR
    args = args or {}
    if name == "freefall_status":
        return {"ok": True, "platform": sys.platform,
                "mock": os.environ.get("FREEFALL_MOCK") == "1" or sys.platform != "win32",
                "note": "Antigravity is the mandatory brain; Freefall executes. Calls draw on Antigravity usage."}
    if name == "freefall_observe":
        import screen
        return screen.observe(force=bool(args.get("force")),
                              monitor=int(args.get("monitor") or 1))
    if name == "freefall_monitors":
        import screen
        return {"monitors": screen.list_monitors()}
    if name == "freefall_guide":
        import companion
        return companion.companion().draw(args.get("annotations") or [])
    if name == "freefall_companion":
        import companion
        return companion.companion().fly_to(int(args["x"]), int(args["y"]),
                                            args.get("label", ""))
    if name == "freefall_parse":
        from freefall_win import parse, risk
        return {"actions": parse(args.get("text", "")), "risk": risk(args.get("text", ""))}
    if name == "freefall_execute_actions":
        from freefall_win import risk
        actions = args.get("actions") or []
        blob = json.dumps(actions, ensure_ascii=False)
        r = risk(blob)
        if r["requires_confirmation"] and not args.get("confirmed"):
            return {"gated": True, "risk": r, "actions": actions, "results": []}
        mode = os.environ.get("FREEFALL_MODE", "drive").lower()
        if mode in ("dry-run", "guide"):
            drawn = None
            if mode == "guide":  # actually draw on screen + fly companion
                try:
                    import companion
                    anns = companion.annotations_for_actions(actions)
                    if anns:
                        drawn = companion.companion().draw(anns)
                except Exception as e:
                    drawn = {"error": str(e)}
            return {"gated": False, "mode": mode, "risk": r, "planned": actions,
                    "drawn": drawn, "results": [],
                    "note": "mode=%s: drawn on screen only, nothing executed" % mode}
        if _EXECUTOR is None:
            _EXECUTOR = _executor()
        return {"gated": False, "risk": r, "results": _EXECUTOR.batch(actions)}
    if name == "freefall_execute_text":
        from freefall_win import execute_text
        if _EXECUTOR is None:
            _EXECUTOR = _executor()
        return execute_text(args.get("text", ""), _EXECUTOR, confirmed=bool(args.get("confirmed")))
    raise ValueError(f"unknown tool {name}")

def handle(req):
    method, rid = req.get("method"), req.get("id")
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": rid, "result": {
            "protocolVersion": (req.get("params") or {}).get("protocolVersion", "2024-11-05"),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "freefall-plus", "version": "1.0.0"}}}
    if method in ("notifications/initialized", "notifications/cancelled"):
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": rid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS}}
    if method == "tools/call":
        params = req.get("params") or {}
        try:
            result = call_tool(params.get("name"), params.get("arguments"))
            content = []
            if isinstance(result, dict) and result.get("image_b64"):
                content.append({"type": "image", "data": result["image_b64"],
                                "mimeType": result.get("mime", "image/png")})
                slim = {k: v for k, v in result.items() if k != "image_b64"}
            else:
                slim = result
            content.append({"type": "text", "text": json.dumps(slim, ensure_ascii=False)})
            return {"jsonrpc": "2.0", "id": rid, "result": {
                "content": content,
                "structuredContent": slim, "isError": False}}
        except Exception as e:
            return {"jsonrpc": "2.0", "id": rid, "result": {
                "content": [{"type": "text", "text": str(e)}], "isError": True}}
    if rid is None:
        return None
    return {"jsonrpc": "2.0", "id": rid,
            "error": {"code": -32601, "message": f"method not found: {method}"}}

def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            resp = handle(json.loads(line))
        except Exception as e:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(e)}}
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()

if __name__ == "__main__":
    main()
