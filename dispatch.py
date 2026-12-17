from runtime import DATA
"""Short-lived scheduling tickets and aggregate counts only. No task content."""
import sqlite3,time,hashlib
import accounts
from contextlib import contextmanager, closing, ExitStack
from pathlib import Path
from datetime import date

DB=DATA/".locks"/"dispatch.sqlite3"

@contextmanager
def database():
    DB.parent.mkdir(exist_ok=True,parents=True)
    with closing(sqlite3.connect(DB,timeout=5)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY AUTOINCREMENT, target INTEGER, expires REAL)")
        db.execute("CREATE TABLE IF NOT EXISTS stats(day TEXT, slot INTEGER, sends INTEGER DEFAULT 0, done INTEGER DEFAULT 0, PRIMARY KEY(day,slot))")
        db.execute("CREATE TABLE IF NOT EXISTS requests(key TEXT PRIMARY KEY, expires REAL)")
        db.execute("CREATE TABLE IF NOT EXISTS quota(slot INTEGER PRIMARY KEY,payload TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS monitor(id INTEGER PRIMARY KEY,minutes INTEGER,due REAL)")
        db.execute("DELETE FROM requests WHERE expires < ?",(time.time(),))
        db.execute("DELETE FROM jobs WHERE expires < ?",(time.time(),))
        db.execute("DELETE FROM stats WHERE day < date('now','-31 days')")
        yield db

def claim(request_id):
    if not request_id:
        return True
    token=hashlib.sha256(request_id.encode("utf8")).hexdigest()
    with database() as db:
        return db.execute("INSERT OR IGNORE INTO requests VALUES (?,?)",(token,time.time()+86400)).rowcount==1

def record(slot,done=False):
    with database() as db:
        db.execute("""INSERT INTO stats VALUES(?,?,?,?) ON CONFLICT(day,slot)
          DO UPDATE SET sends=sends+excluded.sends,done=done+excluded.done""",
          (date.today().isoformat(),slot,int(not done),int(done)))

def report():
    with database() as db:
        usage={str(i):{"sends":0,"completed":0} for i in accounts.slots()}
        for slot,n,m in db.execute("SELECT slot,sends,done FROM stats WHERE day=?",(date.today().isoformat(),)):
            if str(slot) in usage: usage[str(slot)]={"sends":n,"completed":m}
        return dict(waiting=db.execute("SELECT count(*) FROM jobs").fetchone()[0],today=usage)

@contextmanager
def acquire(slots,reserve,limit=90):
    # A job may take either free slot, respecting older tickets for that slot.
    start=time.monotonic()
    with database() as db:
        ticket=db.execute("INSERT INTO jobs(target,expires) VALUES (?,?)",
                          (slots[0] if len(slots)==1 else 0,time.time()+limit+5)).lastrowid
    try:
        with ExitStack() as locks:
            while True:
                with database() as db:
                    older={r[0] for r in db.execute("SELECT target FROM jobs WHERE id<?",(ticket,))}
                    selected=None
                    for slot in slots:
                        if 0 in older or slot in older:
                            continue
                        try:
                            locks.enter_context(reserve(slot))
                        except BlockingIOError:
                            continue
                        selected=slot
                        db.execute("DELETE FROM jobs WHERE id=?",(ticket,))
                        break
                if selected is not None:
                    yield selected
                    return
                if time.monotonic()-start>=limit:
                    raise TimeoutError("排队超时，未发送")
                time.sleep(.4)
    finally:
        with database() as db:
            db.execute("DELETE FROM jobs WHERE id=?",(ticket,))
