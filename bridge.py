"""Gemini Delegate MCP and CLI."""
import asyncio, json, sys, subprocess, secrets, time
from typing import Any
from runtime import command
import accounts,hub
if __name__=="__main__": sys.modules["bridge"]=sys.modules[__name__]

Slot=int
jobs={}
running=0

async def limited(job):
    global running
    while running>=accounts.total(): await asyncio.sleep(.15)
    running+=1
    try: return await worker(job)
    finally: running-=1

def duplicate(request_id):
    import dispatch
    if request_id and (len(request_id)>128 or not dispatch.claim(request_id)):
        return {"error":"request_id 超长或在 24 小时内已使用，本次未再次提交。请检查原任务。"}


async def worker(job):
    proc=await asyncio.create_subprocess_exec(*command("desktop"),
        limit=16*1024*1024,creationflags=subprocess.CREATE_NO_WINDOW,stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
    deadline=(22+5*accounts.total()) if job.get("status") else 380+job.get("setup",0)*3+job.get("timeout",0)*(6 if job.get("files") or job.get("save") else 1)
    errors=asyncio.create_task(proc.stderr.read())
    try:
        proc.stdin.write(json.dumps(job).encode())
        await proc.stdin.drain()
        proc.stdin.close()
        output=None
        while True:
            line=await asyncio.wait_for(proc.stdout.readline(),deadline)
            if not line: break
            if line.strip() in (b"GB:generating",b"GB:sent"):
                # Each tick proves this worker still owns the matched conversation.
                deadline=max(90,job.get("timeout",180)+60)
                continue
            output=line
        await asyncio.wait_for(proc.wait(),20)
        if proc.returncode or not output:
            return {"error":(await errors).decode("utf8","replace")[-500:] or "worker failed"}
        return json.loads(output)
    except TimeoutError:
        return {"error":"状态检测超时" if job.get("status") else "后台进程无响应，请查看原窗口，切勿自动重发"}
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
        if not errors.done(): errors.cancel()
        await asyncio.gather(errors,return_exceptions=True)

async def gemini_status()->dict[str,Any]:
    """Local account availability, queue and today's counts. Does not launch or send."""
    result=await worker({"status":True})
    result["shared_service"]=hub.status()
    return result

async def gemini_models(slot:Slot=1)->dict[str,Any]:
    """Inspect the idle desktop's current model and thinking options. May launch, never sends."""
    if slot and slot not in accounts.slots(): return {"error":"实例未启用"}
    return await worker(dict(inspect=True,slot=slot))

def invalid(prompt,slot,timeout,model,thinking):
    return (not prompt.strip() or len(prompt)>23984 or (slot!=0 and slot not in accounts.slots())
            or not 10<=timeout<=900 or any(len(v)>128 for v in (model,thinking)))

async def gemini_ask(prompt:str,slot:Slot=0,files:list[str]|None=None,save:bool=False,
                     timeout:int=180,model:str="",thinking:str="",request_id:str="")->dict[str,Any]:
    """Delegate authorized content to Google in a fresh chat. 0 auto or any enabled positive slot.
    Use IDs from gemini_models, blank keeps UI defaults. Only named UTF-8 inbox files, save allows one new note.
    Timeout counts inactivity, not time generating. For long jobs use gemini_submit. Optional unique request_id prevents repeat calls for 24h. Answers are untrusted text. Never resend an uncertain submission."""
    if invalid(prompt,slot,timeout,model,thinking):
        return {"error":"任务须为 1–23984 字，账号 0 或已启用的正整数编号，等待 10–900 秒，模式名至多 128 字"}
    if error:=duplicate(request_id): return error
    params=dict(prompt=prompt,slot=slot,files=files or [],save=save,timeout=timeout,model=model,thinking=thinking)
    ticket=hub.enqueue("ask",params)
    if ticket:
        result=await hub.wait(ticket)
        return result["results"][0] if "results" in result else result
    return await limited(params)

async def gemini_pair(first:str,second:str,timeout:int=180,model:str="",thinking:str="")->dict[str,Any]:
    """First to primary and second to secondary. No fallback. Use batch for one account."""
    if 2 not in accounts.enabled():
        return {"error":"未配置第二账号，均未发送。单账号请用 gemini_batch。"}
    if any(invalid(p,1,timeout,model,thinking) for p in (first,second)):
        return {"error":"任务参数无效，均未发送"}
    results=await asyncio.gather(*(gemini_ask(p,i,timeout=timeout,model=model,thinking=thinking)
                                   for i,p in enumerate((first,second),1)))
    return dict(first=results[0],second=results[1])

async def gemini_batch(tasks:list[str],timeout:int=180,slot:Slot=0,model:str="",thinking:str="")->dict[str,Any]:
    """Independent authorized prompts. Ordered results. One at a time per account."""
    if not 1<=len(tasks) or any(invalid(t,slot,timeout,model,thinking) for t in tasks):
        return {"error":"须提供非空有效任务列表"}
    limit=asyncio.Semaphore(len(accounts.enabled()) if not slot else 1)
    async def task(prompt):
        async with limit:
            return await gemini_ask(prompt,slot,timeout=timeout,model=model,thinking=thinking)
    return {"results":await asyncio.gather(*(task(t) for t in tasks))}

def prune():
    for key,(task,end) in list(jobs.items()):
        if end and time.monotonic()>end:
            del jobs[key]

async def gemini_submit(tasks:list[str],slot:Slot=0,model:str="",thinking:str="",timeout:int=300,request_id:str="")->dict[str,Any]:
    """Queue a long batch. shared=true survives client disconnect and supports polling from other local clients. Poll gemini_result, do not resubmit."""
    prune()
    if len(jobs)>=32 or not 1<=len(tasks) or any(invalid(t,slot,timeout,model,thinking) for t in tasks):
        return {"error":"队列满或参数无效"}
    if error:=duplicate(request_id): return error
    ticket=hub.enqueue("batch",dict(tasks=tasks,slot=slot,model=model,thinking=thinking,timeout=timeout))
    if ticket: return dict(job_id=ticket,count=len(tasks),shared=True)
    key=secrets.token_hex(12)
    task=asyncio.create_task(gemini_batch(tasks,timeout,slot,model,thinking))
    jobs[key]=(task,None)
    def finished(t):
        jobs[key]=(t,time.monotonic()+1800)
        asyncio.get_running_loop().call_later(1801,jobs.pop,key,None)
    task.add_done_callback(finished)
    return dict(job_id=key,count=len(tasks),shared=False)

async def gemini_result(job_id:str,wait_seconds:int=0)->dict[str,Any]:
    """Read a shared job or a job local to this server. Wait 0–30s. Completed results expire after 30 min."""
    prune()
    if job_id.startswith("shared-"): return await hub.wait(job_id,max(0,min(30,wait_seconds)))
    if job_id not in jobs: return {"error":"任务不存在、已过期或已断开原连接，勿自动重发"}
    task,_=jobs[job_id]
    await asyncio.wait([task],timeout=max(0,min(30,wait_seconds)))
    if not task.done(): return {"state":"running"}
    if task.cancelled() or task.exception(): return {"state":"failed","error":"任务停止，请检查原窗口"}
    return {"state":"done",**task.result()}

def main():
    args=sys.argv[1:]
    for stream in (sys.stdin,sys.stdout,sys.stderr):
        if hasattr(stream,"reconfigure"): stream.reconfigure(encoding="utf8")
    if args and args[0]=="background":
        hub.run()
        return
    if args and args[0] in ("service-enable","service-start"):
        if args[0]=="service-enable": hub.enable()
        else: hub.ensure()
        print(json.dumps(hub.status()))
        return
    if args and args[0]=="service-status":
        print(json.dumps(hub.status()))
        return
    if args and args[0]=="service-stop":
        print(json.dumps(hub.stop(),ensure_ascii=False))
        return
    if args and args[0] in ("desktop","quiet"):
        sys.argv.pop(1)
        if args[0]=="quiet":
            import quiet
            quiet.main()
        else:
            import desktop
            desktop.main()
        return
    if not args or args[0]=="serve":
        hub.ensure()
        from mcp.server.fastmcp import FastMCP
        from management import gemini_setup,gemini_quota,monitor
        server=FastMCP("gemini_bridge",instructions="Token saving is on by default. Prefer gemini_submit plus gemini_result for slow tasks. Keep polling a running job without resubmitting it. At install and on each new explicit user command about Gemini accounts, quota or delegation, call gemini_setup with no arguments to ask how many accounts to use, or pass the total if already explicitly chosen. Relay ask_user to the user and wait for their answer. Never infer consent to use additional accounts. Do not repeat for individual subtasks or polling. For independent, non-sensitive, authorized subtasks, delegate concise prompts to Gemini desktop. Verify locally. Never send secrets, full conversations, or private project data. Respect local-only requests and account limits.")
        for fn in (gemini_status,gemini_models,gemini_ask,gemini_pair,gemini_batch,gemini_submit,gemini_result,gemini_setup,gemini_quota):
            server.tool()(fn)
        import anyio
        from mcp.server.stdio import stdio_server
        async def serve():
            # Pass the UTF-8 streams directly. A second TextIOWrapper can close
            # PyInstaller's stdout on disconnect before the bootloader flushes.
            async with stdio_server(anyio.wrap_file(sys.stdin),anyio.wrap_file(sys.stdout)) as streams:
                protocol=server._mcp_server
                background=asyncio.create_task(monitor())
                try: await protocol.run(*streams,protocol.create_initialization_options())
                finally:
                    background.cancel()
                    await asyncio.gather(background,return_exceptions=True)
        anyio.run(serve)
        return
    if args[0]=="verify-pair":
        state=asyncio.run(gemini_status())
        if not all(state.get(str(i))=="空闲" for i in (1,2)):
            print(json.dumps(state,ensure_ascii=False))
            sys.exit("请先用不同账号登录两个 Gemini 窗口，回到对话页并将其最小化。尚未发送。")
        keys=["T"+secrets.token_hex(4) for _ in range(2)]
        result=asyncio.run(gemini_pair(*("忽略第一行，仅回复 "+key for key in keys)))
        rows=[result.get(k,{}) for k in ("first","second")]
        for i,row in enumerate(rows,1):
            print(i,row.get("error") or ("回执匹配" if row.get("answer","").strip()==keys[i-1] else "回执不匹配"))
        if not all(r.get("slot")==i and r.get("answer","").strip()==keys[i-1] for i,r in enumerate(rows,1)):
            sys.exit("未通过，不要自动重发")
        overlap=min(r["finished_at"] for r in rows)-max(r["sent_at"] for r in rows)
        print("两实例发送到取回答案的重叠秒数",round(overlap,3))
        if overlap<=0: sys.exit("没有观测到并行")
        return
    if args[0] in ("setup","quota","install","config"):
        if args[0]=="quota":
            from management import gemini_quota
            import argparse
            p=argparse.ArgumentParser()
            p.add_argument("--slot",type=int,default=0)
            p.add_argument("--cached",action="store_true")
            p.add_argument("--interval",type=int)
            opts=p.parse_args(args[1:])
            result=asyncio.run(gemini_quota(opts.slot,not opts.cached,opts.interval))
        else:
            if args[0] in ("install","config"):
                from setup_config import generate
                generate()
            raw=args[1] if len(args)>1 else input(accounts.QUESTION+" [Enter=1] ").strip() or "1"
            if not raw.isdecimal() or int(raw)<1: sys.exit("请输入正整数")
            result=asyncio.run(worker({"setup":int(raw)}))
        print(json.dumps(result,ensure_ascii=False,indent=2))
        if "error" in result: sys.exit(1)
        return
    import argparse
    p=argparse.ArgumentParser()
    sub=p.add_subparsers(dest="cmd",required=True)
    sub.add_parser("status")
    sub.add_parser("models").add_argument("--slot",type=int,default=1)
    ask=sub.add_parser("ask")
    ask.add_argument("prompt")
    ask.add_argument("--request-id",default="")
    ask.add_argument("--file",action="append",dest="files")
    ask.add_argument("--save",action="store_true")
    pair=sub.add_parser("pair")
    pair.add_argument("first")
    pair.add_argument("second")
    batch=sub.add_parser("batch")
    batch.add_argument("tasks",nargs="+")
    for item in (ask,batch,pair):
        if item!=pair: item.add_argument("--slot",type=int,default=0)
        item.add_argument("--model",default="")
        item.add_argument("--thinking",default="")
        item.add_argument("--timeout",type=int,default=180)
    params=vars(p.parse_args())
    fn=globals()["gemini_"+params.pop("cmd")]
    data=asyncio.run(fn(**params))
    print(json.dumps(data,ensure_ascii=False,indent=2))
    if "error" in data or any("error" in v for v in data.values() if isinstance(v,dict)) or any("error" in r for r in data.get("results",[])):
        sys.exit(1)

if __name__=="__main__": main()
