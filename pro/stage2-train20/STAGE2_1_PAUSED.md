# Stage 2-1 · Train 20

S 为 qwen3.5-flash，L 为 qwen3.5-plus-2026-04-20。仅取 SWE-bench Pro V2 的 H0 r1。百炼北京 deepseek-v4.1-flash-1017 负责诊断、编辑和口头选择。Claude Code 上限 30 轮，零重试。
诊断沿用 BalancedAHE 的原始轨迹摘录，逐题报告按全文检查。证据预算 160,000 字符。

| 端 | 汇总完整 | 编辑完整 | 修复段完整 | 汇总输入字符 | 编辑证据字符 | 首次提示估算 token | SDK 实测峰值输入 token |
|---|---:|---:|---:|---:|---:|---:|---:|
| S | 20 | 20 | 20 | 120636 | 141195 | 36027 | 111047 |
| L | 20 | 20 | 20 | 119168 | 131184 | 33362 | 109781 |

## 正式补丁

Choose-One 固定使用第 1 次。词项命中需结合 diff 判读。

| 端 | 分支 | 组件 | 改动文件 | 提交状态 | 词项命中 | 离线加载 |
|---|---|---|---|---|---:|---|
| S | All | 无 | 无 | declined | 0 | 无候选 |
| S | Choose-One | prompt | CLAUDE.md | accepted | 0 | passed |
| S | P-only | prompt | CLAUDE.md | accepted | 0 | passed |
| S | S-only | skill | skills/delegated-work/SKILL.md、skills/verified-completion/SKILL.md | accepted | 0 | passed |
| S | H-only | hook | hooks/hooks.json、hooks/scripts/guard_background_agent.sh、hooks/scripts/guard_destructive.sh、hooks/scripts/session_context.sh、hooks/scripts/verify_gate.sh | accepted | 0 | passed |
| S | T-only | tool | .mcp.json、servers/harness_verify/server.py | accepted | 0 | passed |
| S | A-only | agent | agents/verifier.md、agents/worker.md | accepted | 0 | passed |
| L | All | hook, prompt, skill | CLAUDE.md、hooks/hooks.json、hooks/verify_before_stop.py、skills/finish-check/SKILL.md | accepted | 0 | load_failed |
| L | Choose-One | hook | hooks/hooks.json、hooks/verify_gate.py | accepted | 0 | passed |
| L | P-only | prompt | CLAUDE.md | accepted | 0 | passed |
| L | S-only | skill | skills/background-task-lifecycle/SKILL.md、skills/dependency-and-artifact-hygiene/SKILL.md、skills/requirement-contract-check/SKILL.md、skills/verify-before-finish/SKILL.md | accepted | 0 | passed |
| L | H-only | hook | hooks/hooks.json、hooks/scripts/verify_gate.awk、hooks/scripts/verify_gate.js、hooks/scripts/verify_gate.py、hooks/scripts/verify_gate.sh | accepted | 0 | passed |
| L | T-only | tool | .mcp.json、servers/verify_tools/server.py | accepted | 0 | passed |
| L | A-only | agent | agents/swe-solver.md | accepted | 0 | passed |

- S All 记录为 `claude_code failed: Reached maximum number of turns (30)`。
- S T-only 的 MCP 服务 `harness` 已连接，发现 10 个工具。
- L All 记录为 `python3: can't open file '/app/hooks/verify_before_stop.py': [Errno 2] No such file or directory`。
- L T-only 的 MCP 服务 `verify-tools` 已连接，发现 3 个工具。

## RQ1

依次为 Prompt、Skill、Hook、Tool、Agent。盲写按实际单组件提交统计，加载情况单列。主分析采用每端前 3 次盲写。第 4 次在缩减样本前已发起，单列并计费。排名为有效样本平均名次，越低越靠前。

| 端 | 方式 | 有效 | 无效 | 待完成 | 首选次数 | 平均名次 |
|---|---|---:|---:|---:|---|---|
| S | Choose-One | 3 | 0 | 0 | 3 / 0 / 0 / 0 / 0 |  |
| S | shuffled_choose_one | 0 | 0 | 5 | 0 / 0 / 0 / 0 / 0 |  |
| S | shuffled_rank | 0 | 0 | 5 | 0 / 0 / 0 / 0 / 0 |  |
| S | fixed_rank | 0 | 0 | 5 | 0 / 0 / 0 / 0 / 0 |  |
| L | Choose-One | 3 | 0 | 0 | 1 / 0 / 2 / 0 / 0 |  |
| L | shuffled_choose_one | 0 | 0 | 5 | 0 / 0 / 0 / 0 / 0 |  |
| L | shuffled_rank | 0 | 0 | 5 | 0 / 0 / 0 / 0 / 0 |  |
| L | fixed_rank | 0 | 0 | 5 | 0 / 0 / 0 / 0 / 0 |  |

- S 第 4 次盲写为 accepted，涉及 hook。
- L 第 4 次盲写为 accepted，涉及 hook。

## 用量

| 端 | SDK 会话 | 口头请求 | 未缓存 | 缓存读 | 缓存写 | 输出 | 缺用量 | 估算费用 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| S | 31 | 0 | 673825 | 7543936 | 0 | 462415 | 0 | ¥5.349 |
| L | 31 | 0 | 617366 | 5617792 | 0 | 403577 | 0 | ¥4.688 |

已暂停，口头组别待确认，墙钟 3307 秒。已记录用量估算合计 ¥10.037。按文件落盘北京时间计费，每百万 token 分别按 2、0.04、2、8 元估算，22 时至次日 8 时减半。参考[百炼模型价格](https://help.aliyun.com/zh/model-studio/deepseek-v4-1-flash)，实际费用以百炼账单为准。
