"""One isolated Windows UI Automation worker per Gemini request."""
import json, os, sys, time, uuid, msvcrt
from pathlib import Path
from contextlib import contextmanager
import uiautomation as ui
import psutil
from runtime import DATA, LOCAL
import accounts,quota,routing
import dispatch
import modes
import startup
from _ctypes import COMError
from quiet import background, interact, foreground, Unavailable

ROOT = DATA
APP = LOCAL / "Google/Gemini"


@contextmanager
def reserve(slot):
    folder = ROOT / ".locks"
    folder.mkdir(exist_ok=True,parents=True)
    with (folder / f"{slot}.lock").open("a+b") as f:
        f.seek(0)
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise BlockingIOError("该实例正在执行另一项任务")
        try:
            yield
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)

def processes(total=None):
    lookup={accounts.profile(i):i for i in range(2,(total or accounts.total())+1)}
    result = {}
    for p in psutil.process_iter(["name"]):
        if (p.info["name"] or "").casefold()!="gemini.exe":
            continue
        try:
            path=Path(p.exe())
            if path.parent.parent!=APP and path.parent!=APP:
                continue
            args=p.cmdline()[1:]
        except (psutil.Error,OSError):
            continue
        if any(a.startswith("--type=") for a in args):
            continue
        profiles=[a.partition("=")[2] for a in args if a.startswith("--user-data-dir")]
        if not profiles:
            result[p.pid]=1
        elif len(profiles)==1 and Path(profiles[0]) in lookup:
            result[p.pid]=lookup[Path(profiles[0])]
    return result

def windows(ids,slot):
    import win32gui as gui
    handles=[]
    def visit(h,_):
        if (gui.IsWindowVisible(h) and gui.GetClassName(h)=="Chrome_WidgetWin_1"
            and ids.get(startup.owner(h))==slot and gui.GetWindowText(h)=="Gemini"):
            handles.append(h)
    if slot in ids.values():
        gui.EnumWindows(visit,None)
    return [ui.ControlFromHandle(h) for h in handles]

def connect(slot):
    ws=windows(processes(),slot)
    if not ws:
        with startup.serial_launch(reserve):
            ids=processes()
            ws=windows(ids,slot)
            if not ws:
                existing=[pid for pid,s in ids.items() if s==slot]
                if any(foreground(pid) for pid in existing):
                    raise Unavailable("此账号正在前台使用")
                startup.launch(startup.executable(APP),accounts.profile(slot),existing)
                # Match the executable and the profile again, never rely on window order.
                ws=windows(processes(),slot)
                if not ws:
                    raise Unavailable("启动后未识别对应账号窗口")
    if len(ws)>1 or foreground(ws[0].ProcessId):
        raise Unavailable("窗口在前台或有多个窗口，暂不接管")
    return ws[0]

class Node:
    """Cache UIA properties in one cross-process call, retaining live action patterns."""
    def __init__(self, element):
        self.Element=element
        self.ClassName=element.CachedClassName or ""
        self.Name=element.CachedName or ""
        self.ControlTypeName=ui.ControlTypeNames.get(element.CachedControlType,"")
        self.IsEnabled=element.CachedIsEnabled
    def __getattr__(self,key):
        return getattr(ui.Control.CreateControlFromElement(self.Element),key)

def walk(control):
    from uiautomation.uiautomation import _AutomationClient
    client=_AutomationClient.instance().IUIAutomation
    cache=client.CreateCacheRequest()
    for prop in (30003,30005,30010,30012):
        cache.AddProperty(prop)
    cond=client.CreateTrueCondition()
    cache.TreeFilter=cond
    # Angular can detach controls mid-snapshot. Retry reads only, never UI actions.
    for attempt in range(3):
        try:
            array=control.Element.FindAllBuildCache(4,cond,cache)
            nodes=[Node(array.GetElement(i)) for i in range(array.Length)]
            break
        except COMError:
            if attempt==2: raise
            time.sleep(.16)
    yield from nodes

def kind(c):
    return c.ClassName.partition(" ")[0]

def visible_text(node):
    return "\n".join(c.Name for c in walk(node) if c.ControlTypeName=="TextControl" and c.Name).strip()

