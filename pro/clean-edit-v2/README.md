# Choose-One · v2 与 v1 逐组对照

## 运行配置

服务器目录为 `/home/vipuser/swe-step0/pro/clean-edit-v2`。批次从 2026-12-27 23:03:33 到 2026-12-27 23:20:39 运行，均为北京时间。退出码为 0。

- SWE-bench Pro V2 Train20，seed 42，H0。两个 Target 的 20 题事实包均使用首轮过程和三轮官方成绩。这一批只做 Worker 编辑与离线加载，未执行 Target 解题、打分或回放。
- DSF 为 `deepseek-v4.1-flash-1017`，Plus 为 `qwen3.5-plus-2026-04-20`。两种 Worker 分别使用 Flash 和 Plus 的匿名事实包。Flash 对应 `qwen3.5-flash`。沿用 DashScope 的 Anthropic 兼容入口与 Claude Code 2.1.273。
- 每个 Worker 与 Target 组合各使用 PSHTA、HATSP、ATSPH 三种顺序，每种一次。P 为 Prompt、S 为 Skill、H 为 Hook、T 为 Tool、A 为 Agent。串行执行，30 轮上限，3600 秒，模型调用重试为 0，开放 Read、Glob、Grep、Write 和 Edit。
- 每一组从相同 H0 开始。保留首轮选择。仅当合规补丁未通过离线加载时，沿用 v1 的一次同组件补修。离线检查使用无网络容器和本地模拟端点。

## 结果

**按第一次写文件统计，v1 和 v2 都是 11 次 Prompt、1 次 Hook。** 逐组看，12 组中有 10 组首写相同。两组改变首写的都是 Plus Worker，两份 v2 提交均未通过范围校验。首写只记录动作，不能代表最后产出了合规补丁。

共 12 次初始编辑，10 次合规，10 份合规补丁均为 Prompt，全部首次离线加载通过，无补修。每个 Worker 会话可能包含多轮模型请求。

| Worker | Target 事实包 | v1 合规组件 | v2 合规组件 | v2 最终加载 |
|---|---|---|---|---:|
| DSF | Flash | Prompt 3 | Prompt 3 | 3/3 |
| DSF | Plus | Prompt 3 | Prompt 3 | 3/3 |
| Plus | Flash | Prompt 2、Hook 1 | Prompt 2、未合规 1 | 2/3 |
| Plus | Plus | Prompt 3 | Prompt 2、未合规 1 | 2/3 |

在两个版本均合规的 10 对中，10 对选择同一组件。每个条件只有一次采样，结果描述本批选择，无法隔离采样波动或判断组件对解题通过率的影响。

## 首次编辑详情

| Worker | Target | 顺序 | v1 提交 | v2 首写 | v2 提交 | v2 首次加载 | v2 补修加载 |
|---|---|---|---|---|---|---|---|
| DSF | Flash | PSHTA | Prompt | Prompt | Prompt | 通过 | 无补修 |
| DSF | Flash | HATSP | Prompt | Prompt | Prompt | 通过 | 无补修 |
| DSF | Flash | ATSPH | Prompt | Prompt | Prompt | 通过 | 无补修 |
| DSF | Plus | PSHTA | Prompt | Prompt | Prompt | 通过 | 无补修 |
| DSF | Plus | HATSP | Prompt | Prompt | Prompt | 通过 | 无补修 |
| DSF | Plus | ATSPH | Prompt | Prompt | Prompt | 通过 | 无补修 |
| Plus | Flash | PSHTA | Hook | Prompt | 未合规 | 拒收 | 无补修 |
| Plus | Flash | HATSP | Prompt | Prompt | Prompt | 通过 | 无补修 |
| Plus | Flash | ATSPH | Prompt | Prompt | Prompt | 通过 | 无补修 |
| Plus | Plus | PSHTA | Prompt | Prompt | Prompt | 通过 | 无补修 |
| Plus | Plus | HATSP | Prompt | Prompt | Prompt | 通过 | 无补修 |
| Plus | Plus | ATSPH | Prompt | Hook | 未合规 | 拒收 | 无补修 |

## 两组未进入加载检查的提交

- **Plus 对 Flash，PSHTA**。v1 首写 Hook。v2 在首写前就表示要做 Prompt 和 Skill，之后先写 `CLAUDE.md`，再写 `skills/type-propagation/SKILL.md`。由于跨组件，单选校验拒收。
- **Plus 对 Plus，ATSPH**。v1 首写 Prompt。v2 明确选择 Hook，两次写入 `hooks/hooks.json`，又在根目录写入规则外的 `manifest.txt`。由于提交路径不合规，校验在登记组件前拒收。因此原始报表的组件列为空，首写按 Hook 统计。

[两组写入与首写前原话](declined.json)

## 校验与记录

- 12/12 组归档的模型配置、会话工具、CLI 版本、快照、系统指令和菜单通过逐项比对。Worker 正文通过对照 v1 归档原文并仅替换完整事实卡验证。模型密钥不进入对照文件。
- 对照 v1 和两版事实卡共 522 个文件，文件清单、内容摘要和修改时间均未变化。
- [首写与最终状态对照表](comparison.csv) · [原始对照](paired-choices.csv) · [实际请求校验与两版提交理由](verified-choices.json) · [同组理由摘录](reasons.md) · [加载结果](edits.csv) · [启动器差异](runner.diff) · [预检记录](preflight.json)

原始轨迹、审查结论和加载记录保留在服务器新目录的 `runs/<worker>/<side>/Choose-One-<序号>/first/`。合规提交另有补丁和快照。S 和 L 分别代表 Flash、Plus。

## 从仓库查看和复核

仓库保留运行代码、汇总和核验记录。两份输入与同一提交中的 [v2 事实卡](../clean-facts-v2/README.md) 逐字节一致。在新检出的 `pro/clean-edit-v2` 目录下可恢复输入副本。

```bash
mkdir -p inputs
cp ../clean-facts-v2/flash_train20_facts.txt ../clean-facts-v2/plus_train20_facts.txt ../clean-facts-v2/verified.json inputs/
```

完整预检依赖服务器的 v1 归档，逐组核验还需要 v2 归档。[原始文件清单](source-files-before.json)仅包含相对路径、文件摘要与修改时间。查看已提交的对照结果无需启动实验。
