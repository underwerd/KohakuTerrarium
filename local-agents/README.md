# 本地 CLI Agent

这是安装到 KohakuTerrarium 的 `local-cli` 扩展包。

| 团队角色 | 接入方式 | 默认模型 |
| --- | --- | --- |
| `root`：拆分、派单、汇总 | `agy` CLI，结构化调度接口 | `gemini-4-argon-high` |
| `codex`：主执行 | KohakuTerrarium 内置 Codex 接口 | `gpt-6.1-sol` |
| `qoder`：执行与独立检查 | `qodercli` | `Qwen4-Max` |
| `grok`：执行与独立检查 | `cursor-agent` | `grok-4.7-high` |

CLI 模型名称均通过本机 CLI 的模型列表确认。`agy` 使用本机已安装的
Antigravity CLI，并非另外安装 Google Gemini CLI。认证、额度和内部工具由
各自 CLI 管理；Codex 使用框架配置的 Codex 登录。KohakuTerrarium 保存会话、
管理调度并展示最终结果。独立的 `agy` creature 仍可单独运行 Gemini CLI。

## 使用

```bash
source /usr/local/anaconda3/etc/profile.d/conda.sh
conda activate kohakuterrarium
cd ~/work/KohakuTerrarium

kt run @local-cli/creatures/grok --mode cli
kt run @local-cli/creatures/agy --mode cli
kt run @local-cli/creatures/qoder --mode cli
kt run @local-cli/creatures/qoder-deepseek --mode cli
kt run @local-cli/creatures/codex --mode cli
```

每次选择一个命令运行。CLI 的工作目录绑定到当前 creature 的工作目录；
可以先切换到目标项目，再运行 `kt run`。在 Web 中也可从已安装包中选择这些 creature。

## 可选模型（2026-11-17 核对）

在聊天窗口的模型选择器中，选择对应 provider，再选择模型。
`agy` 使用 `agy-cli`，`qoder` 使用 `qoder-cli`，`grok` 使用 `cursor-cli`。
Argon 团队 root 切换模型时使用 `agy-coordinator`；Qwen4 团队 root 使用
`qoder-coordinator`，保留框架原生派单能力。

| Provider | 配置数量 | 可选项 |
| --- | --- | --- |
| `agy-cli` | 18 | Gemini 4 Argon（low/medium/high）、Hydrogen（low/medium/high/xhigh）、Argon Orchestrator、Gemini 3.8 Flash（low/medium/high）、Claude Opus/Sonnet 5.5（low/medium/high）、GPT-OSS 120B |
| `agy-coordinator` | 18 | 与 agy 相同的模型，用于团队协调者 |
| `qoder-cli` | 16 | Auto、Ultimate、Fast、Efficient、Sonus、Qwen4 Max、Qwen3.8 Max/Flash、Kimi K3.1 Pro/K2.8 Preview、GLM 5.3/Flash、DeepSeek V4 Pro、DeepSeek Flash、MiniMax M3.1 Flash，另保留旧 Qwen 配置名 |
| `qoder-coordinator` | 16 | 与 Qoder 相同的模型，用于团队负责人，可选参数按模型区分 |
| `cursor-cli` | 22 | Grok 4.7、4.6 的 low/medium/high/xhigh，4.5 的 low/medium/high，各有普通与 fast 版本 |
| `cursor-coordinator` | 22 | 与 Cursor / Grok 相同的模型，用于只读协调者 |

列表来自本机 `agy models`、`qodercli --list-models`、`cursor-agent models`，
没有登记当前账号模型列表之外的选项。CLI 服务方更新后，可重新核对并调整清单。
旧配置名 `qoder-cli/qwen4-max-preview` 保留，实际调用当前提供的 `Qwen4-Max`。

### Effort 与 context 选择

模型选择器中的 `reasoning`、`context`、`speed` 选项来自当前 CLI 的模型能力表，
记录在 `local_cli/model_capabilities.json`。同一个模型可直接调整参数，原有固定档位配置名继续可用。

