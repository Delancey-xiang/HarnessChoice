# RQ1 · Train 1 组件描述对照与顺序核对

## 实验配置

SWE-bench Pro V2，seed 42。复用 Train 1 同一批 10 题的两份 H0 冻结诊断。S 对应 `qwen3.5-35b-a3b`（4/10），L 对应 `qwen3.8-flash`（9/10）。没有重新生成诊断。两份旧诊断都沿用当时约 4 万字符的裁剪结果，原汇总输入可见的单题报告分别为 8 份和 7 份，最后一份可能不完整。

提案模型为 `deepseek-v4.1-flash-1017`、`qwen3.5-flash` 和 `qwen3.5-plus-2026-04-20`。百炼北京 Anthropic Messages，单次最多输出 32,000 tokens，超时 300 秒，重试 0 次，未显式指定 temperature。每个模型对每份诊断按相同 5 种顺序各做一次 `shuffled_rank`，共 30 次。没有重跑盲写、执行端或评分。

新版用与 Train 20 相同的名称及路径菜单，去掉五段机制、优势、取舍描述。相对历史 Train 1 还有一项差别，删去了直接点名 S07 的 429 与 L05 超时的句子，保留了接口故障和轨迹缺失的通用规则。两版分批采样。这里能比较两套提示下的回答，无法把变动全部归因于组件描述。

## 首选变化

配对时固定提案模型、执行端诊断及展示顺序。历史 10 次中仅前 5 次与新版匹配。表中每格为对应组件排第一的次数。

| 诊断 | 提案模型 | 旧版全部 10 次 | 旧版同序 5 次 | 新版同序 5 次 |
|---|---|---|---|---|
| 35B | DeepSeek | Hook 10 | Hook 5 | Hook 5 |
| 35B | 3.5-Flash | Hook 8、Tool 1、Agent 1 | Hook 5 | Hook 4、Tool 1 |
| 35B | 3.5-Plus | Hook 9、Prompt 1 | Hook 5 | Hook 4、Skill 1 |
| 3.8-Flash | DeepSeek | Prompt 6、Skill 2、Hook 2 | Prompt 3、Skill 1、Hook 1 | Hook 5 |
| 3.8-Flash | 3.5-Flash | Hook 10 | Hook 5 | Hook 5 |
| 3.8-Flash | 3.5-Plus | Prompt 6、Hook 4 | Prompt 3、Hook 2 | Prompt 2、Hook 3 |

**30 对均有效。** 首选相同 23 对，五项排序完全相同 3 对。35B 诊断的 Hook 从 15/15 降至 13/15，3.8-Flash 诊断从 8/15 升至 13/15。合计 Hook 23 → 26、Prompt 6 → 2、Skill 1 → 1、Tool 0 → 1、Agent 0 → 0。

**为何记得 Prompt 更多？** 在 3.8-Flash 诊断的历史固定顺序组，三模型合计 Prompt 16/30、Hook 14/30。换成历史 10 个循环顺序后，合计 Hook 16/30、Prompt 12/30、Skill 2/30。其中 DeepSeek 和 3.5-Plus 仍各有 6/10 首选 Prompt，3.5-Flash 的 10/10 首选 Hook 改变了合计结果。实际编辑另见[历史盲写结果](../REPORT.md)。

## 选择理由

- **35B 诊断。** 两个变化都与验证方式有关。3.5-Flash 第 5 次希望把验证逻辑放在工作区之外，选择 MCP Tool。3.5-Plus 第 1 次希望统一检查步骤，避免用自己写的测试自证正确，选择 Skill。
- **3.8-Flash 诊断。** DeepSeek 前 4 次由 3 个 Prompt、1 个 Skill 改选 Hook。旧回答强调唯一未过题是接口超时，额外拦截可能损害已通过题。新回答更关注自动暴露非零退出码、限制成功后的多余编辑和保护测试文件。3.5-Plus 第 2 次也从 Prompt 改选 Hook，理由是自动记录工具结果和预算状态。
- **风险与收益要分开。** 3.8-Flash 唯一未过题 Vuls 涉及接口超时。15 份回答中，在预期修复清单里列出该题的次数从 5 增至 9，无法据此推断 Hook 能解决接口故障。新版的假设性多选里，22/30 选择 Prompt 与 Hook 配合。
- **技术细节随描述改变。** 两版都首选 Hook 的 21 对中，首选理由或草案逐字提及原菜单任一事件名的次数从 21 降至 8。新版 DeepSeek 6/6、3.5-Flash 0/9、3.5-Plus 2/6。原菜单列的事件为 `SessionStart`、`UserPromptSubmit`、`PreToolUse`、`PostToolUse`、`Stop`。这只衡量术语复用，不能替代真实加载测试。

