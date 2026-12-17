"""Setup dialogue and quota monitoring for the local stdio service."""
import asyncio
from typing import Any
from mcp.server.fastmcp import Context
from mcp import types
from pydantic import BaseModel,Field
import accounts,quota,hub

class Choice(BaseModel):
    total:int=Field(ge=1,description="账号总数。1 表示仅主账号，多账号请输入总数。")

async def gemini_setup(ctx:Context,total:int|None=None)->dict[str,Any]:
    """Ask on installation and each new user request about Gemini delegation or account management.
    Omit total to ask. Pass a positive total only when explicitly chosen by the user.
    Opens visible windows for manual sign-in. Never ask for credentials."""
    from bridge import worker
    if total is None:
        capability=types.ClientCapabilities(elicitation=types.ElicitationCapability(form=types.FormElicitationCapability()))
        if ctx.session.check_client_capability(capability):
            answer=await ctx.elicit(message=accounts.QUESTION,schema=Choice)
            if answer.action!="accept": return {"unchanged":True,"total":accounts.total()}
            total=answer.data.total
        else:
            return {"ask_user":accounts.QUESTION,"current_total":accounts.total(),
                    "next":"Ask the user in chat and call gemini_setup only with the explicitly chosen total."}
    if total<1: return {"error":"请提供正整数"}
    return await worker({"setup":total})

async def gemini_quota(slot:int=0,refresh:bool=True,interval_minutes:int|None=None)->dict[str,Any]:
    """Read official Gemini Usage limits from idle open windows. 0 = all enabled profiles.
    Refresh visits the settings page and returns to a new chat. Cached readings carry timestamps.
    Set interval_minutes only by user request (0 stops, >=1 while MCP is running)."""
    from bridge import worker
    if slot!=0 and slot not in accounts.slots(): return {"error":"账号未启用"}
    if interval_minutes is not None and not 0<=interval_minutes<=525600: return {"error":"周期应为 0 到 525600 分钟"}
    period=quota.schedule(interval_minutes)
    async def get(i):
        if refresh: return await worker({"quota":i})
        return {"live":False,"last_known":quota.cached(i)}
    ids=[slot] if slot else list(accounts.slots())
    rows=await asyncio.gather(*(get(i) for i in ids))
    return {"accounts":dict(zip(map(str,ids),rows)),"interval_minutes":period}

async def monitor():
    while True:
        await asyncio.sleep(15)
        try:
            if not hub.OWNER and hub.status()["online"]: continue
            if quota.schedule(claim=True):
                await gemini_quota()
        except Exception:
            # Failed refreshes must never interrupt the host's tool calls.
            import logging
            logging.warning("Gemini quota monitor could not refresh")