class View:
    def __init__(self,w):
        self.buttons = {}
        self.new = None
        self.queries = []
        self.responses = []
        self.edit = None
        self.chat = False
        self.attached = False
        self.login = False
        for c in walk(w):
            k = kind(c)
            if c.ControlTypeName=="DocumentControl" and ("Google 账号" in c.Name or "Google Accounts" in c.Name):
                self.login=True
            if k == "chat-history":
                self.chat=True
            elif k=="query-content":
                self.queries.append(visible_text(c))
            elif k=="response-container":
                self.responses.append(c)
            elif k=="ql-editor":
                self.edit=c
            elif k.startswith(("attachment-preview","file-preview","upload-chip")):
                self.attached=True
            elif c.ControlTypeName in ("ButtonControl","HyperlinkControl"):
                self.buttons[c.Name]=c
                if c.Name.strip().lower() in ("登录","重新登录","sign in","sign in again","log in"):
                    self.login=True
                if c.ControlTypeName=="HyperlinkControl" and c.Name in ("发起新对话","New chat") and self.new is None:
                    self.new=c
        self.send=self.button("发送","Send message","Send")
        if self.send and not self.send.IsEnabled:
            self.send=None
        self.busy=bool(self.button("停止回答","停止生成","停止回复","Stop response","Stop generating","Stop"))
        self.blank=bool(self.edit and "ql-blank" in self.edit.ClassName.split()
                        and not self.send and not self.attached)
    def button(self,*names):
        return next((self.buttons[n] for n in names if n in self.buttons),None)
    def answer(self):
        if not self.responses or self.busy:
            return None
        nodes=list(walk(self.responses[-1]))
        if not any(c.ControlTypeName=="ButtonControl" and c.Name in ("复制","Copy","Copy response") for c in nodes):
            return None
        return "\n".join(visible_text(c) for c in nodes if kind(c)=="markdown").strip() or None

def wait(w,check,seconds,err):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        try:
            v=View(w)
            value=check(v)
            if value:
                return value
        except COMError:
            pass
        time.sleep(.45)
    raise TimeoutError(err)

def chat_ready(v):
    if v.login:
        raise Unavailable("需要重新登录 Gemini，未发送任务")
    return v if v.edit and v.chat and v.new else None

def fresh(w):
    v=wait(w,chat_ready,45,"Gemini 未就绪，请检查登录和对话模式")
    if not v.blank or v.busy or (v.queries and not v.answer()):
        raise RuntimeError("窗口有草稿、附件或未完成的对话，已保留原状")
    new=v.new
    if not new:
        raise RuntimeError("没有找到新对话控件")
    interact(w,new.GetInvokePattern().Invoke)
    return wait(w,lambda x:x if x.chat and x.blank and not x.queries and not x.responses else None,
                12,"新对话未就绪")

def await_answer(w,previous,timeout,timing):
    """Timeout measures missing progress, never total duration of a live generation."""
    started=time.monotonic()
    last_active=started
    heartbeat=started-10
    rendering=False
    saw_busy=False
    last_size=0
    while True:
        now=time.monotonic()
        try:
            v=View(w)
            if v.login:
                raise RuntimeError("登录已失效，请检查原会话，勿自动重发")
            matched=(len(v.queries)==len(previous) and
                     all(tag in query for tag,query in zip(previous,v.queries)))
            if matched:
                if v.busy:
                    saw_busy=True
                    rendering=False
                    last_active=time.monotonic()
                    timing["generating_seconds"]=round(last_active-started,2)
                elif len(v.responses)==len(previous):
                    answer=v.answer()
                    if answer: return answer
                    # Stop disappears before rich text and the final toolbar are available.
                    # Measure the grace period from the first actual rendering snapshot.
                    size=len(visible_text(v.responses[-1]))
                    if not rendering or size>last_size:
                        rendering=True
                        last_size=size
                        last_active=time.monotonic()
                if last_active-heartbeat>=5:
                    print("GB:generating",flush=True)
                    heartbeat=last_active
        except COMError:
            pass
        # Never let a short caller timeout cut off the final UI transition.
        idle_limit=max(60,timeout) if rendering or saw_busy else timeout
        if time.monotonic()-last_active>=idle_limit:
            raise TimeoutError("持续未检测到匹配的生成状态或完整回答，请检查原窗口，勿自动重发")
        time.sleep(.55 if now-started<30 else 1.5)

def turn(w,prompt,previous,timeout,slot,timing):
    tag="GB"+uuid.uuid4().hex[:12]
    payload=tag+"\n"+prompt.strip().replace("\r\n","\n")
    if len(payload)>24000:
        raise ValueError("单轮文本超过 24000 字符")
    def verify(v):
        if len(v.queries)!=len(previous) or any(t not in q for t,q in zip(previous,v.queries)):
            raise RuntimeError("当前对话发生变化，已中止")
    def ready(v):
        verify(v)
        return v if v.chat and v.blank and not v.busy else None
    v=wait(w,ready,4,"输入框有草稿或仍在忙")
    interact(w,v.edit.GetValuePattern().SetValue,payload)
    def filled(v):
        verify(v)
        if v.chat and not v.attached and v.send and v.edit and v.edit.GetValuePattern().Value.replace("\r\n","\n").strip()==payload:
            return v.send
    send=wait(w,filled,8,"输入内容不匹配，未点击发送")
    if slot not in accounts.slots(): raise RuntimeError("实例已被停用，未点击发送")
    interact(w,send.GetInvokePattern().Invoke)
    timing.setdefault("sent_at",time.time())
    dispatch.record(slot)
    previous.append(tag)
    print("GB:sent",flush=True)
    try:
        answer=await_answer(w,previous,timeout,timing)
    except Exception:
        quota.after_send(slot,uncertain=True)
        raise
    quota.after_send(slot)
    return answer

