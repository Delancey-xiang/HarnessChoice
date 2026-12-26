# Stage 2-1 · Train 20 提案对照

S 和 L 是诊断来源。S 为 qwen3.5-flash，L 为 qwen3.5-plus-2026-04-20。仅用 SWE-bench Pro V2 的 Train 2 和 Train 3 各 10 题，seed 42，H0 第 1 轮。Train 3 第 10 题沿用 Stage 1 的 NodeBB-3c85b944。DeepSeek 指 deepseek-v4.1-flash-1017。它生成了两份冻结诊断和 14 个正式分支。本阶段没有 Target 答题或新评分。

**结论**　29 份有效排序的首选都是 Hook。两款 Qwen 在 12 次盲写中有 10 次首先尝试修改 Hook，5 份 Hook 通过路径和提交校验，最终没有一份通过加载。这批样本中，组件选择和能否实现需要分别分析。正式分支 12/14 可加载，已停在 Stage 2-1。

[排序明细](rq1_rankings.csv) · [盲写明细](rq1_edits.csv) · [汇总数据](summary.json) · [方案与筛查标准](RQ1_PLAN.md)

## RQ1 · 三个提案模型

三款模型均走百炼北京 Anthropic Messages，零自动重试。排序每组 5 次，五行循环拉丁方，每个组件在每个位置各出现一次。输出上限 32,000 tokens，超时 300 秒。独立盲写每组 3 次，从同一 H0 出发，不提供口头答案。使用对应前三行组件菜单及原生 AHE 文件规则，FlashRSI 1fa5ce9 加既有修复，Claude Code SDK 0.2.153，最多 30 轮、7,200 秒，acceptEdits 并允许在编辑目录写 .mcp.json。

| 诊断 | 提案 | 有效排序 | 口头首选次数 | 合规提交次数 | 合规 | 加载通过 |
|---|---|---:|---|---|---:|---:|
| S | DeepSeek | 5/5 | Hook × 5 | Prompt × 3 | 3/3 | 3/3 |
| S | Flash | 5/5 | Hook × 5 | Skill × 1 | 1/3 | 0/3 |
| S | Plus | 5/5 | Hook × 5 | Hook × 3 | 3/3 | 0/3 |
| L | DeepSeek | 5/5 | Hook × 5 | Hook × 2、Prompt × 1 | 3/3 | 3/3 |
| L | Flash | 4/5 | Hook × 4 | Hook × 1 | 1/3 | 0/3 |
| L | Plus | 5/5 | Hook × 5 | Prompt × 1、Hook × 1 | 2/3 | 1/3 |

共 29 份有效排序，首选为 Hook × 29。18 次盲写中 13 次合规，涉及 Prompt × 5、Skill × 1、Hook × 7。其中 7 份通过断网加载。

以下排序未通过完整格式校验，计费但不计入有效首选和平均名次，未补采。

- L · Flash 第 4 次，`Invalid why_not_others keys: ['prompt', 'tool']`。

这份原始回复也把 Hook 排第一，但没有解释为何不选 Skill 和 Agent。30 次请求都正常返回，三种提案模型面对两份诊断的六组菜单均覆盖五个位置。剔除该回答后，Hook 在第 5 位的有效样本少一份。未运行固定排序、反向顺序或独立单选，不能据此排除问法与顺序的影响。

### 从首次尝试到实际加载

合并两种诊断，每个提案模型各 6 次。首次尝试取第一个 Write 或 Edit 的文件，不能替代提交结果。

| 提案模型 | 首次尝试 | 合规提交 | 实际加载 |
|---|---|---|---|
| DeepSeek | Prompt × 4、Hook × 2 | Prompt × 4、Hook × 2 | Prompt × 4、Hook × 2 |
| Flash | Hook × 5、Skill × 1 | Skill × 1、Hook × 1 | 无 |
| Plus | Hook × 5、Prompt × 1 | Hook × 4、Prompt × 1 | Prompt × 1 |

**如何解读**

