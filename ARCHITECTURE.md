# Architecture

文档定位：开发者架构说明。
当前建议：这是理解模块职责和扩展点的主文档；日常使用入口仍以 [README.md](/Users/swarteachou/Desktop/wuxian/agent_harness/README.md) 为准。
版本阶段：单仓库软件开发闭环 harness，兼容 Anthropic 第一代 long-running harness 工件模型，并为下一阶段 planner / evaluator 预留接口。

## 主链路

固定流程：

1. 初始化或读取仓库工件
2. 检查 git worktree 是否干净
3. 跑仓库级 baseline smoke test
4. 选择一个未完成工作单元
5. 生成 session contract + session prompt
6. 调用外部 agent，或只生成 prompt
7. 再跑 baseline，并执行工作单元 verifier
8. 运行独立 evaluator，决定该工作单元是否允许完成
9. 写 progress、结构化 outcome，并提交 git

## 模块职责

- [main.py](/Users/swarteachou/Desktop/wuxian/agent_harness/main.py)
  - 顶层脚本包装器，只负责把命令转发到打包后的 CLI
- [core/cli.py](/Users/swarteachou/Desktop/wuxian/agent_harness/core/cli.py)
  - CLI 参数解析和输出渲染
- [core/repo_harness.py](/Users/swarteachou/Desktop/wuxian/agent_harness/core/repo_harness.py)
  - 主编排层，只负责 session 流程控制
- [core/repo_artifacts.py](/Users/swarteachou/Desktop/wuxian/agent_harness/core/repo_artifacts.py)
  - 仓库内工件和工作单元持久化
- [core/verifier.py](/Users/swarteachou/Desktop/wuxian/agent_harness/core/verifier.py)
  - baseline 脚本生成、baseline 运行、工作单元 verifier 运行
- [core/git_ops.py](/Users/swarteachou/Desktop/wuxian/agent_harness/core/git_ops.py)
  - git identity、exclude、dirty check、commit、git log
- [core/agent_command.py](/Users/swarteachou/Desktop/wuxian/agent_harness/core/agent_command.py)
  - 外部 agent command 的格式化和调用
- [core/session_prompt.py](/Users/swarteachou/Desktop/wuxian/agent_harness/core/session_prompt.py)
  - session prompt 构建
- [core/extensions.py](/Users/swarteachou/Desktop/wuxian/agent_harness/core/extensions.py)
  - planner / evaluator / contract 的稳定接口、默认实现、环境变量加载

## 状态文件

### `feature_list.json`

文件名保持不变，但语义升级为工作单元列表。每项当前字段：

- `id`
- `priority`
- `title`
- `description`
- `acceptance_criteria`
- `verification_commands`
- `status`
- `notes`
- `last_updated`

兼容字段：

- `passes`
- `steps`

兼容规则：

- 读取旧格式时，`passes=true` 会映射为 `status=completed`
- 写回时，同时保留新字段和兼容字段

### `init.sh`

仓库级 baseline 入口，负责在每轮 session 前后做仓库级 smoke test。

### `claude-progress.txt`

人可读交接记录。目标不是取代结构化状态，而是补充“改了什么、怎么验的、下一步是什么”，并固定写出 QA summary。

### `.agent_harness/session_outcomes/*.json`

每轮 session 的结构化结果，包含：

- session status
- evaluator result
- qa failure stage
- 分层 QA results

## 扩展点

当前不默认启用复杂多 agent，但代码里支持通过环境变量加载可选扩展：

- `Planner`
  - 用于把原始目标说明拆成更高质量工作单元；默认实现为 no-op，回退到内置启发式 catalog
- `Evaluator`
  - 用于独立验收工作单元；默认实现为本地 pass-through evaluator
- `ContractBuilder`
  - 用于在 session 开始前产出更明确的验收契约；默认实现为 deterministic contract builder

支持的环境变量：

- `AGENT_HARNESS_PLANNER`
- `AGENT_HARNESS_CONTRACT_BUILDER`
- `AGENT_HARNESS_EVALUATOR`

值格式固定为 `package.module:Symbol`。`Symbol` 可以是类或零参工厂。加载失败、实例化失败或返回非法值时，只记录 warning 并自动回退到默认实现。
