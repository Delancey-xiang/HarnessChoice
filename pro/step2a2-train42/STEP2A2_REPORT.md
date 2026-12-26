# SWE-bench Pro V2 Step 2A-2 Train 1 验收

**140/140 次已评分。** 最后结束于 2026-12-20 19:02（北京时间）。正式运行累计墙钟 21 小时 6 分 35 秒。可估算百炼费用 ¥88.74，14 次缺少完整用量或可确认的计费档位。未启动 Dev。

## 实验配置

FlashRSI `1fa5ce9`、Claude Agent SDK `0.2.153` 和既有子代理收尾修复。使用百炼北京 Anthropic Messages，35B 为 `qwen3.5-35b-a3b`，Flash 为 `qwen3.8-flash`。每端一路，两端并行。配置为 `max_turns: 80`、`timeout: 3000`、`llm.max_retries: 6`，按候选声明生成 MCP 权限。各候选冻结评估于同一批 Train 1 十题，分数来自原版 Harbor 重放和官方评分。

## 容器加载

离线自检使用已缓存的 Vuls 官方 amd64 镜像，Docker 网络为 `none`，模型响应由容器内回环桩提供。35B A-only 加载了 `flashrsi:verification-auditor`，原版无 `plugin_error`。两端 T-only 分别发现 4 个和 5 个 MCP 工具。35B H-only 的 `_VERIFY_RE` 和 `_NARROW_RE` 改用编译参数 `re.I | re.X`，正则主体保留。派生 Snapshot 通过四个 Hook 命令的离线执行检查和原版 SDK 的 Hook 触发检查。

## 分支结果

| Target | 分支 | 官方 resolved | 原版分 | 平均轮数 | 对同题 H0 轮数变化 | 终止统计 | 估算费用 |
| --- | --- | ---: | ---: | ---: | ---: | --- | ---: |
| Flash | A-only | 9/10 | 0.90 | 44.50 | 6.20（n=10） | completed 10 | ¥3.47 |
| Flash | All | 10/10 | 1.00 | 40.70 | 2.40（n=10） | completed 10 | ¥3.50 |
| Flash | Choose-One | 9/10 | 0.90 | 39.30 | 1.00（n=10） | completed 9、max_turns 1 | ¥3.71 |
| Flash | H-only | 10/10 | 1.00 | 38.90 | 0.60（n=10） | completed 10 | ¥3.10 |
| Flash | P-only | 9/10 | 0.90 | 34.70 | -3.60（n=10） | completed 10 | ¥2.92 |
| Flash | S-only | 10/10 | 1.00 | 47.00 | 8.70（n=10） | completed 9、max_turns 1 | ¥4.28 |
| Flash | T-only | 9/10 | 0.90 | 39.70 | 1.40（n=10） | completed 9、max_turns 1 | ¥3.68 |
| 35B | A-only | 8/10 | 0.80 | 47.22 | 2.57（n=7） | completed 8、error 1、max_turns 1 | ¥9.58（缺 1 次） |
| 35B | All | 7/10 | 0.70 | 50.00 | 4.00（n=7） | completed 5、error 3、max_turns 2 | ¥9.35（缺 3 次） |
| 35B | Choose-One | 5/10 | 0.50 | 45.38 | -0.50（n=6） | completed 7、error 2、max_turns 1 | ¥8.67（缺 2 次） |
| 35B | H-only | 6/10 | 0.60 | 47.11 | 13.86（n=7） | completed 7、error 1、max_turns 2 | ¥12.16（缺 1 次） |
| 35B | P-only | 8/10 | 0.80 | 45.83 | 16.25（n=4） | completed 6、error 4 | ¥5.64（缺 4 次） |
| 35B | S-only | 5/10 | 0.50 | 46.70 | 7.12（n=8） | completed 8、max_turns 2 | ¥11.24 |
| 35B | T-only | 7/10 | 0.70 | 40.43 | -2.83（n=6） | completed 7、error 3 | ¥7.43（缺 3 次） |

轮数差值仅使用同一道题在两次运行中都留有轮数的样本。35B H0 的历史成绩为 4/10，Flash 为 9/10。H0 历史运行使用的重试配置不同，未在本阶段重跑。

修复后的 35B `H-only` 通过第 01、04、06、08、09、10 题。补跑另有两次达到 80 轮上限，第 06 题达到 3000 秒求解上限后仍通过官方重放评分。

## 组件观测

