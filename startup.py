"""On-demand Gemini launch. Only handle the requested profile's first main window."""
import ctypes as ct
import re
import subprocess
import time
from contextlib import contextmanager, ExitStack
import win32con as k
import win32event
import win32gui as gui
import win32process
from quiet import Unavailable

def executable(app):
    versions=[]
    for path in app.glob("app-*/Gemini.exe"):
        match=re.fullmatch(r"app-(\d+(?:\.\d+)+)",path.parent.name)
        if match and path.is_file() and not path.parent.is_junction() and not path.is_symlink():
            versions.append((tuple(map(int,match[1].split("."))),path))
    if not versions:
        raise Unavailable("找不到 Gemini 安装文件")
    return max(versions)[1]

@contextmanager
def serial_launch(reserve):
    # Only serialise the brief launch phase, not chat generation.
    with ExitStack() as stack:
        deadline=time.monotonic()+110
        while True:
            try:
                stack.enter_context(reserve("startup"))
                break
            except BlockingIOError:
                if time.monotonic()>deadline:
                    raise Unavailable("另一实例启动等待超时")
                time.sleep(.15)
        yield

def owner(h):
    if h and gui.IsWindow(h):
        try:
            return win32process.GetWindowThreadProcessId(h)[1]
        except gui.error:
            pass
    return None

def main_handle(pids):
    matches=[]
    def visit(h,_):
        if (owner(h) in pids and gui.GetClassName(h)=="Chrome_WidgetWin_1"
                and gui.GetWindowText(h)=="Gemini" and gui.IsWindowVisible(h)):
            matches.append(h)
    gui.EnumWindows(visit,None)
    return matches[0] if len(matches)==1 else None

def launch(exe,profile,existing):
    if profile is not None and not (profile/"Local State").is_file():
        raise Unavailable("实例配置目录缺失，已停止启动")
    args=[str(exe)]
    if profile is not None:
        args.append("--user-data-dir="+str(profile))
    args.append("--start-minimized")
    si=subprocess.STARTUPINFO()
    si.dwFlags=subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow=k.SW_SHOWMINNOACTIVE
    api=ct.windll.user32
    api.SetWinEventHook.restype=ct.c_void_p
    prior=gui.GetForegroundWindow()
    targets=set(existing)
    handled=set()
    callback=ct.WINFUNCTYPE(None,ct.c_void_p,ct.c_ulong,ct.c_void_p,ct.c_long,ct.c_long,ct.c_ulong,ct.c_ulong)
    @callback
    def activation(hook,event,h,obj,child,thread,ms):
        nonlocal prior
        if not h or not gui.IsWindow(h):
            return
        if owner(h) not in targets:
            prior=h
            return
        if h in handled or gui.GetClassName(h)!="Chrome_WidgetWin_1":
            return
        handled.add(h)
        # Electron can explicitly request focus despite SW_SHOWMINNOACTIVE.
        # Leave a newer user selection alone. No synthetic keys or global locks.
        if (gui.GetForegroundWindow()==h and prior and gui.IsWindow(prior)
                and gui.IsWindowVisible(prior) and not gui.IsIconic(prior)
                and owner(prior) not in targets):
            api.SetForegroundWindow(prior)
        api.ShowWindowAsync(h,k.SW_SHOWMINNOACTIVE)
    hook=api.SetWinEventHook(3,3,None,activation,0,0,0)
    if not hook:
        raise Unavailable("无法监听窗口焦点，已取消启动")
    try:
        try:
            proc=subprocess.Popen(args,cwd=exe.parent,startupinfo=si,
                creationflags=subprocess.CREATE_NO_WINDOW,stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        except OSError as exc:
            raise Unavailable(f"Gemini 启动失败：{exc}") from exc
        targets.add(proc.pid)
        deadline=time.monotonic()+100
        first=None
        while time.monotonic()<deadline:
            win32event.MsgWaitForMultipleObjects((),False,70,win32event.QS_ALLINPUT)
            gui.PumpWaitingMessages()
            h=main_handle(targets)
            if h:
                if first is None:
                    first=time.monotonic()
                    if not gui.IsIconic(h) and h not in handled:
                        activation(None,3,h,0,0,0,0)
                if time.monotonic()-first>.65 and gui.IsIconic(h):
                    return
            if not existing and proc.poll() is not None:
                raise Unavailable("Gemini 进程启动后退出，请检查更新或登录状态")
        raise Unavailable("Gemini 启动超时，未发送任务")
    finally:
        api.UnhookWinEvent(ct.c_void_p(hook))