| 接入 | Effort | Context |
| --- | --- | --- |
| agy / 团队 root | 16 项配置可调；Argon、Flash、Claude 为 low/medium/high，Hydrogen 另有 xhigh | 当前 agy CLI 未提供内置模型的 context 切换参数；窗口由 CLI 管理 |
| Qoder | 13 项配置可调；可用档位按模型区分 | 15 项配置可选 200K/400K/1M；Efficient 固定 200K |
| Grok 4.7 | low/medium/high/xhigh，另有 normal/fast 速度选项 | 256K/500K |
| Grok 4.6 | low/medium/high/xhigh，另有 normal/fast | 固定 256K |
| Grok 4.5 | low/medium/high，另有 normal/fast | 固定 256K |

agy 的 Orchestrator 与 GPT-OSS 被 CLI 标记为 effort 不可调。
Qoder 的 Auto、Fast、Efficient 没有独立 effort 档位；它们的 context 选择仍按能力表提供。
Qoder 中 `none` 表示不使用 reasoning effort，不是 `low` 的别名。

```bash
kt run @local-cli/creatures/agy --mode cli \
  --llm 'agy-cli/gemini-4-argon-high@reasoning=low'
kt run @local-cli/creatures/qoder --mode cli \
  --llm 'qoder-cli/qwen4-max@reasoning=xhigh,context=400k'
kt run @local-cli/creatures/grok --mode cli \
  --llm 'cursor-cli/grok-4.7-high@reasoning=low,context=500k,speed=normal'
```

agy 通过已发布的模型 ID 映射 effort；Cursor 通过官方模型目录的参数化 ID 传递 effort、
context 与 fast。参数会实际影响 CLI 调用，固定窗口的模型不提供额外 context 档位。

### DeepSeek Flash：最高推理档位与 1M 上下文

直接选择 `qoder-deepseek` creature，或将现有 Qoder 会话模型切为：

```text
qoder-cli/deepseek-v4.1-flash-max-1m
```

Qoder 当前公开的 CLI 模型名是 `DeepSeek-Flash`，具体服务端版本由 Qoder 路由。
默认配置为 `reasoning_effort: max`、`max_context: 1000000`，实际命令包含
`--model DeepSeek-Flash --reasoning-effort max --context-window 1000000`。
在模型选择器中还可调整 `reasoning`（none/low/high/max）和 `context`（200k/400k/1m）。

```bash
kt run @local-cli/creatures/qoder-deepseek --mode cli
kt run @local-cli/creatures/qoder --mode cli \
  --llm 'qoder-cli/deepseek-v4.1-flash-max-1m@reasoning=high,context=400k'
kt run @local-cli/creatures/agy --mode cli --llm agy-cli/gemini-4-hydrogen-xhigh
kt run @local-cli/creatures/grok --mode cli --llm cursor-cli/grok-4.7-xhigh-fast
```

`max_context` 是框架的上下文预算；Qoder 的 `extra_body.cli_context_window`
才会设置 CLI 的 `--context-window`。DeepSeek 的 context 变体会同步更新两者。
标准字段 `reasoning_effort` 会传成 CLI 的 `--reasoning-effort`。
agy 的 `max_context: 128000` 仍是框架侧保守预算，不是对 CLI 模型实际窗口大小的声明。
这些都是单次调用参数，不修改 agy、Qoder 或 Cursor 的全局设置。

模型清单通过包 manifest 自动刷新；参数接入使用独立模块，已有服务无需重启。
浏览器刷新后即可看到新增选项，已有会话继续保留原模型，主动切换后使用新配置。

启动 Argon 协调的四角色团队：

```bash
kt run @local-cli/terrariums/cli_team --mode tui
```

Argon 通过 agy 的 `--json-schema` 输出结构化决策，接入层验证工具名、
参数和 worker 名称后，将决策转换成框架原生 `group_send` / `group_status`
调用。worker 完成后自动将结果送回 Argon，再由它继续拆分或汇总。
任务送达回执与 worker 完成报告分开处理，派单回执不能作为完成依据。
并发修改时应分配不同文件或使用独立 worktree。

