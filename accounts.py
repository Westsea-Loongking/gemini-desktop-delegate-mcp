"""Per-user enabled profiles. Never copy authentication material."""
from pathlib import Path
import json,os,subprocess,time,uuid
from runtime import DATA,profile2

CONFIG=DATA/"accounts.json"
QUESTION="要使用多个已登录的 Gemini 桌面账号提供额度吗？请输入账号总数，1 表示只用主账号，2 或以上会为额外账号打开独立登录窗口。"

def total():
    if not CONFIG.exists(): return 1
    count=json.loads(CONFIG.read_text("utf8"))["total"]
    if type(count)!=int or count<1: raise ValueError("账号配置无效，请重新配置")
    return count

def slots():
    return range(1,total()+1)

def profile(slot):
    if slot==1: return None
    if slot<1: raise ValueError("账号编号须大于零")
    return profile2() if slot==2 else DATA/f"Profile{slot}"

def ready(slot):
    return slot==1 or (profile(slot)/"Local State").is_file()

def enabled():
    return [i for i in slots() if ready(i)]

def save(count):
    if type(count)!=int or count<1: raise ValueError("账号总数必须为正整数")
    CONFIG.parent.mkdir(exist_ok=True,parents=True)
    tmp=CONFIG.with_suffix("."+uuid.uuid4().hex+".tmp")
    tmp.write_text(json.dumps({"total":count}),"utf8")
    tmp.replace(CONFIG)

def setup(count):
    from desktop import reserve,processes,APP,windows,View
    from startup import executable
    import psutil,win32gui,win32con
    if type(count)!=int or count<1: raise ValueError("请输入正整数")
    with reserve("configure"),reserve("startup"):
        exe=executable(APP)
        # Preflight before creating windows. Reuse open profiles on subsequent calls.
        old=total()
        ids=processes(old)
        needed=max(0,count-len(set(i for i in ids.values() if i<=count)))
        if count>1 and needed*160*1024**2 > psutil.virtual_memory().available:
            raise ValueError("当前可用内存不足以安全启动这些窗口，请减少数量或释放内存")
        paths={(Path(os.environ.get("APPDATA",Path.home()/"AppData/Roaming"))/"gemini").resolve()}
        for slot in range(2,count+1):
            p=profile(slot)
            if not p.is_absolute() or p.is_symlink() or p.is_junction() or p.resolve() in paths:
                raise ValueError("实例数据目录冲突或不是独立目录")
            paths.add(p.resolve())
        save(count)
        ids=processes()
        result={}
        for slot in slots():
            try:
                with reserve(slot):
                    ws=windows(ids,slot)
                    if ws:
                        login=View(ws[0]).login
                        if login and win32gui.IsIconic(ws[0].NativeWindowHandle):
                            win32gui.ShowWindow(ws[0].NativeWindowHandle,win32con.SW_SHOWNOACTIVATE)
                        result[slot]="等待手动登录" if login else "已有窗口"
                        continue
                    args=[str(exe)]
                    if slot>1:
                        folder=profile(slot)
                        folder.mkdir(parents=True,exist_ok=True)
                        args.append("--user-data-dir="+str(folder))
                    subprocess.Popen(args,cwd=exe.parent,stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
                    result[slot]="已请求打开，请本人登录后最小化"
                    time.sleep(.45)
            except BlockingIOError:
                result[slot]="使用中"
            except Exception as e:
                result[slot]=str(e)
        return {"total":count,"instances":result,"note":"减少数量会停用多余编号，保留其窗口、登录和文件。登录后可调用 gemini_status 核验。"}
