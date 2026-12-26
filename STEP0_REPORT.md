# SWE-bench Verified · Step 0

2026-12-18，北京时间。本轮只验证原版 H0 的执行和评分链路。未启动 AHE、补丁生成、Step 1 或 Step 2。

## 运行配置

| 项目 | 本轮设置 |
|---|---|
| 代码 | FlashRSI `1fa5ce9`，未修改源码。原版 `claude_code`、`swe_bench`、冻结 Snapshot 评估入口 |
| 数据 | SWE-bench Verified `78f471bf`，从已划定的 Train 1 选两道可共用依赖的 SymPy 题。seed 42，非随机代表性抽样 |
| 评估数据 | 每次只提供一行 Train 1 数据给 `evaluate` 的 `test` 槽。未加载研究划分的 Dev 或 Test |
| S | dgx3 已有 vLLM，Qwen3.5-9B BF16，FP8 KV 缓存，131,072 上下文。SSH 原样转发至 dgx2 Docker 网桥 |
| L | dgx2 连接百炼北京 `qwen3.8-flash`，Anthropic Messages 接口，原版模型出口接入临时 IPv6 网络 |
| 执行 | 双端均在 dgx2 的同一组 ARM64 镜像运行。Claude Agent SDK 0.2.153，Claude Code 2.1.273，原生 `acceptEdits` |
| 预算 | 每会话 80 轮、7,200 秒。未设置累计输出上限或工具次数上限，未覆盖原生单次输出、推理强度和上下文管理。模型重试配置为 0 |
| 评分 | FlashRSI 调用 SWE-bench 5.0.2，固定提交 `02e7a74f`。在干净、断网的独立容器重放答题补丁，运行官方测试和解析器，取 `resolved` |

## 原始成绩

| 模型 | SymPy 题号 | SDK 报告轮数 | 总耗时（秒） | 框架分 | 官方 resolved | API 估算（元） |
|---|---|---:|---:|---:|---|---:|
| 9B | 20590 | 81 | 2402.92 | 0 | 未执行 | 0 |
| 9B | 22714 | 60 | 2189.19 | 0 | false | 0 |
| Flash | 20590 | 30 | 404.18 | 1 | true | 0.117306 |
| Flash | 22714 | 28 | 283.62 | 1 | true | 0.168967 |

四次执行均已结束，三次有官方判定。9B 的 20590 在 SDK 报告达到 80 轮时终止。SDK 的 `num_turns` 记为 81，结束原因为 `max_turns`。框架保存了补丁，Verified 适配器只给状态为 `finished` 的轨迹调用评分器，故该题的 `resolved` 保留为 null。9B 的 22714 通过回归测试 11/11，未通过新增测试 0/1。旧会话未重跑。两道题无法估计总体能力。

实际配置以各次归档的 `config.yaml` 为准。SDK 在四次运行中都上报 `contextWindow=200000`、`maxOutputTokens=32000`，这些是 SDK 的模型元数据，9B 的推理服务上下文仍为 131072。四次轨迹均有思考进度事件。Flash 的 22714 中有一次 SDK 权限未批准的 WebFetch。按[百炼北京 Flash 标价](https://help.aliyun.com/zh/model-studio/qwen3-8-flash)和 SDK 记录的普通输入、缓存读取、缓存写入与输出分别估算，共 ¥0.286273。未计本地 GPU、电费及账户折扣。

[汇总数据](summary.json) · [原版执行日志与成绩](runs/) · [Pro V2 单独记录](pro/)

## 环境复核

dgx2、dgx3 均为 ARM64，原数据指向 x86_64 镜像。按两题的[官方任务定义](https://github.com/SWE-bench/swe-bench-tasks/tree/3d07b464b7b311a0cbfb5ed5b2d8a3b96f84a33d/tasks)在 dgx2 构建两个 ARM64 镜像，共用 Ubuntu 22.04、Python 3.9.20、mpmath 1.3.0 和离线 SDK 安装包。两行数据仅调整了 `image`。这一适配与官方预构建的 x86_64 镜像有区别。

最初只下载基线提交，`git show` 将仓库当成首次提交。22714 的日志达到 35,639,810 字节，超过原版评分进程的 32 MiB 文件上限。补齐基线的祖先历史后，参考补丁在 22714 通过 1/1 新增测试、11/11 回归测试，在 20590 通过 1/1 新增测试、21/21 回归测试。原版日志上限和评分逻辑均保留。参考补丁只进入离线评分容器。

五组件检查使用独立测试 Snapshot。SDK 实测提示内容进入请求，Skill 和 Agent 出现在注册列表，Hook 实际执行，MCP 服务器连接成功并列出 `ping`。测试使用固定响应，费用为零。真实答题恢复原生 H0，因此不存在进化补丁或 RQ3 的候选选择。

[五组件检查](evidence/components.json) · [离线流式检查](evidence/transport-fixture.json) · [参考补丁评分](evidence/gold.json) · [H0](H0.json)
