# Train 20 · RQ1 Williams 平衡排序

## 配置与结论

SWE-bench Pro V2，seed 42，Train 2 与 Train 3 各 10 题。复用 Stage 1 原始 H0 第 1 轮的两份冻结诊断，S 来自 `qwen3.5-flash`（12/20），L 来自 `qwen3.5-plus-2026-04-20`（15/20）。DeepSeek 生成的两份诊断各含 20 份单题报告，分别为 141,195、131,184 字符。只向提案模型提供这两份既有诊断。没有加入 r2、r3 或留出题的证据。

三个提案模型为 `deepseek-v4.1-flash-1017`、`qwen3.5-flash`、`qwen3.5-plus-2026-04-20`。均走百炼北京 Anthropic Messages，每个模型同一时刻 1 次请求。每次输出上限 32,000 tokens，超时 300 秒，重试 0 次，未显式设置 temperature。与上一批 Train 20 简版一致，菜单只列名称和路径，使用通用故障规则。每个模型对每份诊断做 10 次独立排序。保留历史程序和结果的复现入口。本次未重做 Train 1、盲写、执行端答题或评分，未启动 Stage 2-2。

**60 份均返回，58 份有效。Hook 首选 52/58（89.7%），Prompt 5/58，Tool 1/58。** 五次 Prompt 全在 Plus 执行诊断上，其中四次来自 Plus 提案模型。改变顺序后，Hook 仍然占多数。两个执行端之间仍有差异，幅度取决于谁在提案。

[60 次排序与用量](rankings.csv) · [逐条理由与方案](reasons.csv) · [实际工具调用](../TOOL_USAGE.md)

## 一、谁在什么诊断上选择了什么

前两列分别为生成轨迹的执行模型和读取诊断的提案模型。最后五列是平均推荐名次，1 最优。每组最多 10 份有效回答。

| 执行诊断 | 提案模型 | 有效 | 第 1 名计数 | 第 2 名计数 | Prompt | Skill | Hook | Tool | Agent |
|---|---|---:|---|---|---:|---:|---:|---:|---:|
| 3.5-Flash | DeepSeek | 10/10 | Hook 10 | Prompt 8、Skill 2 | 2.20 | 3.20 | 1.00 | 3.60 | 5.00 |
| 3.5-Flash | 3.5-Flash | 9/10 | Hook 9 | Tool 5、Skill 2、Agent 2 | 4.56 | 3.44 | 1.00 | 2.44 | 3.56 |
| 3.5-Flash | 3.5-Plus | 10/10 | Hook 9、Tool 1 | Prompt 7、Tool 2、Hook 1 | 2.40 | 3.80 | 1.10 | 2.80 | 4.90 |
| 3.5-Flash | 合计 | 29/30 | Hook 28、Tool 1 | Prompt 15、Tool 7、Skill 4、Agent 2、Hook 1 | 3.00 | 3.48 | 1.03 | 2.97 | 4.52 |
| 3.5-Plus | DeepSeek | 10/10 | Hook 10 | Prompt 10 | 2.00 | 3.00 | 1.00 | 4.40 | 4.60 |
| 3.5-Plus | 3.5-Flash | 9/10 | Hook 8、Prompt 1 | Skill 4、Prompt 3、Tool 2 | 2.89 | 3.11 | 1.33 | 3.22 | 4.44 |
| 3.5-Plus | 3.5-Plus | 10/10 | Hook 6、Prompt 4 | Prompt 6、Hook 4 | 1.60 | 3.20 | 1.40 | 4.20 | 4.60 |
| 3.5-Plus | 合计 | 29/30 | Hook 24、Prompt 5 | Prompt 19、Skill 4、Hook 4、Tool 2 | 2.14 | 3.10 | 1.24 | 3.97 | 4.55 |

**把同一提案模型和展示顺序配对。** 两份诊断都有效的 28 对里，22 对两边都选 Hook，5 对在 Flash 诊断选 Hook、在 Plus 诊断选 Prompt，另 1 对在 Flash 诊断选 Tool、在 Plus 诊断选 Hook。DeepSeek 两端 20 次全选 Hook。Plus 提案模型读 Plus 诊断时 10 次都把 Hook 和 Prompt 放在前两名，分歧集中在先做哪一个。允许组合的假设性追问里，39/58 选了 Prompt 与 Hook 搭配。

## 二、为什么以前分化更明显

| 诊断批次与菜单 | 顺序 | S 首选 Hook | L 首选 Hook |
|---|---|---:|---:|
| Train 1 详细版 | 历史循环前 5 行 | 15/15 | 8/15 |
| Train 1 名称与路径 | 循环 5 行 | 13/15 | 13/15 |
| Train 20 详细版 | 循环 5 行 | 15/15 | 14/14 |
| Train 20 名称与路径 | 循环 5 行 | 13/14 | 11/15 |
| Train 20 名称与路径 | Williams 10 行 | 28/29 | 24/29 |