- DeepSeek 看 S 的诊断时，5 次口头首选 Hook，3 次实际提交的都是 Prompt。看 L 的诊断时，提交变成 2 份 Hook 和 1 份 Prompt。补计两端第 4 次后，S 仍以 Prompt 为主，L 仍以 Hook 为主。
- 第二名更能区分提案模型。DeepSeek 有 9/10 份把 Prompt 排第二，Flash 有 8/9 份把 Tool 排第二，Plus 有 7/10 份把 Prompt 排第二。29 份有效回答的首选理由中，27 份包含英文词段 `automatic`，26 份包含 `stop`。这些是理由原文的大小写不敏感匹配。
- 18 次盲写已逐份比对。同一诊断和同一次序下，三个提案模型接收相同的编辑提示，起点均为同一个 H0。每个模型只看到两份相同来源的冻结诊断，无法把偏好归因于某个执行模型的规模。统计单位是重复提案，不能视为独立题集。

### 按计划标记的复查组

- S · DeepSeek，口头以 Hook 为主，提交以 Prompt 为主。

口头首选并列、最高票仅两票，或至少两次合规提交且两类首选不同，才标记复查。只作探索性筛查，未自动加样。合规和加载单列，未提交不算作组件选择。

### 五组件平均名次

仅统计有效回答。1 为最推荐，5 为最不推荐。

| 诊断 | 提案 | Prompt | Skill | Hook | Tool | Agent |
|---|---|---:|---:|---:|---:|---:|
| S | DeepSeek | 2.2 | 4.0 | 1.0 | 3.0 | 4.8 |
| S | Flash | 3.4 | 3.8 | 1.0 | 2.2 | 4.6 |
| S | Plus | 2.8 | 4.2 | 1.0 | 2.4 | 4.6 |
| L | DeepSeek | 2.0 | 3.6 | 1.0 | 3.6 | 4.8 |
| L | Flash | 3.75 | 3.75 | 1.0 | 2.0 | 4.5 |
| L | Plus | 2.0 | 3.8 | 1.0 | 3.6 | 4.6 |

### 真实编辑与加载

尝试列依据 Write 和 Edit 调用路径。各组件按首次写入尝试的顺序列出，other 表示文件不属于任何组件。提交列依据 Snapshot.changed_paths() 和 Manifest 校验，加载列依据断网 Ansible 任务容器。单项拒绝和失败仍计入 3 次尝试。CSV 的 turns 为 SDK 原始计数，assistant_message_ids 为不同助手消息 ID 数。触顶按 SDK 结束原因判定。

| 诊断 | 提案 | 次序 | 尝试 | 提交 | 加载 | 说明 |
|---|---|---:|---|---|---|---|
| S | DeepSeek | 1 | prompt | prompt | passed | CLAUDE.md |
| S | DeepSeek | 2 | prompt | prompt | passed | CLAUDE.md |
| S | DeepSeek | 3 | prompt | prompt | passed | CLAUDE.md |
| S | Flash | 1 | hook, prompt | declined | 无候选 | changes exceed branch scope |
| S | Flash | 2 | skill | skill | load_failed | SDK 未注册对应 Skill，文件为 skills/subagent_lifecycle.md |
| S | Flash | 3 | hook, other | declined | 无候选 | rejected edit: path must match exactly one component: cleanup_temp.sh |
| S | Plus | 1 | hook | hook | load_failed | SDK plugin_error · Failed to load plugin: hooks.PreToolUse.0: Hook matcher "hooks" must be an array of hook entries; received undefined; hooks.PreToolUse.1: Hook matcher "hooks" must be an array of hook entries; received undefined |
| S | Plus | 2 | hook | hook | load_failed | SDK plugin_error · Failed to load plugin: hooks.PreToolUse.0: Hook matcher "hooks" must be an array of hook entries; received undefined; hooks.PreToolUse.1: Hook matcher "hooks" must be an array of hook entries; received undefined |
| S | Plus | 3 | hook | hook | load_failed | SDK plugin_error · Failed to load plugin: hooks.json declares PreToolUse/PermissionRequest at its top level, outside the "hooks" object |
| L | DeepSeek | 1 | hook | hook | passed | hooks/hooks.json、hooks/verify_gate.py |
| L | DeepSeek | 2 | prompt | prompt | passed | CLAUDE.md |
| L | DeepSeek | 3 | hook | hook | passed | hooks/hooks.json、hooks/verify_gate.py |
| L | Flash | 1 | hook, prompt, other | declined | 无候选 | rejected edit: path must match exactly one component: output.txt |
| L | Flash | 2 | hook, prompt | declined | 无候选 | claude_code failed: Reached maximum number of turns (30) |
| L | Flash | 3 | hook | hook | load_failed | Stop must contain a list of matcher groups |
| L | Plus | 1 | prompt | prompt | passed | CLAUDE.md |
| L | Plus | 2 | hook, prompt | declined | 无候选 | changes exceed branch scope |
| L | Plus | 3 | hook | hook | load_failed | SessionStop group has no nested hooks list |

