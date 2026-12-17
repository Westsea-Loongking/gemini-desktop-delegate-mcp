"""Discover options only within Gemini's mode popover. Never approximate a choice."""
import re,time
from quiet import interact
from _ctypes import COMError

def normalize(value):
    return " ".join(value.casefold().strip().split())

def option(label,level):
    label=re.sub(r"^(?:已选中|selected)[,，:\s]*","",label.strip(),flags=re.I)
    text=normalize(label)
    words=text.split()
    if not words:
        return ""
    if level:
        return {"低":"low","中":"medium","高":"high","适中":"medium","最低":"minimal","最高":"max"}.get(words[0],words[0])
    if words[0] in ("自动","auto","automatic"):
        return "auto"
    match=re.search(r"(?:^|\s)(?:gemini\s+)?\d+(?:\.\d+)?\s+([a-z][a-z0-9 -]*)$",text)
    return match[1] if match else text

def choose(items,want):
    key=normalize(want)
    matches=[x for x in items if key in (x["id"],normalize(x["label"]))]
    if len(matches)!=1 or not matches[0]["ui_enabled"]:
        raise ValueError(f"未找到唯一可用的 {want}，可选项 {[x['id'] for x in items]}，未发送")
    return matches[0]

def until(fn,message):
    deadline=time.monotonic()+8
    while time.monotonic()<deadline:
        try:
            result=fn()
            if result: return result
        except COMError:
            pass
        time.sleep(.22)
    raise RuntimeError(message+"，未发送")

def reject_upgrade(w):
    from desktop import View
    v=View(w)
    if v.button("升级","Upgrade","Upgrade now") and not v.edit:
        later=v.button("以后再说","Maybe later","Not now")
        if later:
            interact(w,later.GetInvokePattern().Invoke)
        raise ValueError("此选项要求升级，未更改订阅，未发送")

def configure(w,model="",thinking="",inspect=False):
    from desktop import walk
    def selector():
        return next((c for c in walk(w) if c.ControlTypeName=="ButtonControl" and
                     "input-area-switch" in c.ClassName.split()),None)
    def expand(c):
        pattern=c.GetExpandCollapsePattern()
        if not pattern: raise RuntimeError("模式菜单无法展开")
        if pattern.ExpandCollapseState==0:
            interact(w,pattern.Expand)
    def close():
        c=selector()
        if c and c.GetExpandCollapsePattern().ExpandCollapseState==1:
            interact(w,c.GetExpandCollapsePattern().Collapse)
            until(lambda: (s:=selector()) and s.GetExpandCollapsePattern().ExpandCollapseState==0,"模式菜单无法关闭")
    def read():
        models,levels=[],[]
        submenu=None
        pane=False
        for c in walk(w):
            if "cdk-overlay-pane" in c.ClassName.split(): pane=True
            if "input-buttons-wrapper" in c.ClassName: break
            if not pane: continue
            if c.ControlTypeName=="MenuItemControl" and re.search("思考等级|思考强度|thinking level|thinking effort",c.Name,re.I):
                submenu=c
            elif c.ControlTypeName=="RadioButtonControl":
                label=re.sub(r"^(已选中|selected)[,，:\s]*","",c.Name.strip(),flags=re.I)
                target=levels if submenu else models
                target.append(dict(id=option(label,submenu is not None),label=label,ui_enabled=bool(c.IsEnabled),
                                   selected="selected" in c.ClassName.split() or bool(c.GetSelectionItemPattern().IsSelected),node=c))
        return models,levels,submenu
    def open_menu(level):
        def ready():
            result=selector()
            if not result: reject_upgrade(w)
            return result
        expand(until(ready,"未找到模式选择器"))
        models,levels,sub=until(populated, "未识别模型选项")
        if level and sub and not levels:
            expand(sub)
            models,levels,sub=until(lambda: populated(True),"未识别思考等级")
        return models,levels
    def populated(level=False):
        result=read()
        if result[int(level)]: return result
    def select(level,want):
        rows=open_menu(level)[int(level)]
        row=choose(rows,want)
        if not row["selected"]:
            interact(w,row["node"].GetSelectionItemPattern().Select)
            time.sleep(.65)
            if not selector(): reject_upgrade(w)
            close()
            rows=open_menu(level)[int(level)]
            if not choose(rows,want)["selected"]:
                raise RuntimeError("选择未生效，未发送")
    try:
        if model: select(False,model)
        if thinking: select(True,thinking)
        models,levels=open_menu(bool(inspect or thinking))
        result={}
        for name,items,wanted in (("model",models,model),("thinking",levels,thinking)):
            if wanted and not choose(items,wanted)["selected"]:
                raise RuntimeError("最终模式校验失败，未发送")
            result[name]=next((i["id"] for i in items if i["selected"]),None)
            if inspect:
                result[name+"_options"]=[{k:v for k,v in i.items() if k!="node"} for i in items]
        return result
    finally:
        close()
