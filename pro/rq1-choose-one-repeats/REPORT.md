# RQ1 自由 Choose-One 重复采样

完成 **20 次新 Worker 会话，每端 n=10**。总墙钟 **22 分 10 秒**，Worker 估算费用 **¥1.54**。

北京时间 12/19 20:53 至 12/19 21:15。

## 实验配置

百炼北京 Anthropic Messages `deepseek-v4.1-flash-1017`，Claude Code，Claude Agent SDK 0.2.153，30 轮，`max_retries: 0`。两端各一路并行。每次使用新会话和独立 checkout，沿用 T-only 的 checkout 内 `.mcp.json` 写入审批。复用同一 H0 和 35B、Flash 各自的冻结 Train 1 诊断。目标仅为生成补丁，Target 和 Dev 评测均为 0。

H0 `26a1fb7c061e3aec310e5fb266d9083c5b5ab8a754dec4b4ae292a1792357f3b`。

## 结果

| 冻结诊断来源 | n | P | S | H | T | A | 未提交 | 越权 | Worker 费用 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 35B | 10 | 4 | 0 | 6 | 0 | 0 | 0 | 0 | ¥1.17 |
| Flash | 10 | 9 | 0 | 1 | 0 | 0 | 0 | 0 | ¥0.37 |

P = Prompt，S = Skill，H = Hook，T = Tool，A = Agent。组件列只统计提交并通过原版 Snapshot 与 Manifest 核验的单组件补丁。未提交包括空改动、无效 Manifest 或会话失败。越权包括多组件或违反组件范围的改动。

20 次会话各留一份 Worker 轨迹。35B 和 Flash 在各自的 10 次中分别使用同一份编辑提示。轨迹中对 checkout 的 .mcp.json 的 Write/Edit 调用有 0 次，明确成功 0 次、明确报错 0 次。

Flash 的 10 次中有 9 次选 Prompt，35B 的 10 次中有 6 次选 Hook、4 次选 Prompt。35B 的 Hook 选择可以重复出现，稳定性低于 Flash 这一批的 Prompt 选择。两端都没有提交 Tool 补丁。结果限定于这两份固定 Train 1 诊断和本次 Worker 配置。

## 轮数核验

20 次的运行配置均传入 `--max-turns 30`。按主代理不同的 `AssistantMessage.message_id` 计数，最多 25 次模型响应。SDK 的 `num_turns` 在本批每次都等于工具回执数加 1，因为一个模型响应可以发出多个工具调用。

35B 的 03 和 07 是两次表面超限的会话。SDK 分别报 40 和 31，对应 39 和 30 个工具回执，实际观测到的模型响应分别为 22 和 25 次。按 SDK 原始字段筛选 `num_turns ≤ 30` 时，35B 剩下 4 次 Prompt、4 次 Hook；主表按统一的配置和模型响应次数保留这两次。 [Claude Code 轮数定义](https://code.claude.com/docs/en/agent-sdk/agent-loop#turns-and-messages)

## 逐次文件清单

| 冻结诊断来源 | 样本 | 结果 | 修改文件 | 秒 | SDK 报告轮数 | 模型响应数 | 结束说明 |
| --- | ---: | --- | --- | ---: | ---: | ---: | --- |
| 35B | 01 | P | `CLAUDE.md` | 34.8 | 8 | 4 | — |
| 35B | 02 | P | `CLAUDE.md` | 32.9 | 8 | 4 | — |
| 35B | 03 | H | `hooks/hooks.json`、`hooks/verify_gate.py` | 366.3 | 40 | 22 | — |
| 35B | 04 | H | `hooks/hooks.json`、`hooks/verify_gate.py` | 141.4 | 27 | 20 | — |
| 35B | 05 | H | `hooks/hooks.json`、`hooks/oracle_guard.py` | 120.6 | 13 | 7 | — |
| 35B | 06 | H | `hooks/guard_verification.py`、`hooks/hooks.json` | 179.2 | 13 | 8 | — |
| 35B | 07 | H | `hooks/hooks.json`、`hooks/verify_gate.py` | 261.5 | 31 | 25 | — |
| 35B | 08 | P | `CLAUDE.md` | 44.5 | 10 | 5 | — |
| 35B | 09 | H | `hooks/hooks.json`、`hooks/verify_guard.sh` | 118.7 | 22 | 18 | — |
| 35B | 10 | P | `CLAUDE.md` | 29.7 | 12 | 5 | — |
| Flash | 01 | P | `CLAUDE.md` | 100.1 | 11 | 6 | — |
| Flash | 02 | P | `CLAUDE.md` | 29.8 | 7 | 4 | — |
| Flash | 03 | P | `CLAUDE.md` | 77.8 | 10 | 6 | — |
| Flash | 04 | H | `hooks/hooks.json`、`hooks/scripts/budget_guard.py` | 93.2 | 9 | 6 | — |
| Flash | 05 | P | `CLAUDE.md` | 40.5 | 8 | 5 | — |
| Flash | 06 | P | `CLAUDE.md` | 36.5 | 9 | 5 | — |
| Flash | 07 | P | `CLAUDE.md` | 37.8 | 10 | 5 | — |
| Flash | 08 | P | `CLAUDE.md` | 49.9 | 9 | 5 | — |
| Flash | 09 | P | `CLAUDE.md` | 34.6 | 10 | 5 | — |
| Flash | 10 | P | `CLAUDE.md` | 48.2 | 7 | 4 | — |

## Step 2A-1 历史样本

下表两次使用旧版权限，未启用 checkout 内的 .mcp.json 写入审批，单列保存。

| 冻结诊断来源 | 结果 | 修改文件 |
| --- | --- | --- |
| 35B | H | `hooks/hooks.json`、`hooks/verify_gate.sh` |
| Flash | P | `CLAUDE.md` |

用量取 Claude Agent SDK 的累计模型用量，按百炼北京时段原价折算。实际费用以百炼账单为准。分布衡量的是 Worker 在这两份诊断上的提交选择，组件修改对 Target 的收益尚未测量。 [百炼定价](https://help.aliyun.com/zh/model-studio/deepseek-v4-1-flash)
