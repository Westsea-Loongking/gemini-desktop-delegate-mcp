"""Quota decisions are derived from UI observations, never from guessed token costs."""
import re
import time
from datetime import datetime,timedelta

PERIODS=("current","weekly")
DEFAULT_MINUTES=15

def reset_epoch(label,observed,period):
    """Interpret a display time relative to the observation, not the latest poll."""
    if not label: return None
    local=datetime.fromtimestamp(observed)
    s=label.lower().replace("：",":").replace("\u202f"," ")
    relative=re.search(r"(\d+)\s*(?:小时|hours?|hrs?|h)\s*(?:(\d+)\s*(?:分钟|minutes?|mins?|m))?",s)
    if relative:
        return observed+int(relative[1])*3600+int(relative[2] or 0)*60
    if re.search(r"\d+\s*(?:分钟|minutes?|mins?)",s):
        return observed+60*int(re.search(r"(\d+)\s*(?:分钟|minutes?|mins?)",s)[1])
    clock=re.search(r"(?<!\d)(\d{1,2}):(\d{2})\s*(am|pm)?",s)
    if not clock: return None
    hour,minute=int(clock[1]),int(clock[2])
    if clock[3] or "上午" in s or "下午" in s:
        hour=hour%12+(12 if clock[3]=="pm" or "下午" in s else 0)
    date=re.search(r"(\d{1,2})月\s*(\d{1,2})日",s)
    english=re.search(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+(\d{1,2})\b",s)
    try:
        target=local.replace(hour=hour,minute=minute,second=0,microsecond=0)
        if date or english:
            month=int(date[1]) if date else "jan feb mar apr may jun jul aug sep oct nov dec".split().index(english[1])+1
            day=int((date or english)[2])
            year=local.year+int(local.month==12 and month==1)
            target=target.replace(year=year,month=month,day=day)
        elif "明天" in s or "tomorrow" in s:
            target+=timedelta(days=1)
        elif period=="weekly":
            return None
        elif target<local-timedelta(minutes=1):
            target+=timedelta(days=1)
        return target.timestamp()
    except ValueError:
        return None

def state(data,now=None,minutes=DEFAULT_MINUTES):
    now=time.time() if now is None else now
    data=data or {}
    try:
        observed=datetime.fromisoformat(data["checked_at"]).timestamp()
    except (ValueError,KeyError,TypeError):
        observed=0
    blocked=[]
    reset={}
    remaining={}
    for key in PERIODS:
        item=data.get(key) or {}
        pct=item.get("remaining_pct")
        if isinstance(pct,(float,int)) and 0<=pct<=100:
            remaining[key]=pct
            if pct==0: blocked.append(key)
            stamp=reset_epoch(item.get("reset_display"),observed,key) if observed else None
            if stamp: reset[key]=stamp
    # A zero never expires merely because the clock crossed a reset time.
    due=any(observed<stamp<=now for stamp in reset.values())
    age=now-observed
    stale=not observed or age<0 or age>=((minutes or DEFAULT_MINUTES)*60)
    if remaining and 0<min(remaining.values())<=5 and age>=60: stale=True
    refresh=stale or due or not remaining
    if blocked:
        status="exhausted"
    elif not remaining:
        status="unknown"
    elif refresh:
        status="refresh"
    else:
        status="ready"
    score=0
    if remaining and not blocked:
        # Each period is a bottleneck. Favor usable headroom and imminent refills.
        for key,weight,horizon in (("current",.65,5*3600),("weekly",.35,7*86400)):
            value=remaining.get(key,min(remaining.values()))
            urgency=max(0,min(1,1-(reset[key]-now)/horizon)) if key in reset else 0
            score+=weight*value*(1+.25*urgency)
        score=min(score,1.5*min(remaining.values()))
    return dict(status=status,blocked=blocked,refresh=refresh,reset_at=reset,
                remaining=remaining,score=round(score,4))

def rank(reading,running,sends,slot):
    # Unknown profiles get a chance after verified profiles. Cold starts are allowed.
    return (bool(reading["blocked"]),not reading["remaining"],-reading["score"],
            not running,sends,slot)
