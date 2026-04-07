# Agent Harness

这是一个“帮你盯着一个代码仓库持续干活”的小工具。

你给它两个东西：

- 一个本地代码仓库
- 一份你想做什么的目标说明

它会帮你把目标拆成小任务，然后每一轮都按固定顺序推进：

1. 先看当前进度
2. 先做最基本检查
3. 选一个任务
4. 让 AI 或人工去实现
5. 跑验证
6. 记录结果
7. 提交 git

如果你是第一次看这个项目，可以把它理解成：

- 它不是“自动写完所有代码的魔法工具”
- 它更像“帮你管流程、管检查、管记录、管提交”的外壳

开发者视角的结构说明见 [ARCHITECTURE.md](/Users/swarteachou/Desktop/wuxian/agent_harness/ARCHITECTURE.md)。
历史试用说明见 [TRIAL_GUIDE.md](/Users/swarteachou/Desktop/wuxian/agent_harness/TRIAL_GUIDE.md)。

## 先说人话：它能帮你做什么

- 把一份需求说明变成 `feature_list.json`
- 在仓库里保存进度，下一轮可以接着跑
- 每次只推进一个任务，避免上下文乱掉
- 在完成前先跑检查，不通过就不算完成
- 把每一轮结果写进 `claude-progress.txt`
- 把每一轮结果提交到 git

## 它不做什么

这版只做单仓库，不做这些事：

- 不管多个 repo
- 不帮你编排 PR / CI / release
- 不带重型浏览器自动化测试系统
- 不依赖远程服务才能跑起来

## 你需要准备什么

最少准备这几样：

- Python 3
- git
- 一个本地仓库
- 一份目标说明文件，比如 `goal.md`

如果你想让它真的去“调用 AI 写代码”，还要额外准备一个外部 agent 命令。

## 3 分钟上手

先进入项目目录：

```bash
cd /Users/swarteachou/Desktop/wuxian/agent_harness
```

先看帮助：

```bash
python3 main.py -h
```

### 第一步：准备一个目标说明文件

比如新建一个 `goal.md`：

```md
# 目标

- 做一个极简待办工具
- 支持新增待办
- 支持列出待办
- 支持标记完成
```

### 第二步：初始化目标仓库

```bash
python3 main.py init --repo-path /path/to/your/repo --goal-file /path/to/goal.md
```

这一步做的事很简单：

- 读取你的目标说明
- 生成任务列表
- 生成进度文件
- 生成最基本检查脚本
- 提交一次初始化 git commit

### 第三步：运行一轮 session

```bash
python3 main.py run --repo-path /path/to/your/repo --max-sessions 1
```

### 第四步：看当前状态

```bash
python3 main.py status --repo-path /path/to/your/repo
```

## 如果你什么都不配，它会发生什么

这是很多人第一次会困惑的地方。

如果你没有配置外部 AI agent，`run` 还是会正常执行，但它只会：

- 检查仓库现在是不是干净的
- 跑基础检查
- 选一个任务
- 生成本轮 prompt
- 跑验证逻辑
- 写进度记录
- 提交 harness 自己的记录

它**不会真的改你的业务代码**。

也就是说：

- `run` 能跑
- 但不会自动写代码
- 你会得到一份 prompt，可以拿去给外部 agent 用

## 如果你想让它真的调用 AI 写代码

需要配置环境变量 `AGENT_HARNESS_AGENT_COMMAND`。

例如：

```bash
export AGENT_HARNESS_AGENT_COMMAND='your-agent-cli --repo {repo_path} --prompt {prompt_path}'
```

可用占位符有：

- `{repo_path}`
- `{prompt_path}`
- `{feature_id}`
- `{feature_title}`
- `{feature_description}`
- `{work_item_id}`
- `{work_item_title}`
- `{work_item_description}`

你可以把它理解成：

- harness 负责准备上下文和流程
- 外部 agent 负责真正去改代码

## 仓库里会多出哪些文件

初始化后，目标仓库里会多出这些工件：

- `project_spec.md`
- `feature_list.json`
- `claude-progress.txt`
- `init.sh`
- `.agent_harness/`

它们分别是干什么的：

- `project_spec.md`
  - 保存目标说明，方便后续每轮都能看到
- `feature_list.json`
  - 任务列表。哪个做完了，哪个没做完，都看这个
- `claude-progress.txt`
  - 人能直接看的进度日志
- `init.sh`
  - 每轮开始和结束都会跑的基础检查脚本
- `.agent_harness/`
  - harness 自己的内部目录，放 prompt、outcome 等记录

## 一轮 `run` 到底做了什么

你可以把它理解成固定流水线：

1. 先确认仓库是不是干净的
2. 跑 `init.sh`
3. 如果基础检查没过，先停下来
4. 从 `feature_list.json` 里挑一个还没完成的任务
5. 生成本轮 session prompt
6. 调用外部 agent，或者只生成 prompt
7. 再跑一遍基础检查
8. 再跑这个任务自己的验证命令
9. evaluator 决定这轮能不能算完成
10. 写进度、写 outcome、做 git 提交

流程图如下：