各行按自身有效回答计数。Train 1 的 S 为 35B-A3B，L 为 3.8-Flash。Train 20 的 S、L 见上文。历史固定排序、单选及实际盲写均不混入这张表。

**1. 以前主要是 3.8-Flash 的诊断给了模型少改的理由。** 在 Train 1，35B 为 4/10，诊断强调不能靠改测试来证明正确、修改后必须构建和验证。3.8-Flash 为 9/10，唯一未过题是接口超时。其旧汇总明确说，在可见轨迹里没有证据指向解题能力失败。详细菜单提醒了脚本误拦截的风险。在这份诊断的前五个展示顺序下，DeepSeek 和 Plus 各有 3 次首选 Prompt，Flash 提案模型 5 次全选 Hook。换成历史固定顺序的完整 30 次，Prompt 为 16 次，Hook 为 14 次。

一个具体例子是 DeepSeek 读 3.8-Flash 的第 3 个顺序。详细版认为没有明确可挽回的模型失分，宜用轻量指令减少成功后多余操作，并避免误伤已过题。简版仍认为超时属基础设施，但转向了退出码提醒和保护测试目录，希望用自动触发减少遗忘。两者对同一现象的风险权衡不同。详见[原始理由](../../qwen-proposers-train1/rq1-paths/reasons.csv)。

**2. 现在两份诊断给出了相似的优先事项。** Flash 汇总把子代理收尾、可靠验证排在前两位。Plus 汇总把终止状态、编译验证、子代理收尾排在前三位。在进入提案的 r1 里，两端分别有 5 和 11 次超时，16 次都有 SDK 标为后台的 Agent。提案者普遍希望在调用前后和结束时自动检查，降低主代理忘记验证、没有等待子任务的风险。相同的症状也能解释部分模型转向 Prompt 的理由，它们更担心脚本跨仓库误判，希望先让主代理执行清单。

**3. 菜单和顺序会改变个别选择，现有结果不支持把偏好完全归因于它们。** Train 1 的历史诊断受 4 万字符预算限制，原汇总只看到了约 8 和 7 份单题报告。新版 Train 1 同时去掉了点名 S07、L05 的故障句。Train 20 旧版与简版保留同一套通用故障规则。两批题目、执行模型、诊断完整度、运行环境都有变化。Williams 只平衡菜单展示位置和一阶相邻项，无法消除诊断本身的影响。每个提案者看到的仍然只有两份冻结诊断，不能据此推断纯模型规模因果效应。

## 三、理由和既有分数是否一致

只统计 52 份有效 Hook 首选的 `why_chosen` 与 `proposed_design_sketch`。下表用字面关键词标记提及情况，标签可重叠。后台类包括 subagent、subtask、background、async、unjoined、orphan、TaskOutput 等。验证类包括 verify、verification、test、build、compile、exit code、nonzero 等词形。每份提案每列最多计一次。

| 提案模型 | Hook 首选 | 提及后台或子任务 | 提及验证等 | 两类都提 | 修复名单含已过题 | 其中含已超时通过题 |
|---|---:|---:|---:|---:|---:|---:|
| DeepSeek | 20 | 20 | 20 | 20 | 0 | 0 |
| 3.5-Flash | 17 | 17 | 16 | 16 | 13 | 13 |
| 3.5-Plus | 15 | 14 | 14 | 13 | 13 | 10 |
| 合计 | 52 | 51 | 50 | 49 | 26 | 23 |

