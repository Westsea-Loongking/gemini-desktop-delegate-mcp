"""Keep UI Automation off the foreground. A helper owns restoration on pipe EOF."""
import os, subprocess, sys, time, ctypes
from contextlib import contextmanager
import win32con as k
import win32gui as gui
import win32process
from runtime import command

NOACTIVATE=0x08000000
POS_FLAGS=k.SWP_NOMOVE|k.SWP_NOSIZE|k.SWP_NOACTIVATE

def same_window(h,pid):
    return gui.IsWindow(h) and win32process.GetWindowThreadProcessId(h)[1]==pid

def foreground(pid):
    h=gui.GetForegroundWindow()
    return bool(h and win32process.GetWindowThreadProcessId(h)[1]==pid
                and gui.IsWindowVisible(gui.GetAncestor(h,2)) and not gui.IsIconic(gui.GetAncestor(h,2)))

class Unavailable(RuntimeError):
    pass

def protect(h,pid):
    prior=gui.GetForegroundWindow()
    if not same_window(h,pid) or foreground(pid) or not gui.IsWindowEnabled(h):
        raise Unavailable("正在前台使用或窗口不可用")
    original=gui.GetWindowLong(h,k.GWL_EXSTYLE)
    mini=bool(gui.IsIconic(h))
    if original & k.WS_EX_TOPMOST or (mini and original & k.WS_EX_LAYERED):
        raise Unavailable("窗口置顶或使用特殊显示模式")
    mask=NOACTIVATE | (k.WS_EX_LAYERED if mini else 0)
    try:
        gui.SetWindowLong(h,k.GWL_EXSTYLE,original|mask)
        if mini:
            gui.EnableWindow(h,False)
            gui.SetLayeredWindowAttributes(h,0,0,k.LWA_ALPHA)
            gui.ShowWindow(h,k.SW_SHOWNOACTIVATE)
        gui.SetWindowPos(h,k.HWND_BOTTOM,0,0,0,0,POS_FLAGS)
        time.sleep(.4)
        if gui.IsIconic(h) or (foreground(pid) and not (mini and gui.GetForegroundWindow()==prior)):
            raise Unavailable("无法在后台准备窗口")
        print("ready",flush=True)
        # If the worker is cancelled, Windows closes its end of the pipe.
        sys.stdin.buffer.read(1)
    finally:
        if same_window(h,pid):
            try:
                if mini:
                    gui.ShowWindow(h,k.SW_SHOWMINNOACTIVE)
                    # Some loading and login screens activate late. Only release
                    # focus if it is still on our now-minimised main window.
                    if (gui.GetForegroundWindow()==h and prior and prior!=h
                            and gui.IsWindow(prior) and gui.IsWindowVisible(prior)
                            and not gui.IsIconic(prior) and gui.IsIconic(h)):
                        ctypes.windll.user32.SetForegroundWindow(prior)
            finally:
                try:
                    current=gui.GetWindowLong(h,k.GWL_EXSTYLE)
                    gui.SetWindowLong(h,k.GWL_EXSTYLE,(current & ~mask)|(original & mask))
                finally:
                    if not gui.IsWindowEnabled(h):
                        gui.EnableWindow(h,True)

@contextmanager
def background(w):
    h,pid=w.NativeWindowHandle,w.ProcessId
    with subprocess.Popen(command("quiet",str(h),str(pid)),
            creationflags=subprocess.CREATE_NO_WINDOW,stdin=subprocess.PIPE,stdout=subprocess.PIPE) as guard:
        try:
            msg=guard.stdout.readline().decode("utf8").strip()
            if msg!="ready":
                raise Unavailable(msg or "后台保护未能启动")
            yield
        finally:
            guard.stdin.close()
            guard.wait()

def interact(w,fn,*args):
    h,pid=w.NativeWindowHandle,w.ProcessId
    if not same_window(h,pid) or (foreground(pid) and gui.IsWindowEnabled(h)) or gui.IsIconic(h):
        raise RuntimeError("用户正在操作窗口或窗口状态已改变，停止发送")
    enabled=gui.IsWindowEnabled(h)
    try:
        if enabled:
            gui.EnableWindow(h,False)
        result=fn(*args)
        time.sleep(.22)
        return result
    finally:
        if enabled and same_window(h,pid):
            gui.EnableWindow(h,True)

def main():
    try:
        protect(int(sys.argv[1]),int(sys.argv[2]))
    except Unavailable as e:
        print(str(e),flush=True)





if __name__=="__main__": main()
