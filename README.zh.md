# Agent Relay Harness

[English](README.md)

这是一个“帮你盯着一个代码仓库持续干活”的小工具。

你给它两个东西：

- 一个本地 git 仓库
- 一份目标说明文件，比如 `goal.md`

它会把目标拆成工作项，然后每一轮只推进一个工作项：生成 prompt，调用外部 agent，跑验证，判断是否完成，记录进度，并提交 git。

## 它能做什么

- 把目标说明变成 `feature_list.json`
- 在目标仓库保存 `project_spec.md`、`agent-progress.txt`、`init.sh`
- 每轮只处理一个 work item
- 调用任意外部 agent 命令，不绑定某一家工具
- 在验证和 evaluator 都通过后，由 harness 自动把 work item 标记完成
- 把结构化结果写到 `.agent_relay/session_outcomes/`
- 用 `agent-relay:` 前缀提交本轮结果

## 它不做什么

- 不自动管理多个仓库
- 不编排 PR、CI 或 release
- 不依赖远程服务
- 不配置外部 agent 时，不会自己改业务代码

## 安装

```bash
cd /path/to/agent-relay-harness
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
```

确认 CLI 可用：

```bash
agent-relay --help
```

## 快速开始

准备一个 `goal.md`：

```md
# 目标

- 做一个极简待办工具
- 支持新增待办
- 支持列出待办
- 支持标记完成
```

初始化目标仓库：

```bash
agent-relay init --repo-path /path/to/your/repo --goal-file /path/to/goal.md
```

运行一轮：

```bash
agent-relay run --repo-path /path/to/your/repo --max-sessions 1
```

查看状态：

```bash
agent-relay status --repo-path /path/to/your/repo
```

## 如果没有配置外部 agent

`run` 会生成本轮 prompt，并在 `.agent_relay/` 里写内部 outcome，状态为 `prompt_ready`。

它不会：

- 修改业务代码
- 跑 post-session verifier
- 写 tracked progress
- 创建无意义提交

## 配置外部 agent

设置 `AGENT_RELAY_AGENT_COMMAND`：

```bash
export AGENT_RELAY_AGENT_COMMAND='your-agent-cli --repo {repo_path} --prompt {prompt_path}'
```

可用占位符：

- `{repo_path}`
- `{prompt_path}`
- `{feature_id}`
- `{feature_title}`
- `{feature_description}`
- `{work_item_id}`
- `{work_item_title}`
- `{work_item_description}`

外部 agent 只需要改业务代码。不要手动把 `feature_list.json` 标完成，也不要写 `agent-progress.txt`；这些由 Agent Relay 在 QA 通过后统一处理。

## 外部 planner

设置 `AGENT_RELAY_PLANNER_COMMAND` 可以替换默认任务拆分：

```bash
export AGENT_RELAY_PLANNER_COMMAND='planner-cli --repo {repo_path} --goal {goal_file}'
```

命令从目标仓库运行，并把 JSON 写到 stdout：

```json
{
  "project_summary": "Todo CLI",
  "work_items": [
    {
      "id": "todo-001",
      "title": "Add todo storage",
      "description": "Persist todos locally.",
      "acceptance_criteria": ["Todos survive process restarts."],
      "verification_commands": ["python3 -m unittest discover -s tests"],
      "status": "pending"
    }
  ]
}
```

如果命令失败或 JSON 不合法，会自动退回内置 planner。

## 目标仓库里会多出哪些文件

- `project_spec.md`：原始目标说明
- `feature_list.json`：工作项和完成状态
- `agent-progress.txt`：人能直接看的进度日志
- `init.sh`：每轮前后都会跑的基础检查
- `.agent_relay/`：prompt、outcome、log 等内部文件

旧仓库里的 `claude-progress.txt` 仍可读取；当仓库是 clean 状态时，下一次 `run` 会迁移成 `agent-progress.txt`。

## 测试

```bash
source .venv/bin/activate
pytest -q
```
