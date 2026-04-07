# 试用说明

文档定位：历史试用说明，保留最初的落地路径和演进背景。
当前建议：日常使用优先看 [README.md](/Users/swarteachou/Desktop/wuxian/agent_harness/README.md)，需要看模块职责再看 [ARCHITECTURE.md](/Users/swarteachou/Desktop/wuxian/agent_harness/ARCHITECTURE.md)。
版本阶段：基于 Anthropic 第一代 long-running harness 思路的试用文档，仍可参考，但术语已从“feature”逐步升级为“work item”。

这份说明面向“先把 harness 跑起来，再接 Claude Code 做一轮真实开发”的最小试用路径。

适用前提：

- 你已经安装 Python 3
- 你准备拿一个本地仓库做试验
- 你准备使用 Claude Code CLI

参考文档：

- [Anthropic: Effective harnesses for long-running agents](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents)
- [Claude Code CLI reference](https://docs.claude.com/en/docs/claude-code/cli-usage)
- [Claude Code headless mode](https://docs.claude.com/en/docs/claude-code/headless)

## 1. 安装和确认环境

先确认 Claude Code CLI 可用：

```bash
claude --version
```

再确认当前项目 CLI 可用：

```bash
cd /Users/swarteachou/Desktop/wuxian/agent_harness
python3 main.py -h
```

如果这里能看到 `init`、`run`、`status` 三个子命令，就说明本项目本身已经可以试用。

## 2. 准备一个测试仓库

建议先拿一个很小的本地仓库测试，不要直接上正在开发的主项目。

示例：

```bash
mkdir -p /tmp/agent-harness-demo
cd /tmp/agent-harness-demo
git init
printf '# Demo Repo\n' > README.md
git add README.md
git commit -m "init"
```

再准备一个目标说明文件：

```bash
cat > /tmp/agent-goal.md <<'EOF'
# 目标

- 做一个极简命令行待办事项工具
- 支持新增待办
- 支持列出待办
- 支持标记完成
EOF
```

## 3. 初始化 harness

回到本项目目录，执行：

```bash
cd /Users/swarteachou/Desktop/wuxian/agent_harness
python3 main.py init \
  --repo-path /tmp/agent-harness-demo \
  --goal-file /tmp/agent-goal.md
```

初始化后，目标仓库里会出现这些文件：

```text
/tmp/agent-harness-demo/
├── .agent_harness/
│   ├── logs/
│   └── session_prompts/
├── project_spec.md
├── feature_list.json
├── claude-progress.txt
├── init.sh
└── README.md
```

这里的职责是：

- `project_spec.md`：原始目标
- `feature_list.json`：当前完成度唯一事实源
- `claude-progress.txt`：每轮 session 的交接记录
- `init.sh`：每轮开始前的基线检查入口

## 4. 先不接 Claude Code，跑一轮空 session

这一步是为了确认 harness 自己工作正常。

```bash
cd /Users/swarteachou/Desktop/wuxian/agent_harness
python3 main.py run --repo-path /tmp/agent-harness-demo --max-sessions 1
```

在未配置 `AGENT_HARNESS_AGENT_COMMAND` 的情况下，行为是：

- 读取仓库里的 harness 文件
- 执行 `init.sh`
- 选择一个尚未完成的 feature
- 生成一份 session prompt
- 记录进度并提交一次 harness 记录

但它不会真的修改业务代码。

你可以检查：

```bash
python3 main.py status --repo-path /tmp/agent-harness-demo
ls -la /tmp/agent-harness-demo/.agent_harness/session_prompts
cat /tmp/agent-harness-demo/claude-progress.txt
```

如果这一步没问题，说明仓库工件、状态恢复和 session 交接机制已经通了。

## 5. 接入 Claude Code

这个项目读取的是环境变量 `AGENT_HARNESS_AGENT_COMMAND`。

注意：

- 这里不是 shell 字符串执行
- 不能直接写 `$(cat {prompt_path})`
- 最稳妥的方式是用一个包装脚本读取 prompt 文件，再调用 Claude Code

项目里已经提供了一个最小包装脚本：

- [scripts/run_claude_code_headless.sh](/Users/swarteachou/Desktop/wuxian/agent_harness/scripts/run_claude_code_headless.sh)

先给它执行权限：

```bash
chmod +x /Users/swarteachou/Desktop/wuxian/agent_harness/scripts/run_claude_code_headless.sh
```

然后设置环境变量：

```bash
export AGENT_HARNESS_AGENT_COMMAND="/Users/swarteachou/Desktop/wuxian/agent_harness/scripts/run_claude_code_headless.sh {prompt_path}"
```

这个脚本会：

- 读取本轮生成的 prompt 文件
- 用 Claude Code headless 模式执行
- 默认使用 `claude -p`
- 默认启用 `--permission-mode acceptEdits`

## 6. 运行一轮真实 session

```bash
cd /Users/swarteachou/Desktop/wuxian/agent_harness
python3 main.py run --repo-path /tmp/agent-harness-demo --max-sessions 1
```

成功时，你应该看到：

- 本轮 session 选中了一个 feature
- Claude Code 根据 prompt 改动了目标仓库
- `init.sh` 再次执行通过
- `claude-progress.txt` 追加了新记录
- 仓库产生了新的 git commit

然后用下面的命令看结果：

```bash
python3 main.py status --repo-path /tmp/agent-harness-demo
cd /tmp/agent-harness-demo
git log --oneline -5
git status --short
cat feature_list.json
```

理想状态：

- `git status --short` 为空
- 至少有一个 feature 被标记为 `passes: true`
- `claude-progress.txt` 中有本轮摘要

## 7. 多跑几轮

```bash
cd /Users/swarteachou/Desktop/wuxian/agent_harness
python3 main.py run --repo-path /tmp/agent-harness-demo --max-sessions 3
```

每一轮都会重复同样的流程：

1. 读取 `claude-progress.txt`
2. 读取 `feature_list.json`
3. 查看最近 git log
4. 执行 `init.sh`
5. 选一个未完成 feature
6. 实现并验证
7. 记录并提交

这就是文章里“跨多轮 context window 接力”的最小落地形态。

## 8. 推荐试用顺序

建议按下面顺序试：

1. 先在一个临时小仓库上跑通 `init`
2. 不接 Claude Code，先跑一次 `run`
3. 检查生成的 prompt 和 progress 是否符合你的预期
4. 再接 Claude Code headless
5. 先只跑 1 个 session
6. 确认 git 提交、feature 标记、基线校验都正常后，再加大 `--max-sessions`

## 9. 常见问题

### `run` 只生成 prompt，不改代码

通常是因为没有设置 `AGENT_HARNESS_AGENT_COMMAND`。

先检查：

```bash
echo "$AGENT_HARNESS_AGENT_COMMAND"
```

### Claude Code 执行失败

先单独验证 CLI：

```bash
claude -p "Read the current repo and summarize it briefly."
```

如果这里都失败，先修 Claude Code 本身的登录、权限或版本问题。

### `init.sh` 一开始就失败

这说明仓库基线检查没过。当前 harness 会先把 session 标成 `blocked`，不会继续做新 feature。

先检查：

```bash
cd /tmp/agent-harness-demo
cat init.sh
bash init.sh
```

### feature 没被标成通过

这是预期保护机制。只有在本轮实现后，验证通过并且 agent 明确更新了 `feature_list.json`，该 feature 才应该变成 `passes: true`。

## 10. 当前版本的边界

目前这版更偏“Anthropic 文中的最小仓库 harness”，还不是完整产品：

- `feature_list.json` 还是启发式生成，不是模型生成
- `verifier` 还没有拆成独立 agent
- `init.sh` 目前是本地仓库的基础 smoke test 入口，不是通用环境编排器
- Claude Code 的调用目前通过外部包装脚本接入，不是内建 SDK 集成

但作为试用和验证主流程，已经够用了。
