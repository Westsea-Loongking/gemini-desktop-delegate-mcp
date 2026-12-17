import json,sys
from pathlib import Path
from runtime import command,DATA

def generate():
    cmd=command("bridge")
    if getattr(sys,"frozen",False): cmd=[sys.executable]
    folder=Path(cmd[0] if getattr(sys,"frozen",False) else __file__).resolve().parent
    for name in ("inbox","outbox"): (DATA/name).mkdir(exist_ok=True,parents=True)
    cfg=dict(command=cmd[0],args=cmd[1:]+["serve"])
    files={"mcp.json":{"mcpServers":{"gemini_bridge":cfg}},
           "vscode.json":{"servers":{"gemini_bridge":{"type":"stdio",**cfg}}}}
    for name,body in files.items():
        (folder/name).write_text(json.dumps(body,ensure_ascii=False,indent=2),encoding="utf8")
    (folder/"codex.toml").write_text("[mcp_servers.gemini_bridge]\n"+"\n".join(k+" = "+json.dumps(v,ensure_ascii=False) for k,v in cfg.items())+"\nstartup_timeout_sec = 45\ntool_timeout_sec = 86400\n",encoding="utf8")
    print("配置已生成，按说明合并到工作台。文件目录",DATA)