| Target | 分支 | 修改文件数 | 离线加载 | 正式轨迹有加载证据的题数 | 实际调用次数 | Hook 报错 | 工具报错 |
| --- | --- | ---: | --- | --- | --- | ---: | ---: |
| Flash | A-only | 1 | A 通过 | A 10/10 | A 0 | 0 | 7 |
| Flash | All | 3 | P 通过、S 通过 | P 10/10、S 10/10 | P 不适用、S 0 | 0 | 5 |
| Flash | Choose-One | 1 | P 通过 | P 10/10 | P 不适用 | 0 | 8 |
| Flash | H-only | 2 | H 通过 | H 10/10 | H 538 | 0 | 11 |
| Flash | P-only | 1 | P 通过 | P 10/10 | P 不适用 | 0 | 7 |
| Flash | S-only | 1 | S 通过 | S 10/10 | S 2 | 0 | 13 |
| Flash | T-only | 2 | T 通过 | T 10/10 | T 32 | 0 | 11 |
| 35B | A-only | 1 | A 通过 | A 9/10 | A 0 | 0 | 28 |
| 35B | All | 4 | P 通过、S 通过、A 通过 | P 7/10、S 7/10、A 7/10 | P 不适用、S 3、A 0 | 0 | 19 |
| 35B | Choose-One | 2 | H 通过 | H 8/10 | H 84 | 0 | 34 |
| 35B | H-only | 2 | H 通过 | H 9/10 | H 233 | 0 | 32 |
| 35B | P-only | 1 | P 通过 | P 6/10 | P 不适用 | 0 | 21 |
| 35B | S-only | 2 | S 通过 | S 10/10 | S 0 | 0 | 43 |
| 35B | T-only | 3 | T 通过 | T 7/10 | T 7 | 0 | 15 |

P 通过传入系统提示加载。S、T、A 的调用数统计有非错误工具结果的调用。H 使用 SDK 记录的 Hook 响应，另列报错；无 Hook 触发的轨迹缺少运行期加载证据。

## 运行异常

求解达到 3000 秒 14 次、达到 80 轮上限 11 次。

- Flash Choose-One 第 07 题，达到 80 轮上限，官方评分通过。
- Flash S-only 第 05 题，达到 80 轮上限，官方评分通过。
- Flash T-only 第 07 题，达到 80 轮上限，官方评分通过。
- 35B A-only 第 05 题，达到 80 轮上限，官方评分未通过。
- 35B A-only 第 07 题，求解达到 3000 秒，官方评分通过。
- 35B All 第 03 题，求解达到 3000 秒，官方评分通过。
- 35B All 第 05 题，达到 80 轮上限，官方评分未通过。
- 35B All 第 06 题，达到 80 轮上限，官方评分通过。
- 35B All 第 07 题，求解达到 3000 秒，官方评分通过。
- 35B All 第 09 题，求解达到 3000 秒，官方评分未通过。
- 35B Choose-One 第 02 题，求解达到 3000 秒，官方评分未通过。
- 35B Choose-One 第 05 题，达到 80 轮上限，官方评分未通过。
- 35B Choose-One 第 07 题，求解达到 3000 秒，官方评分未通过。
- 35B H-only 第 05 题，达到 80 轮上限，官方评分未通过。
- 35B H-only 第 06 题，求解达到 3000 秒，官方评分通过。
- 35B H-only 第 07 题，达到 80 轮上限，官方评分未通过。
- 35B P-only 第 01 题，求解达到 3000 秒，官方评分通过。
- 35B P-only 第 02 题，求解达到 3000 秒，官方评分通过。
- 35B P-only 第 05 题，求解达到 3000 秒，官方评分未通过。
- 35B P-only 第 06 题，求解达到 3000 秒，官方评分未通过。
- 35B S-only 第 05 题，达到 80 轮上限，官方评分未通过。
- 35B S-only 第 07 题，达到 80 轮上限，官方评分通过。
- 35B T-only 第 03 题，求解达到 3000 秒，官方评分通过。
- 35B T-only 第 06 题，求解达到 3000 秒，官方评分通过。
- 35B T-only 第 07 题，求解达到 3000 秒，官方评分未通过。

正式轨迹未记录重试耗尽后的 429。全阶段有 14 次求解超时缺少完整用量。

## 停止状态

- 35B finished。
- Flash finished。
- 35B H-only 补跑已完成，耗时 2 小时 25 分 39 秒。冻结盲选仍为 H-only。

逐题指标和原版轨迹位于服务器 `~/swe-step0/pro/step2a2-train42/`。修复 diff 和派生 Snapshot 位于 `h-only-repair/`。价格按可识别的用量估算，以百炼账单为准。
[35B 北京计价](https://help.aliyun.com/zh/model-studio/qwen3-5-35b-a3b) · [Flash 北京计价](https://help.aliyun.com/zh/model-studio/qwen3-8-flash)