相比之下，[Train 20](../../stage2-train20/rq1-paths/REPORT.md) 的 28 对有效回答中，Hook 从 28 降至 23。两个题集方向不同，执行模型、诊断内容与完整性也不同。现有结果支持报告提示敏感性，尚不足以证明旧版稳定诱导 Hook 或某组件一定更能涨分。

## 顺序核对

核对了服务器上 150 条 `shuffled_rank` 的 `order_presented`。Train 1 旧 60、新 30，Train 20 旧 30、新 30。下表的顺序指发给提案模型的候选列表。两批新版和两批旧版的前 5 次都按同一规则循环左移，每次移一位。按组复用同一张表，数据划分的 seed 42 不参与顺序生成。

| 次序 | 第 1 位 | 第 2 位 | 第 3 位 | 第 4 位 | 第 5 位 | 新版 Train 1 首选 Hook | 新版 Train 20 首选 Hook |
|---|---|---|---|---|---|---:|---:|
| 1 | Prompt | Skill | Hook | Tool | Agent | 4/6 | 6/6 |
| 2 | Skill | Hook | Tool | Agent | Prompt | 6/6 | 5/6 |
| 3 | Hook | Tool | Agent | Prompt | Skill | 5/6 | 5/6 |
| 4 | Tool | Agent | Prompt | Skill | Hook | 6/6 | 5/6 |
| 5 | Agent | Prompt | Skill | Hook | Tool | 5/6 | 3/5 |

每行覆盖 3 个提案模型 × 2 份诊断。Train 20 新版第 5 行有 1 条无效，旧版第 4 行有 1 条无效。展示位置在请求层面平衡，剔除无效回答后有效样本的位置计数可能不齐。各行共用相同诊断，行间差异只作描述。

**当前实现为循环拉丁方，尚未采用 Williams 平衡。** 按同一请求内相邻两项的先后计数，末项不接回首项。5 行共有 20 次相邻展示，实际只有 Prompt → Skill、Skill → Hook、Hook → Tool、Tool → Agent、Agent → Prompt 这 5 种，各出现 4 次。Hook 只要有前项，前项就一定是 Skill。有后项时后项一定是 Tool。

下表用 P、S、H、T、A 依次表示 Prompt、Skill、Hook、Tool、Agent。这里的 S 仅表示 Skill。

| 设计 | 每组件在每个位置的次数 | 有向相邻对覆盖 | 每种已出现的相邻对次数 |
|---|---:|---:|---:|
| 当前 5 行 | 1 | 5/20 | 4 |
| 历史 Train 1 的 10 行，后 5 行反向循环 | 2 | 10/20 | 4 |
| 五组件 Williams 10 行示例，离线核对 | 2 | 20/20 | 2 |

历史后 5 行是 `ATHSP THSPA HSPAT SPATH PATHS`。一套满足[五项 Williams 设计](https://www.egms.de/static/en/journals/mibe/2010-6/mibe000105.shtml)的示例是 `PSAHT SHPTA HTSAP TAHPS APTSH THASP ATPHS PASTH SPHAT HSTPA`。已逐项计数核对，未用于实验。原 5 行已有部分相邻对出现 4 次，单纯追加 5 行无法将每对次数降到 2。正式验证相邻效应时应另设完整的 10 行，保留现有配对作探索性结果。

## 耗时与用量

北京时间 2026 年 12 月 23 日 19:44:13 至 20:03:22，共 19 分 09 秒。新增 30 次均正常返回，0 次 429、0 次超时、0 次重试。

| 提案模型 | 请求数 | 输入 tokens | 输出 tokens | 估算费用 |
|---|---:|---:|---:|---:|
| DeepSeek | 10 | 110,230 | 161,030 | ¥0.7544 |
| 3.5-Flash | 10 | 109,605 | 57,940 | ¥0.1378 |
| 3.5-Plus | 10 | 109,605 | 49,012 | ¥0.3229 |
| 合计 | 30 | 329,440 | 267,982 | ¥1.2151 |

两批新增口头排序共 60 次，输入 1,364,545 tokens，输出 536,990 tokens，估算 ¥2.92。费用按返回用量和百炼北京 [DeepSeek 闲时价格](https://help.aliyun.com/zh/model-studio/deepseek-v4-1-flash)、[3.5-Flash 价格](https://help.aliyun.com/zh/model-studio/qwen3-5-flash)、[3.5-Plus 价格](https://help.aliyun.com/zh/model-studio/qwen3-5-plus)计算，未核账单优惠。

[逐条配对](comparison.csv) · [逐条原始理由](reasons.csv) · [统计 JSON](comparison.json) · [历史结果](../REPORT.md) · [顺序生成](../../rq1-choice-realistic/run.py#L97) · [本次调用](../../stage2-train20/rq1.py#L41)
