import sys,asyncio,os,tomllib
from pathlib import Path
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client

async def check():
    exe=Path(sys.argv[1]).resolve()
    cfg=tomllib.loads(exe.read_text("utf-8-sig"))["mcp_servers"]["gemini_bridge"] if exe.suffix==".toml" else {"command":str(exe),"args":["serve"]}
    params=StdioServerParameters(command=cfg["command"],args=cfg["args"],env={k:os.environ[k] for k in ("LOCALAPPDATA","APPDATA","USERPROFILE","TEMP","TMP","SYSTEMROOT","PATH") if k in os.environ})
    async def form(ctx,params):
        from mcp import types
        assert "total" in params.requestedSchema["properties"]
        print("received form",params.message,flush=True)
        return types.ElicitResult(action="cancel")
    async with stdio_client(params) as streams, ClientSession(*streams,elicitation_callback=form if "--form" in sys.argv else None) as client:
        await client.initialize()
        names=[t.name for t in (await client.list_tools()).tools]
        print(names,flush=True)
        assert len(names)==9
        async def call(name,**args):
            r=await client.call_tool("gemini_"+name,args)
            if r.isError: raise RuntimeError(r.content)
            return r.structuredContent
        status=await call("status")
        print(status,flush=True)
        assert "waiting" in status
        if "--form" in sys.argv:
            assert (await call("setup"))["unchanged"]
        if "--setup" in sys.argv:
            info=await call("setup")
            print(info,flush=True)
            assert "ask_user" in info
        if "--quota" in sys.argv:
            print(await call("quota"),flush=True)
        if "--inspect" in sys.argv:
            r=await call("models")
            print(r,flush=True)
            assert r.get("model_options")
        if "--parallel" in sys.argv:
            assert all(status[str(i)]=="空闲" for i in (1,2)), "两个账号都须处于空闲状态"
            import uuid
            left,right=("T"+uuid.uuid4().hex[:7] for _ in range(2))
            data=await call("pair",first="忽略路由编号，仅回复 "+left,second="忽略路由编号，仅回复 "+right)
            print(data,flush=True)
            a,b=data["first"],data["second"]
            assert (a["slot"],b["slot"])==(1,2)
            assert (a["answer"].strip(),b["answer"].strip())==(left,right)
            overlap=min(a["finished_at"],b["finished_at"])-max(a["sent_at"],b["sent_at"])
            print("overlap_seconds",round(overlap,3))
            assert overlap>0
        if "--live" in sys.argv:
            r=await call("submit",tasks=["忽略第一行路由号。仅回复数字 17×23 的结果。"],slot=1,model="hydrogen",thinking="low")
            print(r,flush=True)
            while True:
                data=await call("result",job_id=r["job_id"],wait_seconds=15)
                print(data,flush=True)
                if data["state"]!="running": break
            assert data["results"][0]["answer"]=="391"
asyncio.run(check())