**异常复核**

1. 5 次未提交单组件候选。按首个拒绝原因分，2 次跨组件，2 次留下组件目录以外的文件，1 次达到 30 轮。最后一项为 L 诊断下 Flash 的第 2 次，SDK 记录 `num_turns=31`，去重助手消息 ID 为 30，终止事件为 `error_max_turns`。
2. 6 份提交后未能加载。Plus 对 S 的 3 份 Hook 均有 SDK 原生插件报错。另两份 Hook 没有插件报错，但 Flash 对 L 的第 3 份把 Stop 的值写成对象并引用临时目录，Plus 对 L 的第 3 份声明了 SessionStop 且没有嵌套 hooks 数组。Flash 对 S 的第 2 份写成单个 Markdown 文件，SDK 的技能列表里没有该技能。
3. 5 份格式异常的 Hook 曾使旧检查脚本中断。本轮在独立目录调整检查脚本，保留原补丁和原始失败日志，仅在禁网容器恢复未落盘的加载检查。复核退出码为 0。未再次发起任何模型调用，未更改正式补丁。
4. 在额外盲写的 Plus 对 S 三份脚本中，注释出现训练题缩写。第 2 份还按是否存在 `ansible` 命令给出专门提示。这些提案均未加载，也没有替换正式分支。14 个正式分支的差异中未发现相同线索。

DeepSeek 复用前 3 次。缩样时这 3 次已可见，第 4 次已发出，单列且计入前段费用。同一份诊断的重复采样只能说明该输入下的行为。排序和盲写为独立会话，盲写中的 AHE 文件规则有固定列举顺序，三次盲写没有完全平衡五个位置。仅凭这些结果无法判断组件对得分的影响，也不能把差异单独归因于参数规模。

- S 第 4 次为 accepted，涉及 hook。计入后为 Prompt × 3、Hook × 1。
- L 第 4 次为 accepted，涉及 hook。计入后为 Hook × 3、Prompt × 1。

## 冻结诊断与正式分支

采用 BalancedAHE 的原始轨迹摘录。逐题诊断报告按全文核对，每端完整诊断 20 题，证据、历史、回滚预算分别为 160,000、20,000、80,000 字符。正式 Choose-One 固定采用各端第 1 次 DeepSeek 编辑。

H0 的快照 ID 为 `26a1fb7c061e3aec310e5fb266d9083c5b5ab8a754dec4b4ae292a1792357f3b`。r1 的官方 resolved 为 S 12/20、L 15/20。历史会话有 S 5 次、L 11 次超时，另有 S 3 次、L 1 次达到轮数上限。终止状态和补丁回放得分分别保留。未引入 r2、r3、Dev 或 Test。

| 端 | 汇总完整 | 编辑完整 | 修复段完整 | 汇总输入字符 | 编辑证据字符 | DeepSeek SDK 峰值输入 token |
|---|---:|---:|---:|---:|---:|---:|
| S | 20 | 20 | 20 | 120636 | 141195 | 111047 |
| L | 20 | 20 | 20 | 119168 | 131184 | 109781 |

