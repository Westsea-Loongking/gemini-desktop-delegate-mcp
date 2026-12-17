# Gemini Delegate MCP 3.2 · Windows x64 便携版

面向 Windows 交互式桌面的本地 stdio MCP 服务，解决Gemini AI套餐中反重力之外的Gemini桌面端额度难以利用的难题，将其废物利用，并入你使用的任何Harness。使用已登录的 Gemini 桌面客户端，把独立文本任务分配到多个可用窗口，支持模型选择、异步批量、额度监控和按账号排队。项目独立开发，与 Google 无隶属关系。请遵守账号政策与服务限制。

[下载 Windows x64 便携版](https://github.com/Westsea-Loongking/gemini-desktop-delegate-mcp/releases/latest) · [GPL-3.0-only](LICENSE)

## 从源码运行

在 Windows x64 上使用 Python 3.14。克隆仓库后从项目根目录运行下面的 PowerShell 命令。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -X utf8 -m unittest test_bridge
.\.venv\Scripts\python.exe -X utf8 bridge.py install
```

按安装提示选择账号数量，安装脚本会生成适用于本机路径的配置。源码版须保留虚拟环境和源码目录。接入工作台时使用生成的配置文件。个人的配置、账号数据或本地消息请勿提交到仓库。

## Windows 便携版首次接入

1. 将 ZIP 完整解压到固定的可写目录，保留 _internal 文件夹。无需另装 Python、Node 或填写 API Key。需要 Windows x64 交互式桌面、同一 Windows 用户已登录的 Google Gemini 桌面应用和可访问 Google 的网络。实测版本为 Gemini 1.27.4 中文界面。使用“对话”页，把窗口留在后台或最小化，关闭登录弹窗，保留空白输入框。
2. 双击“安装与账号设置.cmd”。每次安装都会询问是否使用多个 Gemini 账号。输入账号总数，1 表示只用主账号。需要多个时填写总数，程序为新实例打开独立窗口。请本人逐个登录不同 Google 账号，进入对话页并最小化。它会按当前位置生成配置示例并显示本机状态。移动目录后重新生成。不会代改工作台配置或发送消息。
3. 在支持本地 stdio 的 MCP 工作台中新增 gemini_bridge，命令填 GeminiDelegate.exe 的完整路径，参数只有 serve。也可按下表合并生成的配置，保留已有服务器。重载 MCP 或重启工作台。不要为同一工作台重复添加同名服务。

| 工作台 | 接入方法 |
| --- | --- |
| Codex | 将 codex.toml 中这一段合并进当前账号的 config.toml |
| Claude Code | 在解压目录的 PowerShell 运行下方命令，或按项目合并 mcp.json 到 .mcp.json |
| Antigravity（反重力） | 在 MCP 管理器的原始配置中合并 mcp.json 的 mcpServers 项 |
| VS Code | 参考 vscode.json 的 servers 项 |
| ZCode、dsh、WorkBuddy 等 | 确认安装版本支持本地 stdio 和启动进程，按字段填入命令和参数。若采用 mcpServers 格式可参照 mcp.json |

```powershell
claude mcp add --transport stdio --scope user gemini_bridge -- (Resolve-Path .\GeminiDelegate.exe).Path serve
```

4. 在工作台说“调用 gemini_status 和 gemini_models，列出可用账号、模型和思考等级，不要发消息”。应能看到版本 3.2.0 和桌面菜单。省额度模式默认开启。为了让工作台遵循主动分派和询问策略，将 RULES.md 内容合并到工作台长期指令，例如 AGENTS.md 或 CLAUDE.md。MCP 提供工具，调用时机由工作台决定。工具参数、结果和主代理核验仍会消耗上下文，节省量随任务而变。

配置参考见 [MCP stdio](https://modelcontextprotocol.io/specification/2025-06-18/basic/transports)、[Codex MCP](https://developers.openai.com/codex/mcp/) 和 [Claude Code MCP](https://code.claude.com/docs/en/mcp)。这些示例不能保证每个第三方客户端的版本都兼容。只支持远程 URL 的工作台、云端无桌面进程、macOS、Linux、浏览器版 Gemini 无法直接使用本包。

## 跨工作台共享服务

在当前登录的 Windows 用户会话中运行一个后台进程。所有使用这套配置的本地 stdio 客户端共用它。单独的工作台仍需注册 MCP。启用后，每次从对应路径启动 MCP 时都会检查并按需拉起共享进程。移动程序后请重新启用。无需管理员权限，无需开放端口。可以直接从 PowerShell 启动和检查。

```powershell
.\GeminiDelegate.exe service-enable
.\GeminiDelegate.exe service-status
```

- 关闭某个工作台不会取消已交给共享服务的任务。一个客户端用 gemini_submit 得到 shared=true 后，另一个客户端可用同一个 job_id 调用 gemini_result。不要把任务编号传给其他用户。关闭按需启动并等待已接收任务完成后退出可运行 .\GeminiDelegate.exe service-stop。
- 如果没有启动共享服务，客户端独立处理任务，仍共享账号锁、计数、监控计划和请求去重信息。此时 shared=false，异步结果只保存在原 MCP 进程内。
- 任务和结果用 Windows 当前用户的 DPAPI 加密存入 %LOCALAPPDATA%\GeminiDelegate\.locks\service.sqlite3。共享进程开始执行后清空队列中的请求正文，结果保留约 30 分钟。相同 Windows 账号下的进程属于同一信任范围。服务中断后不会自动重发未确认的任务。
- 超过 180 秒仍显示“停止回答”等生成标志且匹配本次消息时，程序继续等待。timeout 表示失去对应生成信号后等待完整结果的秒数。工作台自身可能提前断开。长任务请用 gemini_submit 和 gemini_result，保留编号，直到收到最终结果。生成结束时会给富文本和复制按钮至少 60 秒的收尾时间。若页面一直显示生成中，可在 Gemini 窗口里手动停止。请勿同时重发。

## 工具和例子

| 工具 | 用途 |
| --- | --- |
| gemini_status | 不启动应用。返回窗口状态、跨进程等待票数、当日发送轮次和完成任务数，计数与账户用量独立 |
| gemini_setup | 不传参数时弹出表单或返回需转问用户的问题。用户明确指定后用 total 设置账号总数 |
| gemini_quota | 读取用量限额，默认所有已启用且已打开的空闲账号。slot 可固定单个账号 |
| gemini_models | 可按需启动应用，打开菜单读取选项，不发送消息。默认查 1 号。thinking_options 对应当前模式 |
| gemini_ask | 单任务，支持指定账号、模型、思考等级、文件和防重编号 |
| gemini_pair | first 固定给 1 号、second 给 2 号，未配置第二账号时拒绝整个请求 |
| gemini_batch | 多个独立文本任务，同一组共用模型设置。按输入顺序返回，每个账号最多同时执行 1 条 |
| gemini_submit | 返回 job_id 与 shared。独立模式至多保留 32 组，跨客户端取回需要共享服务 |
| gemini_result | 传 job_id 和可选 wait_seconds（0–30）。running 时继续等候，done 时取 results。完成后保留 30 分钟，独立模式下进程退出即丢失 |

例如在工作台要求“请把下面两条公开资料归纳任务交给 Gemini，然后自己核查”。以下为 gemini_submit 的参数示例。

```json
{"tasks":["列举三种常见的排序算法，限 60 字","写出两条排序算法边界测试，限 60 字"],"slot":1,"model":"neon","thinking":"medium","timeout":300}
```

## 账号与调度

每次用户明确要求使用 Gemini、省额度模式、配置账号或查看额度时，工作台应先调用 gemini_setup 询问账号数。用户已明确数量可直接采用。支持 elicitation 的客户端可以显示表单，其他客户端由主代理转问。输入 1 仅使用主账号，取消保留原设置。MCP 服务只接收工具调用，无法直接监听工作台里的所有用户消息。只手工复制配置而未运行安装程序时，请主动调用 gemini_setup。子任务、后台巡检、同一指令的轮询不重复提问。

- 账号 slot 默认 0 自动挑选，正整数固定到该编号。只有一个账号时串行处理。启用 N 个账号时，同批最多 N 条并行，每个账号都有独立的跨工作台锁。数量受本机内存、桌面资源、账号和工作台约束。不同实例若登录同一账号，仍共享该账号额度。仅在所有已启用账号均获准接收材料时使用自动分配。
- 再次双击“安装与账号设置.cmd”可调整数量。缩减只停用多余编号，保留登录和文件，已发送的消息无法撤回。额外实例保存在 %LOCALAPPDATA%\GeminiDelegate\Profile2、Profile3 等目录。兼容旧变量 GEMINI_PROFILE_2，各工作台设置须一致。所有实例共用同一套启用数量和计数。不要复制凭证。
- “双实例实测.cmd”会检查 1、2 号是否都空闲，分别向 Google 发送一个随机回执请求，并检查回执内容及两个请求时间区间是否重叠。它不能证明两个 Google 登录身份不同，请自行确认。
- 尚未登录时程序不会替你登录。需要时在窗口亲自完成验证。只用 Gemini 官方应用的正常界面，不会提升服务本身的限额。

## 剩余额度

双击“查看额度.cmd”立即刷新。gemini_quota 读取设置中的“用量限额”页，返回 current、weekly 的已用与剩余百分比、页面显示的重置时间和采集时间。百分比按页面精度计算，不能换算成剩余请求数。只读已打开的空闲窗口，刷新会暂时访问设置，然后回到新对话。旧聊天仍可从历史打开。无法读取时仅显示原因及可能的上次读数，不会猜测。切换账号后请重新刷新，旧缓存对应原实例上一次登录。Google 的[用量说明](https://support.google.com/gemini/answer/16275805)适用。

- 默认每 15 分钟检查一次，遇到可识别的重置时间会提前复查。此功能在共享服务或至少一个 MCP 服务进程运行时生效。旧版已关闭监控的用户可用 gemini_quota 传 {"interval_minutes":15} 启用。传 {"interval_minutes":0,"refresh":false} 关闭定期检查。传 {"refresh":false} 仅读缓存。不同工作台共用计划。仅保存各实例最近一次读数，不发送监控消息或自动切换订阅。
- 在 PowerShell 运行 .\GeminiDelegate.exe setup、.\GeminiDelegate.exe quota 或 .\GeminiDelegate.exe quota --cached 也可配置或查询。

## 自动分配规则

- 自动分配时优先选择两个周期都还有余量的账号。当前周期占 65%，每周占 35%，越接近重置越优先，总分上限为较低余额百分数的 1.5 倍。分数可以超过 100，不能当作百分比。平分时优先使用已启动且当天发送较少的实例。gemini_status 的 routing 字段列出评分、暂停原因和重置时间戳。
- 任一周期显示 0% 时停止派发。重置时刻按本地显示时间解析。重置后需重新读到非零用量余额才能恢复。无法解析时间时按周期复查。过期数据、接近耗尽的用量、连续四轮发送或未确认回复会触发派单前复查。复查失败会跳过该实例。关闭定时监控仍保留派单前的检查。
- 固定账号耗尽会报错，不会转发给其他账号。所有实例耗尽或不可用时返回错误，不会无限重试。桌面显示可能有延迟，外部使用、模型成本和账户切换会让读数滞后，无法保证每次发送都有足够额度。

## 操作边界

- model 与 thinking 留空沿用桌面状态。传菜单返回的 id，例如 auto、hydrogen、neon、carbon 和 low、medium、high。自动模式可能没有思考等级。ui_enabled 只代表按钮状态，付费限制可能在选中后才出现。校验失败则停止，绝不替你升级。选择会改变桌面后续默认值。未指定的等级可能返回 null。每项任务使用新对话，首行 GB 编号用于匹配回复。
- 无生成信号时等待 10–900 秒。窗口排队上限 90 秒，繁忙时检查每条结果。长任务用提交和查询。gemini_ask 和 gemini_submit 可附 request_id，建议用新的 UUID 标识一次意图。同机 24 小时内相同编号拒绝再次派发，包括失败的请求。超时、断线或取消后先核对窗口和历史，避免重复。禁止借此绕过服务限制。
- 消息与文件片段会发往 Google，可能留在聊天历史中。桥接器不读取登录凭证，不开放网络端口，不执行回复里的命令。磁盘上的调度库保存队列、计数、编号散列、监控周期和最近额度读数。确需授权文件时把 UTF-8 副本放在 %LOCALAPPDATA%\GeminiDelegate\inbox，在 gemini_ask.files 逐个列出文件名。最多 8 个，单文件 1 MB。支持 txt、md、csv、json、py、js、log。save=true 可在同级 outbox 新建一个 txt。实际读写见 actions。
- 后台启动可能短暂闪窗。正在前台、存在草稿或附件、登录失效、菜单改版时请先处理窗口。避免锁屏、休眠、远程会话断开、操作同一窗口或强行结束守护进程。UI 自动化可能漏掉公式、图表和代码格式，须复核。客户端必须允许启动本地子进程及桌面访问。
- 本包采用 Windows UI Automation。Gemini 更新后若找不到控件，请保留草稿，手动检查对话页和登录状态。PowerShell 可运行 .\GeminiDelegate.exe status 或 .\GeminiDelegate.exe models 作诊断。退出工作台后移除相应 MCP 配置即可停用。

## 源码复现

仓库根目录和便携包的 source 目录均提供源码。在全新的 Windows x64 Python 3.14 虚拟环境安装 requirements.txt 和 pyinstaller==6.22.2，激活后运行 python -m unittest test_bridge 和 .\build.ps1，再运行 .\package.ps1 即可生成便携 ZIP。smoke.py 接收生成的 exe 路径，可选 --inspect 查询菜单、--quota 读取额度、--form 测试取消表单、--parallel 发送两个随机回执并核查并行。--live 会向 Google 发送一条乘法测试并切换到 Hydrogen 低档。构建脚本会替换其 dist 下的同名生成目录。
