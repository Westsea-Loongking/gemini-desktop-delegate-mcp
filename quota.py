"""Read only the Usage limits page. No cookies, API calls, or inferred prompt counts."""
import re,time,json,datetime
import accounts,dispatch,routing

def parse(rows):
    periods={}
    for fields in rows:
        text=" ".join(fields)
        if re.search(r"周限额|每周|weekly|week limit",text,re.I): key="weekly"
        elif re.search(r"当前用量|当前周期|当前会话|current usage|current session|5.hour|5 小时",text,re.I): key="current"
        else: continue
        unit=r"(\d{1,3}(?:[.,]\d+)?)\s*[%％]"
        used=re.search(r"(?:已使用|已用|used)\s*"+unit,text,re.I) or re.search(unit+r"\s*(?:used|已使用)",text,re.I)
        remaining=re.search(r"(?:剩余|remaining)\s*"+unit,text,re.I) or re.search(unit+r"\s*(?:left|remaining)",text,re.I)
        m=used or remaining
        if not m or re.search(r"[<>＜＞]\s*\d",text): continue
        value=float(m[1].replace(",","."))
        if value>100: continue
        reset=next((field for field in fields if re.match("重置|于.*重置|reset",field,re.I)),None)
        periods[key]=dict(used_pct=value if used else round(100-value,3),
            remaining_pct=round(100-value,3) if used else value,reset_display=reset)
    return periods

def cached(slot):
    with dispatch.database() as db:
        row=db.execute("SELECT payload FROM quota WHERE slot=?",(slot,)).fetchone()
    if not row: return None
    try:
        value=json.loads(row[0])
        if isinstance(value,dict) and all(isinstance(value.get(k,{}),dict) for k in routing.PERIODS):
            return value
    except (TypeError,ValueError):
        pass
    return None

def store_reading(slot,data):
    # A partially loaded settings page must never clear an exhausted period.
    old=cached(slot) or {}
    for key in routing.PERIODS:
        if key not in data and old.get(key,{}).get("remaining_pct")==0:
            raise RuntimeError("页面未确认已耗尽的周期是否恢复")
    with dispatch.database() as db:
        db.execute("INSERT OR REPLACE INTO quota VALUES (?,?)",(slot,json.dumps(data)))

def routing_state(slot,minutes=None):
    data=cached(slot)
    result=routing.state(data,minutes=schedule() if minutes is None else minutes)
    if data and data.get("recheck"):
        result.update(refresh=True,status="refresh" if not result["blocked"] else "exhausted")
    return result

def after_send(slot,uncertain=False):
    # Recheck near the limit or after an interrupted response. Counts do not estimate quota.
    data=cached(slot)
    if not data: return
    data["since_check"]=data.get("since_check",0)+1
    remaining=routing.state(data)["remaining"]
    if uncertain or data["since_check"]>=4 or min(remaining.values(),default=0)<=5:
        data["recheck"]=True
    store_reading(slot,data)


def capture(slot):
    from desktop import reserve,windows,processes,foreground,background,walk,View,interact,chat_ready,wait
    with reserve(slot):
        ws=windows(processes(),slot)
        if len(ws)!=1 or foreground(ws[0].ProcessId):
            raise RuntimeError("未运行、在前台或有多个窗口")
        w=ws[0]
        if View(w).login: raise RuntimeError("等待本人登录")
        with background(w):
            return capture_locked(slot,w)

def capture_locked(slot,w):
    """Already holds the per-instance lock and background guard."""
    from desktop import walk,View,interact,chat_ready,wait
    v=View(w)
    if not chat_ready(v) or not v.blank or v.busy or (v.queries and not v.answer()):
        raise RuntimeError("窗口未就绪、有草稿或生成中")
    def menu():
        return next((c for c in walk(w) if c.ControlTypeName=="MenuItemControl"
                and c.Name.strip().casefold() in ("用量限额","使用限额","usage limits","usage")),None)
    button=v.button("设置","Settings","Settings & help","设置和帮助")
    if not button: raise RuntimeError("没有找到设置")
    if not menu():
        p=button.GetInvokePattern()
        interact(w,p.Invoke if p else button.GetExpandCollapsePattern().Expand)
    link=wait(w,lambda _:menu(),5,"没有找到用量限额入口")
    interact(w,link.GetInvokePattern().Invoke)
    try:
        def read(_):
            nodes=list(walk(w))
            if not any(c.ControlTypeName=="TextControl" and c.Name.strip().casefold() in
                       ("用量限额","使用限额","usage limits","usage") for c in nodes): return
            rows=[]
            for c in nodes:
                if c.ControlTypeName=="ListItemControl" and ("%" in c.Name or "％" in c.Name):
                    rows.append([x.Name.strip() for x in walk(c) if x.ControlTypeName=="TextControl" and x.Name])
            return parse(rows)
        data=wait(w,read,24,"页面未提供可核实的用量百分比")
        data.update(checked_at=datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                    source="Gemini / Usage limits")
        store_reading(slot,data)
        return data
    finally:
        v=View(w)
        if v.new and not v.chat and not v.edit:
            interact(w,v.new.GetInvokePattern().Invoke)
            wait(w,chat_ready,15,"读数后未能返回对话页")

def read_slot(slot):
    try: return {"live":True,"data":capture(slot)}
    except Exception as e:
        return {"live":False,"reason":"使用中" if isinstance(e,BlockingIOError) else str(e),"last_known":cached(slot)}

def schedule(minutes=None,claim=False):
    with dispatch.database() as db:
        db.execute("INSERT OR IGNORE INTO monitor VALUES(1,?,0)",(routing.DEFAULT_MINUTES,))
        if minutes is not None:
            db.execute("UPDATE monitor SET minutes=?,due=? WHERE id=1",(minutes,time.time()+minutes*60))
        value,due=db.execute("SELECT minutes,due FROM monitor WHERE id=1").fetchone()
        if claim:
            now=time.time()
            if not value: return False
            if due>now:
                # Between regular polls only claim a newly crossed reset boundary.
                last=due-value*60
                found=False
                for slot,raw in db.execute("SELECT slot,payload FROM quota"):
                    try:
                        stamps=routing.state(json.loads(raw),now,value)["reset_at"].values()
                        if slot in accounts.slots() and any(last<t<=now for t in stamps):
                            found=True
                            break
                    except (ValueError,AttributeError,TypeError):
                        continue
                if not found: return False
            db.execute("UPDATE monitor SET due=? WHERE id=1",(now+value*60,))
            return True
        return value