def quota_gate(slot,w):
    # Never take a second lock or submit a prompt while checking the settings page.
    reading=quota.routing_state(slot)
    if reading["refresh"]:
        try:
            quota.capture_locked(slot,w)
        except (RuntimeError,TimeoutError,COMError) as exc:
            raise Unavailable(f"无法确认剩余额度，未发送：{exc}") from exc
        reading=quota.routing_state(slot)
    if reading["blocked"]:
        raise Unavailable("额度已耗尽："+",".join(reading["blocked"]))
    if not reading["remaining"]:
        raise Unavailable("没有可用的额度读数")
    return reading

def run(job):
    from local_tools import LocalTools
    local=LocalTools(job.get("files",[]),job.get("save",False))
    usage=dispatch.report()["today"]
    available=set(processes().values())
    allowed=accounts.enabled()
    period=quota.schedule()
    readings={i:quota.routing_state(i,period) for i in allowed}
    slots=[job["slot"]] if job["slot"] else sorted(allowed,key=lambda i:routing.rank(
        readings[i],i in available,usage.get(str(i),{}).get("sends",0),i))
    errors=[]
    if job["slot"] and job["slot"] not in allowed:
        raise Unavailable("账号未配置、未启用或尚未初始化，未发送")
    if not job.get("inspect"):
        for i in slots.copy():
            if readings[i]["blocked"] and not readings[i]["refresh"]:
                slots.remove(i)
                errors.append(f"{i}号额度已耗尽，等待复查")
    while slots:
        with dispatch.acquire(slots,reserve) as slot:
            slots.remove(slot)
            if slot not in accounts.slots():
                errors.append(f"{slot}号已停用")
                continue
            try:
                w=connect(slot)
                if View(w).login: raise Unavailable("需要本人完成登录")
                with background(w):
                    try:
                        if job.get("inspect"):
                            v=wait(w,chat_ready,35,"未就绪")
                            if not v.blank or v.busy or (v.queries and not v.answer()):
                                raise Unavailable("窗口有草稿或尚未完成")
                            return dict(slot=slot,**modes.configure(w,inspect=True))
                        wait(w,chat_ready,35,"未就绪")
                        quota_gate(slot,w)
                        fresh(w)
                    except (RuntimeError,TimeoutError,COMError) as exc:
                        raise Unavailable(str(exc)) from exc
                    settings={}
                    if job.get("model") or job.get("thinking"):
                        settings=modes.configure(w,job.get("model"),job.get("thinking"))
                    previous=[]
                    timing={}
                    prompt=job["prompt"]+local.instructions()
                    for _ in range(6):
                        answer=turn(w,prompt,previous,job["timeout"],slot,timing)
                        prompt=local.handle(answer)
                        if prompt is None:
                            dispatch.record(slot,done=True)
                            return dict(slot=slot,answer=answer,actions=local.actions,finished_at=time.time(),**timing,**settings)
                    raise RuntimeError("工具轮数已达上限")
            except Unavailable as e:
                errors.append(f"{slot}号 {e}")
    raise RuntimeError(" / ".join(errors))

def status():
    ids=processes()
    data={"version":"3.2.0","saving_mode":True,"total":accounts.total(),"monitor_minutes":quota.schedule()}
    if not accounts.CONFIG.exists(): data["setup_question"]=accounts.QUESTION
    try:
        startup.executable(APP)
    except Unavailable as e:
        data["installation"]=str(e)
    for slot in accounts.slots():
        if not accounts.ready(slot):
            data[str(slot)]="尚未初始化"
            continue
        try:
            with reserve(slot):
                ws=windows(ids,slot)
                state="未打开（派单时自动启动）" if not ws else "多个窗口"
                if len(ws)==1 and foreground(ws[0].ProcessId):
                    state="需要登录" if View(ws[0]).login else "前台使用中"
                elif len(ws)==1:
                    v=wait(ws[0],chat_ready,3,"尚未就绪")
                    state="空闲" if v.blank and not v.busy and (not v.queries or v.answer()) else "有草稿或正在生成"
        except BlockingIOError:
            state="桥接使用中"
        except Exception as e:
            state=str(e)
        data[str(slot)]=state
    data["routing"]={str(i):quota.routing_state(i,data["monitor_minutes"]) for i in accounts.slots()}
    data.update(dispatch.report())
    return data

def main():
    try:
        job=json.load(sys.stdin)
        if "setup" in job: output=accounts.setup(job["setup"])
        elif "quota" in job: output=quota.read_slot(job["quota"])
        else: output=status() if job.get("status") else run(job)
    except Exception as exc:
        output={"error":f"{type(exc).__name__}: {exc}"}
    print(json.dumps(output))

if __name__=="__main__": main()
