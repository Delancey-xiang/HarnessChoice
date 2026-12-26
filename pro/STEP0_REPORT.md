# SWE-bench Pro V2 单题冒烟

2026-12-18，北京时间。只检验两款模型的执行、补丁重放、官方评分与用量记录。未调用 Worker，未做组件进化、选版或扩量。

## 实验配置

| 项目 | 设置 |
|---|---|
| 程序 | FlashRSI `1fa5ce9`，`claude_code`，`swe_bench_pro`，Harbor 0.23.0，Claude Agent SDK 0.2.153 |
| 样本 | [Ansible 的 human_to_bytes 格式校验](inputs/instance_ansible__ansible-d62496fe416623e88b90139dc7917080cb04ce70-v0f01c69f1e2528b935359cfe578530722bca2c59/instruction.md)，[官方 Pro V2 版本](https://github.com/scaleapi/SWE-bench_Pro-os/tree/66f92766bba642462d4bbe5479e83f91f9211862/v2)，基线 `df29852f` |
| 选择方式 | 为 ARM64 冒烟选取一题常规 Python 修复。评估入口只读这道题，seed 42，原生 split 为 test，未加载研究划分的其他样本 |
| S 与 L | `qwen3.5-35b-a3b` 与 `qwen3.8-flash`，均用[百炼北京 Anthropic Messages](https://help.aliyun.com/zh/model-studio/anthropic-api-messages)，无本地推理 |
| 执行 | 16:09:37 启动，两端并行。[相同的原版 H0](../H0.json)，各一次，`acceptEdits`，80 轮，答题限时 3000 秒。未设累计输出或工具次数上限，未覆盖原生上下文、推理强度和单次输出设置。模型重试参数为 0 |
| 评分 | 原版适配器在答题容器抓取 Git diff，交给官方 `PatchReplayAgent` 在新容器重放，运行原版 verifier。超时或异常要与是否取得官方判定分开看。总耗时包括容器准备与评分 |

## 结果

| 模型 | 框架分 | 官方 resolved | 必测通过 | 全部通过 | 轮数 / 工具调用 | 答题耗时 | 含评分总耗时 | 标价估算 |
|---|---:|---|---:|---:|---:|---:|---:|---:|
| [S · 35B-A3B](artifacts/S/trial-qm1pi10a/verifier/test-stdout.txt) | 0 | false | 112/114 | 121/129 | 46 / 45 | 380.81 秒 | 440.89 秒 | ¥1.144290 |
| [L · Flash](artifacts/L/trial-ycr6hjdk/verifier/test-stdout.txt) | 1 | true | 114/114 | 129/129 | 40 / 39 | 394.37 秒 | 454.10 秒 | ¥0.347548 |

两次均以 `end_turn` 正常结束，没有触发 80 轮、3000 秒或上下文超限。两份补丁均非空，均在新容器成功应用，`patch_apply_exit=0`，`official_evaluation_performed=true`。答题耗时取 Harbor 的 `agent_execution`，总耗时取完整的原生评估调用。两端并行，总墙钟约 7 分 34 秒。

两端都保住了 92/92 项回归测试。35B 修复了 20/22 项新增必测用例，Flash 修复了 22/22 项。只有这 114 项决定官方分数。单题可以验证流程，无法推断总体通过率或模型之间的稳定差距。

* [35B 的补丁](artifacts/S/trial-m502zx43/agent/model.patch)只改了 `formatters.py`。正则要求小数点前至少有一位数字，遇到 `.1 Geggabytes` 就在数字解析阶段抛出 `can't interpret following string`。测试要求先识别 `.1`，再因无效单位抛出 `Value is not a valid string`。同一输入在测试中出现两次。另有 6 项完整单位名称测试失败，未纳入必测集。见 [pytest 原始输出](artifacts/S/trial-qm1pi10a/verifier/run-script-stdout.txt)。
* [Flash 的补丁](artifacts/L/trial-u6acyn8n/agent/model.patch)用完整匹配处理小数，并检查单位缩写或全称。还修改了文档、变更说明和单测。上游评分脚本在测试前还原测试目录，再应用官方测试补丁。见 [pytest 原始输出](artifacts/L/trial-ycr6hjdk/verifier/run-script-stdout.txt)。

### 用量与费用

| 模型 | 总输入（含缓存） | 缓存读取 | 缓存写入 | 总输出 | 思考进度事件 |
|---|---:|---:|---:|---:|---:|
| 35B-A3B | 2,598,398 | 0 | 0 | 32,791 | 2,637 |
| Flash | 1,930,930 | 1,862,779 | 66,413 | 28,468 | 8,029 |

两端均记录了原生 SDK 的思考进度事件。事件数只用于确认运行中的增量反馈，不等于思考 token 数。SDK 上报的模型元数据为 `contextWindow=200000`、`maxOutputTokens=32000`。表中总输出跨多次请求累计。两端均加载原生 `flashrsi` 插件，调用了内置的查找、读取、编辑或命令工具。H0 没有本轮新增的组件，两个模型修改的是答题仓库。无付费重跑，未启动 Step 1 或 Step 2。

按保存的 `end-summary.json` 和百炼北京价格，合计约 **¥1.49**。[35B-A3B](https://help.aliyun.com/zh/model-studio/qwen3-5-35b-a3b) 按单次输入不超过 128K 的档位，每百万输入 ¥0.4、输出 ¥3.2 估算。[Flash](https://help.aliyun.com/zh/model-studio/qwen3-8-flash) 按每百万普通输入 ¥0.8、缓存读取 ¥0.1、缓存写入 ¥1.25、输出 ¥2.7 估算。Flash 的输入中约 96.5% 命中缓存。SDK 的用量汇总没有逐笔账单，实际结算与折扣以百炼账单为准。

[机器可读汇总](summary.json) · [原生运行记录](runs/) · [Harbor 答题和重放记录](artifacts/)

## 环境与预检

两台 DGX 均为 ARM64，该题 GHCR 镜像仅提供 Linux amd64。在 dgx2 按官方 [基础镜像定义](https://github.com/scaleapi/SWE-bench_Pro-os/blob/66f92766bba642462d4bbe5479e83f91f9211862/dockerfiles/base_dockerfile/instance_ansible__ansible-d62496fe416623e88b90139dc7917080cb04ce70-v0f01c69f1e2528b935359cfe578530722bca2c59/Dockerfile)和 [任务定义](https://github.com/scaleapi/SWE-bench_Pro-os/blob/66f92766bba642462d4bbe5479e83f91f9211862/dockerfiles/instance_dockerfile/instance_ansible__ansible-d62496fe416623e88b90139dc7917080cb04ce70-v0f01c69f1e2528b935359cfe578530722bca2c59/Dockerfile)构建单个 ARM64 镜像。使用 Python 3.11.18、pytest 8.2.2、基线及其直接父提交。依赖按 2024-06-19 截止日期解析，从离线 wheel 安装。两端环境相同，与官方预构建镜像的 CPU 架构和安装过程有差异。

本地任务副本只换了镜像引用并添加 Compose IPv6 网络。题面、参考补丁和评分文件保持原样。Harbor 原生网络策略只放行百炼域名。离线 Docker 缓存缺少多架构清单引用，按授权仅在本次内核探测中使用对应的 Alpine ARM64 镜像 ID。原检查命令不变，Harbor 的出口组件使用同版本 GOST 和原文件构建。未添加模型网关、心跳或上下文裁剪。

| 检查 | 实测 |
|---|---|
| [组件与流式请求](evidence/components.json) | 断网测试 Snapshot 的提示进入请求，Skill 和 Agent 注册成功，Hook 执行，MCP 工具可见。固定响应测试中 SDK 请求了流式返回 |
| [网络和仓库](evidence/connectivity.txt) | 允许列表只含 `dashscope.aliyuncs.com`。无凭据 GET 返回 HTTP 404，说明 TLS 已连通。答题前核对了容器内的基线 |
| [官方参考补丁](evidence/oracle.txt) | 114/114 项必测用例通过，reward 为 1 |
| [无修改基线](evidence/nop.txt) | 92/114 项必测用例通过，reward 为 0 |

启动时宿主机的版本查询打印过 `bad revision 'HEAD'`。只读复查确认，宿主机父目录没有提交记录。两个容器内的 `/app` 均指向完整的基线提交 `df29852f3a48160e1a60635692c202531dd8b14a`。FlashRSI 安装目录与原版源文件一致，任务副本的题面、测试和参考解也与上游一致。

## 文件与复核

[单题入口](../smoke.py) 使用 FlashRSI 的冻结评估入口。已结束的角色会跳过，未完成的目录需检查后再决定是否恢复。没有自动重跑。运行文件在 dgx2 的 `~/lixiang/swe-step0/pro`，本地保留相同目录结构。

从 `swe-step0` 目录执行 `python3 -B summarize.py --pro` 即可只读汇总，无需密钥。环境相关文件包括 [Dockerfile](Dockerfile)、[依赖版本](requirements-arm64.txt)、[题目副本](inputs/)和[单条 Docker 镜像映射](bin/docker)。[旧 Verified 结果](../STEP0_REPORT.md) 单列。