## Qwen4 主导、DeepSeek 执行

分工配置已整合到 **Lab/network、group 的 Graph、Chat 和 Settings**：
点选成员后在右侧编辑角色与职责，保存后下一轮生效，并随当前会话保存。
新建会话可选择“配置团队”，添加成员时也可指定角色。
每个 group 独立管理分工，原来的左侧独立入口已撤下。
使用方法见 [按角色配置团队](docs/team-builder.md)。

新增 `qoder_duo` 生态瓶：root 使用 Qwen4-Max（xhigh / 1M）负责拆解、派单、审查与汇总，
DeepSeek Flash（max / 1M）负责调查、实现与检查，完成报告自动返回 root。

```bash
kt run @local-cli/terrariums/qoder_duo --mode tui
```

在目标项目目录运行，或在 Web 的 `local-cli` 包中选择 `qoder_duo` 并设置工作目录。
完整的入门任务、配方解释和增加第二个 DeepSeek 执行者的示例见
[Qwen4 + DeepSeek 协作教程](docs/qoder-duo.md)。

Qwen4 使用新的 `qoder-coordinator` 接入，调度决定经校验后转换为框架原生工具调用；
root 的 Qoder 内部工具和 MCP 工具关闭，实际执行交给 worker。
此接入使用模型生成 JSON 决策并进行严格校验，不依赖 Qoder 提供 JSON Schema 输出参数。

## 安装与检查

```bash
python -m pip install -e ./local-agents
kt install ./local-agents -e
kt doctor @local-cli/creatures/grok
kt doctor @local-cli/creatures/agy
kt doctor @local-cli/creatures/qoder
kt doctor @local-cli/creatures/qoder-deepseek
kt doctor @local-cli/creatures/codex
kt doctor @local-cli/creatures/coordinator
kt doctor @local-cli/creatures/qwen4-lead
python -m unittest discover -s local-agents/tests -v
```

