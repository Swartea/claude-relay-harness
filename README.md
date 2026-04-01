# Agent Harness

面向代码仓库的长时运行开发 harness，参考 Anthropic 的《[Effective harnesses for long-running agents](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents)》思路实现。

这个项目不再以“自由文本任务队列”为主，而是围绕仓库内的 4 个持久化工件来跨多轮 session 接力：

- `project_spec.md`
- `feature_list.json`
- `claude-progress.txt`
- `init.sh`

## 工作方式

### 1. Initializer

首次运行时：

- 读取人工提供的目标文件
- 生成结构化 `feature_list.json`
- 生成 `claude-progress.txt`
- 生成 `init.sh`
- 初始化或更新 git 基线提交

### 2. Coding Session

每次后续 session 都遵循固定协议：

1. 确认工作目录
2. 读取 `claude-progress.txt`、`feature_list.json`、最近 git log
3. 运行 `init.sh` 做基线 smoke test
4. 若基线已坏，先修基线
5. 只选择一个 `passes=false` 的 feature 推进
6. 验证通过后才能把 feature 标记为通过
7. 写入进度并提交 git，保证仓库保持干净

## CLI

### 初始化仓库

```bash
python3 main.py init --repo-path /path/to/repo --goal-file /path/to/goal.md
```

### 运行一个或多个 session

```bash
python3 main.py run --repo-path /path/to/repo --max-sessions 1
```

### 查看当前状态

```bash
python3 main.py status --repo-path /path/to/repo
```

## 外部 Agent 集成

`run` 命令会始终生成本轮 session prompt。若要让 harness 真正调用外部 AI coding agent，需要配置环境变量：

```bash
export AGENT_HARNESS_AGENT_COMMAND='your-agent-cli --repo {repo_path} --prompt {prompt_path}'
```

可用占位符：

- `{repo_path}`
- `{prompt_path}`
- `{feature_id}`
- `{feature_description}`

如果未配置这个环境变量，`run` 会只做这些事：

- 运行仓库基线 smoke test
- 选择下一个 feature
- 生成 session prompt
- 写入进度记录
- 提交本轮 harness 记录

但不会真正修改业务代码。

## 生成的仓库结构

初始化后，目标仓库会包含：

```text
repo/
├── .agent_harness/
│   ├── logs/
│   └── session_prompts/
├── project_spec.md
├── feature_list.json
├── claude-progress.txt
├── init.sh
└── ...existing repo files
```

## 安全模型

- 写操作限定在目标仓库目录内
- `init.sh` 的命令必须经过 allowlist 校验
- 破坏性 git 子命令会被阻止
- 指向仓库外绝对路径的命令会被阻止

## 兼容层

仓库仍保留旧的 `AgentLoop`、checkpoint 和任务队列模块，但它们现在属于 legacy 兼容层，不再是默认入口。

## 测试

项目测试使用标准库 `unittest`，当前环境不需要额外安装 `pytest`：

```bash
PYTHONPYCACHEPREFIX=/tmp/agent_harness_pyc python3 -m unittest discover -s tests -v
```
