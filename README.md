# Agent Harness

当前推荐入口文档。这个项目定位为**单仓库的软件开发闭环 harness**：给它一个本地仓库和目标说明，它会把目标拆成结构化工作单元，并按“读取上下文、基线检查、执行、验证、记录、提交”的固定节奏推进。

历史试用说明保留在 [TRIAL_GUIDE.md](/Users/swarteachou/Desktop/wuxian/agent_harness/TRIAL_GUIDE.md)。开发者结构说明见 [ARCHITECTURE.md](/Users/swarteachou/Desktop/wuxian/agent_harness/ARCHITECTURE.md)。

## 产品边界

这个项目负责：

- 单个本地仓库的初始化、会话推进、验证、进度交接、git 提交
- 使用仓库内持久化工件跨多轮 session 续跑
- 用结构化 verifier 保证“通过验证后才能完成工作单元”

这个项目当前不负责：

- 多 repo 调度
- Issue / PR / CI / release 全流程编排
- 复杂多 agent 平台

## 核心工件

目标仓库初始化后会生成这些工件：

- `project_spec.md`
- `feature_list.json`
- `claude-progress.txt`
- `init.sh`

其中：

- `feature_list.json` 仍保留原文件名，但内部语义已升级为**结构化工作单元列表**
- 每个工作单元至少包含 `title`、`description`、`acceptance_criteria`、`verification_commands`、`status`
- 为兼容旧流程，仍会保留 `passes` 和 `steps` 字段
- `.agent_harness/session_outcomes/` 会保留每轮 session 的结构化 QA/outcome 记录

## 工作方式

### 1. 初始化

首次运行时：

- 读取目标说明文件
- 生成结构化 `feature_list.json`
- 生成 `claude-progress.txt`
- 生成仓库级基线脚本 `init.sh`
- 初始化或更新 git 基线提交

### 2. 开发 Session

每次后续 session 都遵循固定协议：

1. 仓库必须先是干净的
2. 读取 `claude-progress.txt`、`feature_list.json`、最近 git log
3. 运行 `init.sh` 做仓库级 baseline smoke test
4. 若基线已坏，先修基线
5. 只选择一个未完成工作单元推进
6. 运行外部 agent 或生成 prompt 等待 agent
7. 再次运行 baseline，并执行该工作单元的 `verification_commands`
8. baseline + verifier 通过后，再由独立 evaluator 给出 `pass` / `fail` / `needs_review`
9. 只有 evaluator=`pass` 且工作单元状态被标记为完成，session 才算完成
10. 写入进度、QA outcome 并提交 git，保证仓库保持干净

## 运行契约

默认开发契约是：**从项目根目录运行命令**

```bash
cd /Users/swarteachou/Desktop/wuxian/agent_harness
```

标准测试命令：

```bash
PYTHONPYCACHEPREFIX=/tmp/agent_harness_pyc python3 -m unittest discover -s tests -v
```

推荐 CLI 方式：

```bash
python3 main.py -h
```

安装后也支持 console script：

```bash
agent-harness --help
```

## CLI

初始化仓库：

```bash
python3 main.py init --repo-path /path/to/repo --goal-file /path/to/goal.md
```

运行一个或多个 session：

```bash
python3 main.py run --repo-path /path/to/repo --max-sessions 1
```

查看当前状态：

```bash
python3 main.py status --repo-path /path/to/repo
```

## 外部 Agent 集成

`run` 命令会始终生成本轮 session prompt。若要让 harness 真正调用外部 AI coding agent，需要配置环境变量：

```bash
export AGENT_HARNESS_AGENT_COMMAND='your-agent-cli --repo {repo_path} --prompt {prompt_path}'
```

支持的占位符：

- `{repo_path}`
- `{prompt_path}`
- `{feature_id}`
- `{feature_title}`
- `{feature_description}`
- `{work_item_id}`
- `{work_item_title}`
- `{work_item_description}`

如果未配置这个环境变量，`run` 会：

- 运行仓库基线 smoke test
- 选择下一个工作单元
- 生成 session prompt
- 跑结构化 verifier
- 写入进度记录
- 提交本轮 harness 记录

但不会真正修改业务代码。

## 扩展点启用

可选扩展通过环境变量加载 Python 类或零参工厂，格式固定为 `package.module:Symbol`：

```bash
export AGENT_HARNESS_PLANNER='my_ext.planner:MyPlanner'
export AGENT_HARNESS_CONTRACT_BUILDER='my_ext.contracts:build_contract_builder'
export AGENT_HARNESS_EVALUATOR='my_ext.evaluator:MyEvaluator'
```

- `AGENT_HARNESS_PLANNER`
  - 在 `init` 阶段返回结构化 `PlannerResult`，否则回退到内置启发式拆分
- `AGENT_HARNESS_CONTRACT_BUILDER`
  - 在 `run` 阶段生成本轮 session contract；未配置时使用内置 deterministic builder
- `AGENT_HARNESS_EVALUATOR`
  - 在 baseline + verifier 通过后给出独立完成判断；未配置时使用内置 pass-through evaluator

加载失败、实例化失败或返回非法结果时，harness 只记录 warning 并自动回退，不会让 `init` / `run` 直接失败。

## 安全模型

- 写操作限定在目标仓库目录内
- `init.sh` 和工作单元 verifier 命令都必须经过 allowlist 校验
- 破坏性 git 子命令会被阻止
- 指向仓库外绝对路径的命令会被阻止
- `.agent_harness/` 会写入目标仓库的 `.git/info/exclude`，默认不参与业务提交

## 兼容层

仓库仍保留旧的 `AgentLoop`、checkpoint 和任务队列模块，但它们现在属于 legacy 兼容层，不再是默认入口。
