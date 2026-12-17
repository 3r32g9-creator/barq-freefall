import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["FREEFALL_MOCK"]="1"
import screen, mcp_server, brain

def test_gate():
    g=screen.FrameGate(min_interval_ms=0)
    a=screen.synthetic_png(seed=1); b=screen.synthetic_png(seed=2)
    assert g.check(a)[0] and not g.check(a)[0] and g.check(b)[0]
def test_observe_and_mcp_image():
    o=screen.observe(force=True)
    assert o["image_b64"] and o["elements"] and o["changed"]
    r=mcp_server.handle({"jsonrpc":"2.0","id":1,"method":"tools/call",
        "params":{"name":"freefall_observe","arguments":{"force":True}}})
    kinds=[c["type"] for c in r["result"]["content"]]
    assert "image" in kinds and "text" in kinds, kinds
def test_modes():
    os.environ["FREEFALL_MODE"]="dry-run"
    r=mcp_server.call_tool("freefall_execute_actions",{"actions":[{"action":"click","x":1,"y":2}]})
    assert r["mode"]=="dry-run" and r["results"]==[]
    os.environ["FREEFALL_MODE"]="drive"
def test_api_vision_loop():
    seen=[]
    def opener(req):
        payload=json.loads(req.data.decode()); seen.append(payload)
        class R:
            def __enter__(s): return s
            def __exit__(s,*a): pass
            def read(s):
                if len(seen)==1:
                    return json.dumps({"choices":[{"message":{"tool_calls":[
                        {"id":"1","function":{"name":"freefall_execute_actions",
                         "arguments":json.dumps({"actions":[{"action":"click","x":475,"y":98}]})}}]}}]}).encode()
                return json.dumps({"choices":[{"message":{"content":"تمام، ضغطت ابحث"}}]}).encode()
        return R()
    ran=[]
    def runner(name,args):
        if name=="freefall_observe": return screen.observe(force=True)
        ran.append(args); return {"gated":False,"results":[{"ok":True}]}
    out=brain.ask_openai_compatible("openai",brain.PROVIDERS["openai"],"ابحث عن كذا",
        {"model":"m"},opener=opener,tool_runner=runner,env={"OPENAI_API_KEY":"x"})
    assert out["ok"] and ran, out
    first=json.dumps(seen[0],ensure_ascii=False)
    assert "image_url" in first and "ابحث" in first  # model saw screen+elements
    second=json.dumps(seen[1],ensure_ascii=False)
    assert "screen_after" in second  # fresh frame verified after acting
if __name__=="__main__":
    test_gate(); test_observe_and_mcp_image(); test_modes(); test_api_vision_loop()
    print("screen/vision tests OK")
