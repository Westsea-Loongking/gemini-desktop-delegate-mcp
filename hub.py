"""Optional per-Windows-user queue. No socket, no credentials, no cross-session replay."""
import asyncio
import json
import os
import secrets
import sqlite3
import subprocess
import sys
import time
from contextlib import closing,contextmanager
from pathlib import Path

import msvcrt
import win32crypt

from runtime import DATA

DB=DATA/".locks"/"service.sqlite3"
ENABLED=DATA/'shared.enabled'
OWNER=None
TTL=1800

def seal(value):
    raw=json.dumps(value,ensure_ascii=False).encode("utf8")
    return win32crypt.CryptProtectData(raw,"Gemini Delegate",None,None,None,1)

def unseal(blob):
    return json.loads(win32crypt.CryptUnprotectData(blob,None,None,None,1)[1])

@contextmanager
def database():
    DB.parent.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(DB,timeout=5)) as db,db:
        db.execute("CREATE TABLE IF NOT EXISTS host(id INTEGER PRIMARY KEY,pid INTEGER,epoch TEXT,beat REAL,stopping INTEGER)")
        db.execute("CREATE TABLE IF NOT EXISTS work(id TEXT PRIMARY KEY,epoch TEXT,state TEXT,body BLOB,expires REAL)")
        yield db

def host(db):
    row=db.execute("SELECT pid,epoch,beat,stopping FROM host WHERE id=1").fetchone()
    return row if row and -5<=time.time()-row[2]<12 else None

def status():
    if not DB.exists(): return {"online":False}
    with database() as db:
        row=host(db)
        if not row: return {"online":False}
        counts=dict(db.execute("SELECT state,count(*) FROM work WHERE epoch=? AND state IN ('queued','running') GROUP BY state",(row[1],)))
        return {"online":True,"pid":row[0],"stopping":bool(row[3]),**counts}

def ensure():
    """Only auto-start for the exact installation opted into by this user."""
    if OWNER or not ENABLED.exists() or status()["online"]: return
    target=Path(sys.executable).resolve()
    if not getattr(sys,"frozen",False) or ENABLED.read_text("utf8")!=str(target): return
    # Competing starters are harmless: run() holds the per-user process lock.
    subprocess.Popen([str(target),"background"],cwd=target.parent,
                     creationflags=subprocess.CREATE_NO_WINDOW,stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    for _ in range(60):
        if status()["online"]: return
        time.sleep(.15)

def enable():
    if not getattr(sys,"frozen",False): raise RuntimeError("请使用打包版管理自动启动")
    DATA.mkdir(parents=True,exist_ok=True)
    ENABLED.write_text(str(Path(sys.executable).resolve()),"utf8")
    ensure()
    return status()

def stop():
    ENABLED.unlink(missing_ok=True)
    with database() as db:
        db.execute("UPDATE host SET stopping=1 WHERE id=1")
    return {"stopping":True,"note":"已接收的任务处理完毕后退出"}

def enqueue(kind,params):
    if OWNER or not DB.exists(): return None
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        row=host(db)
        if not row or row[3]: return None
        if db.execute("SELECT count(*) FROM work WHERE state IN ('queued','running')").fetchone()[0]>=128:
            raise RuntimeError("共享队列已满，未发送")
        ticket="shared-"+secrets.token_hex(16)
        db.execute("INSERT INTO work VALUES(?,?,'queued',?,NULL)",(ticket,row[1],seal([kind,params])))
        return ticket

def lookup(ticket):
    with database() as db:
        row=db.execute("SELECT epoch,state,body,expires FROM work WHERE id=?",(ticket,)).fetchone()
        if not row or (row[3] is not None and time.time()>=row[3]):
            return {"error":"任务不存在或结果已过期，不要自动重发"}
        if row[1]=="done":
            return {"state":"done",**unseal(row[2])}
        current=host(db)
        if not current or current[1]!=row[0] or row[1]=="interrupted":
            return {"state":"interrupted","error":"共享服务中断，可能已经发送，请检查原窗口"}
        return {"state":"running","phase":row[1]}

async def wait(ticket,seconds=None):
    deadline=None if seconds is None else time.monotonic()+seconds
    while True:
        item=lookup(ticket)
        if item.get("state")!="running" or (deadline is not None and time.monotonic()>=deadline):
            return item
        await asyncio.sleep(.5)

def register():
    global OWNER
    OWNER=secrets.token_hex(16)
    with database() as db:
        db.execute("UPDATE work SET state='interrupted',body=NULL,expires=? WHERE state IN ('queued','running')",(time.time()+TTL,))
        db.execute("INSERT OR REPLACE INTO host VALUES(1,?,?,?,0)",(os.getpid(),OWNER,time.time()))

def claim():
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        row=db.execute("SELECT id,body FROM work WHERE epoch=? AND state='queued' ORDER BY rowid LIMIT 1",(OWNER,)).fetchone()
        if row:
            db.execute("UPDATE work SET state='running',body=NULL WHERE id=?",(row[0],))
        return row

async def execute(ticket,blob):
    import bridge
    try:
        kind,params=unseal(blob)
        if kind=="ask":
            result={"results":[await bridge.gemini_ask(**params)]}
        elif kind=="batch":
            result=await bridge.gemini_batch(**params)
        else:
            raise ValueError("unsupported request")
    except Exception:
        result={"error":"后台任务未能完成，请检查原窗口，勿自动重发"}
    with database() as db:
        db.execute("UPDATE work SET state='done',body=?,expires=? WHERE id=? AND epoch=?",
                   (seal(result),time.time()+TTL,ticket,OWNER))

async def serve():
    import management
    register()
    watching=asyncio.create_task(management.monitor())
    active=set()
    try:
        while True:
            with database() as db:
                db.execute("UPDATE host SET beat=? WHERE id=1 AND epoch=?",(time.time(),OWNER))
                db.execute("DELETE FROM work WHERE expires<?",(time.time(),))
                stopping=db.execute("SELECT stopping FROM host WHERE id=1").fetchone()[0]
            while len(active)<32 and (item:=claim()):
                task=asyncio.create_task(execute(*item))
                active.add(task)
                task.add_done_callback(active.discard)
            if stopping and not active: break
            await asyncio.sleep(.7)
    finally:
        watching.cancel()
        await asyncio.gather(watching,return_exceptions=True)
        with database() as db:
            db.execute("DELETE FROM host WHERE epoch=?",(OWNER,))

def run():
    DB.parent.mkdir(parents=True,exist_ok=True)
    with DB.with_suffix(".lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:
            return
        asyncio.run(serve())