此包通过公开的 `llm_backends` 和 plugin 扩展接口加载。配置与接入代码都在
`local-agents/` 下。CLI 参数参考本机 `--help`、[Cursor JSON 输出文档](https://docs.cursor.com/en/cli/reference/output-format)
和 [Qoder 模型与推理参数](https://docs.qoder.com/cli/model)。agy 的模型选择参见
[官方无界面模式文档](https://antigravity.google/docs/cli/headless/)。

## 运行约定

- 每轮启动新的 CLI 会话，将 KohakuTerrarium 的文本历史经 stdin 传入。
  不使用 `--continue` 或恢复共享的 CLI 会话，独立 Agent 的上下文不会混用。
  使用 `kt resume` 时，历史仍由 KohakuTerrarium 提供。
- CLI worker 接收文本任务并返回最终回答；CLI 内部工具步骤尚未映射为
  KohakuTerrarium 的工具事件，图片输入会明确报错。Argon 协调者的调度调用
  作为框架原生工具事件记录；Codex worker 使用框架自身的执行工具。
- 默认每轮超时 900 秒。超时或取消会结束该次 CLI 的进程组。
  可在模型 preset 的 `extra_body` 中设置 `cli_timeout`、`cli_executable`。
- Cursor 默认附加 `--trust`，信任所选工作目录。可设置
  `extra_body.cli_trust_workspace: false` 让 Cursor 自行检查已有的工作区信任。
  三种 CLI 均使用自身权限配置，不附加 `--force` 或跳过权限检查的参数。
  KohakuTerrarium 的工具审批和 sandbox 不覆盖 CLI 内部执行的工具。
- 长对话每轮会重放历史，具有额外上下文开销；自动压缩默认关闭。
  Qoder 与 Cursor 使用所选 context 对应的预算；agy 保留框架侧保守预算。
- Qoder、agy、Cursor 协调者收到完整、成功的纯派单回执后，由本地调度器结束当前回合，
  等实际成员报告或用户输入再继续；等待期间不启动模型 CLI。连续两轮相同的
  `group_status` 查询也会在本地结束。派单错误、变化的状态和混合返回仍交给模型。
  同一轮可批量派发独立任务。执行成员处理任务期间的正常模型调用仍消耗 token。
- 团队显式绑定上表四个默认模型，角色不依赖全局默认模型。`coordinator` creature
  用作团队 root，使用 `agy-coordinator` backend；独立 `agy` creature 使用
  `agy-cli` backend，二者调用同一个 agy 程序和同一个 Argon 模型。

## 实现验证

单元与集成测试覆盖三种 JSON 协议、错误结果、长输入、命令参数注入、
工作目录切换、多轮历史、provider fork、超时和取消后的进程清理，以及
结构化派单校验、工具调用历史配对、实际框架派单、worker 返回和 root 汇总。
真实模型对话属于手动检查，不在自动化测试中发起。

自动化测试还覆盖全部模型目录及其参数选择、DeepSeek 十二种推理/上下文组合、
Grok effort/context/speed 组合、参数传入进程、fork 与切换模型后保留参数，以及无效参数拒绝。
当前 34 项 Python 自动化测试通过，覆盖运行中角色更新、group 隔离、忙碌状态保护、
负责人替换、报告边迁移以及会话恢复。Black、Ruff 和原有 creature 的 doctor 检查通过。
事件等待测试用计数 CLI 验证：派单后负责人调用数保持 1，报告到达后才变为 2；
三种协调者的本地等待用量均为 0，新输入与错误不被拦截，空闲负责人可在成员忙碌时安全更新。
改名测试覆盖稳定运行 ID、职责草稿、调度名单、报告边、频道订阅、历史与用量迁移、
实时消息来源和保存／恢复；每次持久会话改名前在本机私有 state 目录保留完整备份。
相关前端 167 项测试和生产构建通过。真实浏览器已验证 Lab 创建、Chat 编辑、
group Graph 点选编辑、Settings 一致性以及 Lab 全局 network 点选编辑。
DeepSeek `max + 1M`（完整 `Agent.build` / `run` / `stop`）、agy Hydrogen `xhigh`、
Grok 4.7 `xhigh-fast` 的真实短请求均返回预期标记；未执行填满 1M token 的压力测试。
参数化选择另已通过真实请求验证：agy Argon 从 high 切 low、Qwen4 `xhigh + 400K`、
Grok 4.7 `low + 500K + normal`。未执行填满 400K 或 500K 窗口的压力测试。
本机还已用真实模型验证 Qwen4 调用，以及
Argon 经一次 `group_send` 向 Codex 6.1 Sol 派单、收到 worker 回报并完成汇总的完整链路。
`qoder_duo` 也通过真实双模型验证：Qwen4（xhigh / 1M）仅派单一次，DeepSeek Flash
（max / 1M）通过文件工具读取临时文件中的随机标记，报告自动返回后 Qwen4 正确汇总。
首次验证的 150 秒回合限制触发超时；增加到 240 秒后完整流程通过，未改动 CLI 的默认 900 秒限制。
角色配置器生成的混合团队也经过真实验证：Grok 4.7（Cursor ask 模式）派单给 Qoder
DeepSeek Flash，收到实际文件读取报告后正确汇总。四种类型作为负责人均通过配置构建测试。
原本使用普通 Qoder backend 的 Agent 在线改为负责人，也通过真实 Qwen4 → DeepSeek
文件读取和报告汇总验证。

原生界面测试命令（使用仓库已有的前端开发依赖）：

```bash
cd src/kohakuterrarium-frontend
./node_modules/.bin/vitest run src/components/team/RoleEditor.test.js \
  src/components/shell/newSession/NewSessionDialog.test.js \
  src/components/session-v2/settings/SettingsTab.test.js
```