```mermaid
flowchart TD
    Start["run 开始"] --> Clean{"仓库是干净的吗？"}
    Clean -- "否" --> Dirty["blocked\nrepo_dirty"]

    Clean -- "是" --> Pre["运行 init.sh\nbaseline pre"]
    Pre --> PreOk{"通过吗？"}
    PreOk -- "否" --> BaselinePreFail["blocked\nbaseline_failed"]

    PreOk -- "是" --> Pick["选择一个未完成任务"]
    Pick --> HasItem{"还有任务吗？"}
    HasItem -- "否" --> NoWork["complete\n没有剩余任务"]

    HasItem -- "是" --> Context["生成 contract + prompt"]
    Context --> Agent{"配置了外部 agent 吗？"}
    Agent -- "否" --> PromptOnly["pending_agent\n只生成 prompt"]
    Agent -- "是" --> Exec["调用外部 agent"]
    Exec --> AgentOk{"执行成功吗？"}
    AgentOk -- "否" --> AgentFail["agent_failed"]
    AgentOk -- "是" --> Post

    PromptOnly --> Post["再次运行 init.sh\nbaseline post"]
    AgentFail --> Post
    Post --> PostOk{"通过吗？"}
    PostOk -- "否" --> BaselinePostFail["verification_failed\nbaseline_regressed"]

    PostOk -- "是" --> Verify["运行 work-item verifier"]
    Verify --> VerifyOk{"通过吗？"}
    VerifyOk -- "否" --> VerifierFail["verification_failed\nwork_item_verification_failed"]

    VerifyOk -- "是" --> Evaluate["运行 evaluator"]
    Evaluate --> EvalResult{"结果是什么？"}
    EvalResult -- "fail" --> EvalFail["evaluation_failed"]
    EvalResult -- "needs_review" --> NeedsReview["needs_review"]
    EvalResult -- "pass" --> CompletedFlag{"任务已标记 completed 吗？"}
    CompletedFlag -- "否" --> Incomplete["incomplete\nwork_item_status_incomplete"]
    CompletedFlag -- "是" --> Completed["completed"]

    classDef good fill:#143d2b,stroke:#2e8b57,color:#f3fff7;
    classDef bad fill:#4a1f24,stroke:#c45b66,color:#fff7f8;
    classDef neutral fill:#2b3340,stroke:#8093ad,color:#f7fbff;

    class Completed,NoWork good;
    class Dirty,BaselinePreFail,AgentFail,BaselinePostFail,VerifierFail,EvalFail bad;
    class PromptOnly,NeedsReview,Incomplete neutral;
```

不管最后是哪种结果，harness 都会把本轮结果写进 `claude-progress.txt` 和 `.agent_harness/session_outcomes/`；如果仓库里有改动，还会顺手做一次 git commit。

## 什么情况下它会判定“没完成”

下面这些情况都不算完成：

- 仓库本来就是脏的
- 基础检查失败
- 任务自己的验证命令失败
- evaluator 判断为 `fail`
- evaluator 判断为 `needs_review`
- 任务虽然验证过了，但 `feature_list.json` 没把它标成完成

## `status` 能看什么

`status` 会告诉你这些关键信息：

- 一共有多少任务
- 完成了多少
- 下一个要做哪个任务
- 最近一次基础检查是否通过
- 最近一次 session 的 QA 结果
- 最近的 git log
- 最近的 progress 记录

## 推荐你怎么用

如果你是第一次用，建议按这个顺序：

1. 先拿一个很小的测试仓库试一下
2. 先只跑 `init`
3. 再跑 `run`
4. 看目标仓库里多出来的文件
5. 看 `feature_list.json` 和 `claude-progress.txt`
6. 确认你理解它的节奏以后，再接外部 agent

## 高级用法：扩展点

这一段你可以先跳过。小白先不用看。

可选扩展通过环境变量加载 Python 类或零参工厂，格式固定为 `package.module:Symbol`：

```bash
export AGENT_HARNESS_PLANNER='my_ext.planner:MyPlanner'
export AGENT_HARNESS_CONTRACT_BUILDER='my_ext.contracts:build_contract_builder'
export AGENT_HARNESS_EVALUATOR='my_ext.evaluator:MyEvaluator'
```

它们分别做什么：

- `AGENT_HARNESS_PLANNER`
  - 在 `init` 时更智能地拆任务
- `AGENT_HARNESS_CONTRACT_BUILDER`
  - 在 `run` 时生成更清楚的本轮目标说明
- `AGENT_HARNESS_EVALUATOR`
  - 在验证完成后，再独立判断这轮到底算不算完成

如果这些扩展没配，或者配错了：

- harness 不会直接崩掉
- 会自动退回默认实现

## 安全限制

这个项目默认比较保守，主要是为了少误伤仓库：

- 写操作只允许发生在目标仓库里
- `init.sh` 和任务验证命令都会先过安全校验
- 破坏性 git 命令会被拦住
- 指向仓库外路径的命令会被拦住
- `.agent_harness/` 会自动加入 `.git/info/exclude`

## 测试命令

```bash
PYTHONPYCACHEPREFIX=/tmp/agent_harness_pyc python3 -m unittest discover -s tests -v
```

## 常见问题

### 为什么 `run` 跑了，但代码没变？

因为你没有配置 `AGENT_HARNESS_AGENT_COMMAND`。

### 为什么它要求仓库必须是干净的？

因为它想知道“这轮改动到底是谁造成的”。如果你本地先有一堆没提交的改动，它就没法安全判断。

### `feature_list.json` 还是老名字，为什么里面看起来像任务列表？

因为文件名为了兼容旧流程没改，但语义已经升级成结构化任务列表了。

### `passes` 和 `steps` 为什么还在？

也是为了兼容旧格式。新逻辑主要看：

- `status`
- `acceptance_criteria`
- `verification_commands`

## 兼容说明

仓库里还保留旧的 `AgentLoop`、checkpoint 和任务队列模块。

它们现在属于 legacy 兼容层，不是默认入口。正常使用时，优先走：

- `python3 main.py init`
- `python3 main.py run`
- `python3 main.py status`
