# Stage 2-2 训练集组件与路由对照

本轮只评估 19 道已配对训练题。Flash 和 Plus 每端 12 组，每组 19 次，共 456 次。首题的 4 次交叉检查计入前 190 次。完成即停，后续阶段需要单独确认。

## 运行配置

- 新 x86 服务器，SWE-bench Pro V2，seed 42。使用 Train 2 第 1 至 9 题、Train 3 全部 10 题（沿用已替换的 NodeBB）。按确认排除 Train 2 第 10 题，不补题。所有对照使用相同的 19 题。
- 沿用 Stage 1 的 FlashRSI 1fa5ce9 和已部署的 Claude Code 修复、Claude Agent SDK 0.2.153、Harbor 0.23.0、官方评分。只将当前单题交给原生 `_evaluate`。该入口内部使用 test 作为评估槽位，实际输入均为训练题。
- 百炼北京 Anthropic Messages。执行端为 `qwen3.5-flash` 与 `qwen3.5-plus-2026-04-20`，子代理沿用执行端模型。80 轮、3000 秒、SDK 重试参数 6。无新增 Worker、无累计输出上限、无整题自动重跑。
- 每端首题各 1 路，依次跑两套 Tool。核对首题通过后，每端最多 2 路。保留 API 异常记录并停止新派题，在途任务自然结束。模型达到轮数或时间上限且有官方评分时保留该分，另列结束原因。

## 冻结方案

| 批次 | 每个模型的配置 | 总次数 |
|---|---|---:|
| 工具及路由对照 | T-S、T-L、T-S+R、T-L+R、H0+R | 190 |
| 本端组件及选择 | P-only、H-only、S-only、S+R、A-only、A+R、Choose-One #1 | 266 |

T-S 来自 Flash 诊断，服务 harness 有 10 个工具。T-L 来自 Plus 诊断，服务 verify-tools 有 3 个工具。两个执行端均使用两套相同的冻结工具。S-only 指 Skill。Choose-One #1 在 Flash 端改 Prompt，在 Plus 端改 Hook。All 两份候选分别未提交、加载失败，均未进入评分。

冻结分支来自 Stage 2-1 的既有 20 题诊断。本次评估和 H0 对比都排除同一道题，未重新诊断。这是训练集内的干预对照，不作为留出集泛化结果。

所有 +R 组都仅在对应原版快照增加相同的 `CLAUDE.md` 内容。

```text
Review the available extensions before starting the task.
When an extension is relevant to your current step, consider using it before implementing an equivalent workflow manually.
```

## 对照口径

复用相同 19 题的 H0 × 3。Flash 三轮分别通过 12、9、11 题，合计 32/57。Plus 分别通过 14、17、15 题，合计 46/57。每题先对 H0 三轮取平均，再计算候选相对 H0 的逐题差值。另列相对 r1 的新增和回退及 r2、r3 均值对照。只用对应配置已共同完成的题计算配对差异。

- [逐题数据](cells.csv) 保留官方 resolved、原版分、必测用例、轮数、耗时、用量、分支和运行目录。费用按 Stage 1 的用量口径估算。无法可靠计价时留空并计入 unpriced。
- [分组汇总](groups.csv) 分开记录加载、调用和得分。仅匹配当前候选声明的工具、技能和子代理。成功调用要求对应 SDK 结果无错误，允许零调用。Hook 的回调单计，退出码 2 可能是主动阻止停止。Prompt 加载不计作工具调用。
- [两端同工具对照](tool_pairs.csv) 只对双方均加载且有记录的同题比较，列出均用、仅 Flash、仅 Plus 和均未用。
- [路由交互](interactions.csv) 对同一题计算 (C+R − C) − (H0+R − H0)，汇报平均百分点。同时单列调用率变化。调用与得分的关联不能直接解释为调用本身的因果效果。

## 入口

`experiment.py` 复用冻结补丁构造候选，`run22.py` 按单题运行，`observe.py` 解析原生日志，`summarize22.py` 只读汇总。数据放在本轮独立的 `candidates/`、`runs/`、`artifacts/`。续跑只跳过有完整记录且无异常的任务，已有目录缺少完整结果时停止。

离线自检中，23 组一次通过。Flash H-only 的 Stop Hook 在共享容器的单轮桩中要求续答，独立断网容器使用正式的 80 轮上限后正常完成，Stop 返回 0。原补丁未改动。两份记录分别保存在 `candidates/S/H-only/load.json` 和 `stop_check.json`。
