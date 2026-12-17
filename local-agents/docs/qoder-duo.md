# Qwen4 主导、DeepSeek 执行的生态瓶

这个例子已经安装为 `@local-cli/terrariums/qoder_duo`。

## 先理解三个对象

- **模型配置**：选择模型、推理档位和上下文窗口。
- **Creature**：有独立对话历史、角色和工具的 Agent。
- **Terrarium**：把这些 Agent 组成一个团队，管理派单、结果路由和会话。

这套团队的入口是 **root（Qwen4）**。你向 root 提目标，它向 DeepSeek 派单；
DeepSeek 的完整回合结束后，结果自动返回 root，再由 Qwen4 判断下一步。

```text
你 → Qwen4：理解目标、设计、拆解、验收
         ↓ 任务（范围、约束、交付物、验证）
      DeepSeek：读文件、实现、运行检查、汇报
         ↑ 完成报告（路径、结果、失败、未完成项）
     Qwen4：审查 → 要求修正或向你汇总
```

| 节点 | 模型 | 默认参数 | 职责 |
| --- | --- | --- | --- |
| `root` | Qwen4-Max，经 `qoder-coordinator` 接入 | xhigh / 1M | 拆解、派单、审查证据、决定返工、对用户汇报 |
| `deepseek` | DeepSeek-Flash，经 `qoder-cli` 接入 | max / 1M | 文件调查、底层实现、运行检查、报告结果 |

DeepSeek 使用 Qoder 当前的 `DeepSeek-Flash` 别名，具体服务端版本由 Qoder 路由。

## 从网页开始

1. 打开 <http://10.131.254.143:18080/> 并刷新。
2. 新建会话，选择 **Terrarium（生态瓶）**，配方填写 `@local-cli/terrariums/qoder_duo`。
3. 将工作目录设为要处理的项目的绝对路径，然后启动。
4. 启动后向 **root（Qwen4）** 输入任务。在成员列表中选择 `deepseek` 可以看它的对话和报告。

也可以在 Studio 中打开 `local-cli` 包，在概览的生态瓶列表找到 **qoder_duo**，点击运行。

第一次可以用一个容易观察的只读任务：

> 请让 DeepSeek 调查当前项目的入口、主要目录和测试命令，汇报文件路径与依据。
> 你负责根据它的实际报告整理项目结构，并给出一个三步开发计划。本轮不修改文件。

你应看到 root 的派单记录、DeepSeek 的完成报告，以及 Qwen4 对报告的整理。
“任务已送达”只是派单回执，要等 DeepSeek 的实际报告才能判断任务是否完成。

## 从终端开始

```bash
source /usr/local/anaconda3/etc/profile.d/conda.sh
conda activate kohakuterrarium
cd /替换成你的项目绝对路径
kt run @local-cli/terrariums/qoder_duo --mode tui
```

`tui` 适合切换观察成员；只想在命令行与 root 对话时用 `--mode cli`。
当前 CLI 用 `kt run` 自动识别 Creature 或 Terrarium 配置。

会话默认自动保存。继续最近一次会话：

```bash
kt resume --last
```

## 如何把开发任务交给团队

一个好任务至少包含目标、允许改动范围、约束和验收条件。例如：

> 为当前项目增加输入参数校验。
> Qwen4 负责调查后的方案、接口约束和最终验收；DeepSeek 负责具体实现与测试。
> 先确认入口和已有测试方式，然后完成最小改动。不要提交 Git，不要改动已有实验数据。
> 最后列出修改文件、运行过的检查、检查结果和剩余问题。

Qwen4 每次派单也应带上文件范围、交付物、验证方法。DeepSeek 会保留自己的对话历史，
但不会自动收到 Qwen4 的全部历史；它主要通过派单内容获得任务背景。
两者共享所选工作目录中的文件。

DeepSeek 收到不清楚的任务或遇到权限、测试环境问题时，应把问题报告给 Qwen4。
Qwen4 可以补充条件并再次派单。其验收依据是 worker 提供的文件、差异、检查结果，
需要更多证据时会再要求 worker 做针对性检查。

## 配置里最重要的几行

实际配方在 `local-agents/terrariums/qoder_duo/terrarium.yaml`：

```yaml
terrarium:
  name: qoder_duo
  root:
    base_config: "@local-cli/creatures/qwen4-lead"
  creatures:
    - name: deepseek
      base_config: "@local-cli/creatures/qoder-deepseek"
      output_wiring:
        - {to: root, with_content: true}
  channels: {}
```

`root` 指定团队入口，`creatures` 列出执行者，`output_wiring` 负责把执行者的最终报告送回 root。
这里使用直接派单和输出路由，不需要再手动声明广播频道。

`qwen4-lead` 指定 `qoder-coordinator/qwen4-max@reasoning=xhigh,context=1m`，
`qoder-deepseek` 指定 `qoder-cli/deepseek-v4.1-flash-max-1m`。
在网页切换 root 模型时，选择 **qoder-coordinator**；worker 使用 **qoder-cli**。
普通 Qoder worker 和协调者是不同的接入角色，协调者负责调用框架的派单接口。
日常试用可以把 root 的 `reasoning` 从 `xhigh` 调为 `high`，减少等待时间。
一次任务包含负责人派单、执行者工作、负责人验收等多次模型调用，整体耗时通常高于单个 Agent。

## 加到三个 Agent：一个负责人、两个执行者

复制团队配方到你自己的目录，再使用不同的成员名，并更新负责人的 worker 名单：

```yaml
terrarium:
  name: qoder_parallel
  root:
    base_config: "@local-cli/creatures/qwen4-lead"
    controller:
      extra_body:
        coordinator_workers: [deepseek_impl, deepseek_test]
  creatures:
    - name: deepseek_impl
      base_config: "@local-cli/creatures/qoder-deepseek"
      system_prompt: >-
        Implement the coordinator's assigned source changes. Respect the
        assigned file scope and report changes, checks and unresolved issues.
      output_wiring:
        - {to: root, with_content: true}
    - name: deepseek_test
      base_config: "@local-cli/creatures/qoder-deepseek"
      system_prompt: >-
        Implement tests and perform independent checks assigned by the
        coordinator. Respect the assigned file scope and report evidence.
      output_wiring:
        - {to: root, with_content: true}
  channels: {}
```

用 `kt run /你的配方目录 --mode tui` 启动。
让 Qwen4 按文件分配并发任务，例如实现者写 `src/`，测试者写 `tests/`。
依赖实现完成才能运行的检查应安排在实现报告之后；多人需要修改同一批源文件时，使用各自独立的 worktree。

## 当前接入的边界

- root 的 Qoder 内部执行工具关闭，通过框架派单给 worker；worker 使用自己的 Qoder 工具和权限配置。
- CLI 内部的逐个文件/终端工具步骤尚未映射成 KohakuTerrarium 的工具事件，实际过程由 CLI 管理，最终报告返回框架。
- 每轮启动独立 Qoder CLI 进程，由 KohakuTerrarium 提供该 Creature 的历史并保存团队会话。
- 所有成员使用这台服务器上 Qoder CLI 已登录的账号及其额度，并发能力受 Qoder 服务端限制。