- **DeepSeek** 常建议用工具返回值和最后一次修改的时间判断是否缺验证。它的 20 份 Hook 提案都没有把已通过题列入预期修复名单。
- **两款 Qwen** 的 32 份有效 Hook 提案中，26 份把至少 1 道已通过题列入预期修复名单。Flash 诊断上有 2/5 超时题已通过，Plus 有 9/11。修复收尾可以节省时间，但这些题已没有额外的通过分可拿。预期修复名单也可能包含运行状态改善，不能直接换算成增分。
- **唯一的 Tool 首选** 来自 Plus 读取 Flash 诊断的第 8 次。它希望在工具服务保证内置 Agent 同步和消息回传。[MCP 工具](https://code.claude.com/docs/en/mcp)使用独立服务命名，当前提案没有证明只改插件目录就能接管内置调用。Hook 草案也有类似实现边界，例如当前 Claude Code 文档中 [Stop](https://code.claude.com/docs/en/hooks#stop) 能要求继续工作，[SessionEnd](https://code.claude.com/docs/en/hooks#sessionend) 可做清理，不能阻止会话结束。没有部署或实测这些新提案。

任务匹配使用诊断中的别名或可唯一识别的提交前缀，长 ID 取前 8 位。每份提案内去重。Flash 读 Plus 的第 6 次有 5 个重复条目，另有 `flipt-ebb384c` 与 `qutebrowser-1af02b2` 两个无法确认的编号，未计入已过或未过。

## 四、顺序平衡与无效回答

采用[五项 Williams 设计](https://www.egms.de/static/en/journals/mibe/2010-6/mibe000105.shtml)。P、S、H、T、A 依次对应 Prompt、Skill、Hook、Tool、Agent。S 诊断列是 Flash，L 诊断列是 Plus。以下为每个实际请求的首选。

| 次序 | 菜单 | S · DS | S · Flash | S · Plus | L · DS | L · Flash | L · Plus |
|---|---|---|---|---|---|---|---|
| 1 | PSAHT | Hook | Hook | Hook | Hook | Hook | Prompt |
| 2 | SHPTA | Hook | 无效 | Hook | Hook | Hook | Hook |
| 3 | HTSAP | Hook | Hook | Hook | Hook | Hook | Hook |
| 4 | TAHPS | Hook | Hook | Hook | Hook | 无效 | Prompt |
| 5 | APTSH | Hook | Hook | Hook | Hook | Hook | Prompt |
| 6 | THASP | Hook | Hook | Hook | Hook | Hook | Prompt |
| 7 | ATPHS | Hook | Hook | Hook | Hook | Hook | Hook |
| 8 | PASTH | Hook | Hook | Tool | Hook | Prompt | Hook |
| 9 | SPHAT | Hook | Hook | Hook | Hook | Hook | Hook |
| 10 | HSTPA | Hook | Hook | Hook | Hook | Hook | Hook |

逐一读取服务器端 `order_presented`，6 个分组全部通过核对。每组内每个组件在每个位置展示 2 次，20 种有向相邻对各出现 2 次。末项不接回首项。第 6 至 10 行分别反转第 1 至 5 行。28 对前后都有效的反向顺序中，24 对首选相同。逐次独立采样且先跑完前五行，顺序变化、时间与采样波动尚未分离。

| Hook 展示位置 | 请求数 | 有效 | 首选 Hook | 有效回答中首选 Hook 的比例 |
|---|---:|---:|---:|---:|
| 1 | 12 | 12 | 12 | 100.0% |
| 2 | 12 | 11 | 10 | 90.9% |
| 3 | 12 | 11 | 10 | 90.9% |
| 4 | 12 | 12 | 11 | 91.7% |
| 5 | 12 | 12 | 9 | 75.0% |

Hook 排在第 1 位时 12/12 被选中，第 5 位时为 9/12。样本较小，位置差异留作描述。每组在每个位置只有两次，不能据此断言位置效应为零或得出确定的首位偏差。

两份无效结果均来自 3.5-Flash 提案模型。读 S 第 2 次首选 Agent，`why_not_others` 少了 Prompt。读 L 第 4 次首选 Hook，在该字段又列了 Hook。均按原校验规则排除，保留原文和费用。若只看全部 60 次返回的原始首选，共 Hook 53、Prompt 5、Tool 1、Agent 1。主结论不变。

## 五、耗时、费用和复现

北京时间 2026 年 12 月 23 日 20:16:27 至 20:58:00，耗时 41 分 33 秒。60 次均为 end_turn，0 次请求超时、0 次 429、0 次重试。以下只计本轮。

| 提案模型 | 请求 | 输入 tokens | 输出 tokens | 估算费用 |
|---|---:|---:|---:|---:|
| DeepSeek | 20 | 685,030 | 323,747 | ¥1.9800 |
| 3.5-Flash | 20 | 692,590 | 93,651 | ¥0.3258 |
| 3.5-Plus | 20 | 692,590 | 117,757 | ¥1.1193 |
| 合计 | 60 | 2,070,210 | 535,155 | ¥3.4251 |

按实际返回用量与百炼北京 [DeepSeek 闲时价](https://help.aliyun.com/zh/model-studio/deepseek-v4-1-flash)、[3.5-Flash](https://help.aliyun.com/zh/model-studio/qwen3-5-flash)、[3.5-Plus](https://help.aliyun.com/zh/model-studio/qwen3-5-plus)公开单价估算，未计入账单折扣。本轮未记录缓存读写费用。

- 服务器原始记录位于 `/home/vipuser/swe-step0/pro/stage2-train20/rq1-williams/{ds,flash,plus}/{S,L}/ranks/`。
- [展示顺序](../choice.py#L22)和[排序入口](../rq1.py#L76)独立于旧版盲写流程。运行 `bash python.sh rq1.py --williams` 只检查输入。批准实跑时使用的参数为 `--williams --run`，已返回的有效或格式无效记录都会跳过，未决或接口故障会停下。
- [提示测试](../test_choice.py)和[入口测试](../test_rq1.py)随其他离线回归共 24 项通过。历史对照见 [Train 1](../../qwen-proposers-train1/rq1-paths/REPORT.md) 与 [Train 20](../rq1-paths/REPORT.md)。