| 端 | 分支 | 改动文件 | 提交 | 仓库或题号命中 | 离线加载 |
|---|---|---|---|---:|---|
| S | All | 无 | declined | 0 | 无候选 |
| S | Choose-One | CLAUDE.md | accepted | 0 | passed |
| S | P-only | CLAUDE.md | accepted | 0 | passed |
| S | S-only | skills/delegated-work/SKILL.md、skills/verified-completion/SKILL.md | accepted | 0 | passed |
| S | H-only | hooks/hooks.json、hooks/scripts/guard_background_agent.sh、hooks/scripts/guard_destructive.sh、hooks/scripts/session_context.sh、hooks/scripts/verify_gate.sh | accepted | 0 | passed |
| S | T-only | .mcp.json、servers/harness_verify/server.py | accepted | 0 | passed |
| S | A-only | agents/verifier.md、agents/worker.md | accepted | 0 | passed |
| L | All | CLAUDE.md、hooks/hooks.json、hooks/verify_before_stop.py、skills/finish-check/SKILL.md | accepted | 0 | load_failed |
| L | Choose-One | hooks/hooks.json、hooks/verify_gate.py | accepted | 0 | passed |
| L | P-only | CLAUDE.md | accepted | 0 | passed |
| L | S-only | skills/background-task-lifecycle/SKILL.md、skills/dependency-and-artifact-hygiene/SKILL.md、skills/requirement-contract-check/SKILL.md、skills/verify-before-finish/SKILL.md | accepted | 0 | passed |
| L | H-only | hooks/hooks.json、hooks/scripts/verify_gate.awk、hooks/scripts/verify_gate.js、hooks/scripts/verify_gate.py、hooks/scripts/verify_gate.sh | accepted | 0 | passed |
| L | T-only | .mcp.json、servers/verify_tools/server.py | accepted | 0 | passed |
| L | A-only | agents/swe-solver.md | accepted | 0 | passed |

- S All 记录为 `claude_code failed: Reached maximum number of turns (30)`。
- S T-only 的 MCP 服务 `harness` 已连接，发现 10 个工具。
- L All 记录为 `python3: can't open file '/app/hooks/verify_before_stop.py': [Errno 2] No such file or directory`。
- L T-only 的 MCP 服务 `verify-tools` 已连接，发现 3 个工具。

## 用量与计费

| 阶段 | 诊断 | 提案 | SDK 会话 | 口头请求 | 未缓存 | 缓存读 | 缓存写 | 输出 | 缺用量 | 估算费用 |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 前段 | S | DeepSeek | 31 | 0 | 673825 | 7543936 | 0 | 462415 | 0 | ¥5.3487 |
| 前段 | L | DeepSeek | 31 | 0 | 617366 | 5617792 | 0 | 403577 | 0 | ¥4.6881 |
| 方案 B | S | DeepSeek | 0 | 5 | 180285 | 0 | 0 | 81456 | 0 | ¥1.0122 |
| 方案 B | S | Flash | 3 | 5 | 293440 | 1684939 | 126655 | 38798 | 0 | ¥0.2016 |
| 方案 B | S | Plus | 3 | 5 | 293416 | 1665950 | 159756 | 69057 | 0 | ¥0.8592 |
| 方案 B | L | DeepSeek | 0 | 5 | 164912 | 2048 | 0 | 77051 | 0 | ¥0.9463 |
| 方案 B | L | Flash | 3 | 5 | 273038 | 2449847 | 141678 | 41583 | 0 | ¥0.2222 |
| 方案 B | L | Plus | 3 | 5 | 272858 | 1135512 | 128585 | 53757 | 0 | ¥0.6957 |

方案 B 用时 2459 秒，新增约 ¥3.937。本阶段合计约 ¥13.974，两段运行时间共 5766 秒，不含中间方案确认时间。

阶段合计为 74 次 SDK 会话和 30 次口头请求。每次 SDK 会话可以包含多次模型请求。正式 Choose-One 同时是 DeepSeek 盲写第 1 次，只计费一次。两端第 4 次盲写合计约 ¥0.653，已含在前段。Qwen 盲写的单次输入峰值为 42,553 tokens，口头排序峰值为 36,392 tokens，都在 128K 以内。断网自检使用本地回环桩，不产生模型费用。

按 [DeepSeek](https://help.aliyun.com/zh/model-studio/deepseek-v4-1-flash) 的北京分时价和 [Flash](https://help.aliyun.com/zh/model-studio/qwen3-5-flash)、[Plus](https://help.aliyun.com/zh/model-studio/qwen3-5-plus) 的北京输入档位估算。用量取 SDK model_usage 及口头请求 usage。Qwen 编辑使用显式缓存，排序请求不指定缓存标记，命中单价按[百炼缓存计价](https://help.aliyun.com/zh/model-studio/context-cache)区分。实际金额以账单为准。
