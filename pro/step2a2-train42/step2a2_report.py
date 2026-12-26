"""Render the completed Step 2A-2 report from its read-only summary."""

import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


def read(path):
    return json.loads(path.read_text())


def fmt(number):
    return f"{number:.2f}" if number is not None else "—"


def duration(seconds):
    hours, rest = divmod(round(seconds), 3600)
    minutes, rest = divmod(rest, 60)
    return f"{hours} 小时 {minutes} 分 {rest} 秒"


def anomaly(root, row):
    if row.get("rate_limit"):
        return "API 限流"
    if row.get("end") == "max_turns":
        return "达到 80 轮上限"
    if row.get("status") != "error":
        return None
    if row.get("native_run"):
        trace = root.parents[1] / row["native_run"] / "trajectories/000002-test.json"
        if trace.is_file():
            messages = read(trace)["trajectories"][0]["messages"]
            verdict = next(m for m in messages if m["type"] == "SWEBenchProVerifier")
            archive = verdict.get("solve_artifacts", {}).get("directory")
            if archive and (result := Path(archive) / "result.json").is_file():
                exception = read(result).get("exception_info") or {}
                if "exited with 124" in exception.get("exception_message", ""):
                    return "求解达到 3000 秒"
    error = row.get("error") or row.get("end") or "原版求解异常"
    return "API 请求超时" if "request timed out" in error.lower() else error.splitlines()[0]


def report(root):
    data = read(root / "summary.json")
    initial_exit = root / "exit.json"
    states = read(initial_exit)
    repair_exit = root / "h-only-repair" / "exit.json"
    repaired = repair_exit.is_file()
    completion = repair_exit if repaired else initial_exit
    started_at = (root / "run.pid").stat().st_mtime
    elapsed = initial_exit.stat().st_mtime - started_at
    if repaired:
        elapsed += read(repair_exit)["wall_seconds"]
    label = {"S": "35B", "L": "Flash"}
    names = {"prompt": "P", "skill": "S", "hook": "H", "tool": "T", "agent": "A"}
    finished = datetime.fromtimestamp(
        completion.stat().st_mtime, ZoneInfo("Asia/Shanghai")
    ).strftime("%Y-%m-%d %H:%M")
    count = sum(row.get("official_evaluation_performed", True) for row in data["rows"])
    lines = [
        "# SWE-bench Pro V2 Step 2A-2 Train 1 验收",
        "",
        f"**{count}/{data['planned']} 次已评分。** 最后结束于 {finished}（北京时间）。"
        f"正式运行累计墙钟 {duration(elapsed)}。"
        f"可估算百炼费用 ¥{data['known_fee_cny']:.2f}，"
        f"{data['fee_missing_runs']} 次缺少完整用量或可确认的计费档位。未启动 Dev。",
        "",
        "## 实验配置",
        "",
        "FlashRSI `1fa5ce9`、Claude Agent SDK `0.2.153` 和既有子代理收尾修复。使用百炼北京 "
        "Anthropic Messages，35B 为 `qwen3.5-35b-a3b`，Flash 为 `qwen3.8-flash`。每端一路，两端并行。"
        "配置为 `max_turns: 80`、`timeout: 3000`、`llm.max_retries: 6`，按候选声明生成 MCP 权限。"
        "各候选冻结评估于同一批 Train 1 十题，分数来自原版 Harbor 重放和官方评分。",
        "",
        "## 容器加载",
        "",
        "离线自检使用已缓存的 Vuls 官方 amd64 镜像，Docker 网络为 `none`，模型响应由容器内回环桩提供。"
        "35B A-only 加载了 `flashrsi:verification-auditor`，原版无 `plugin_error`。"
        "两端 T-only 分别发现 4 个和 5 个 MCP 工具。"
        + ("35B H-only 的 `_VERIFY_RE` 和 `_NARROW_RE` 改用编译参数 `re.I | re.X`，"
           "正则主体保留。派生 Snapshot 通过四个 Hook 命令的离线执行检查和原版 SDK 的 Hook 触发检查。"
           if repaired else
           "35B H-only 在 `hooks/verify_gate.py` 第 89 行编译正则时退出，记为 `load_failed`。"
           "其余 Hook 命令通过离线执行检查。"),
        "",
        "## 分支结果",
        "",
        "| Target | 分支 | 官方 resolved | 原版分 | 平均轮数 | 对同题 H0 轮数变化 | 终止统计 | 估算费用 |",
        "| --- | --- | ---: | ---: | ---: | ---: | --- | ---: |",
    ]
    for row in data["variants"]:
        completed = row["completed"]
        resolved = f"{row['resolved']}/{completed}" if completed else (
            "—" if row["load_status"] == "passed" else row["load_status"]
        )
        delta = fmt(row["paired_delta_turns"])
        if row["paired_turn_count"]:
            delta += f"（n={row['paired_turn_count']}）"
        ending = "、".join(f"{key} {n}" for key, n in sorted(row["terminations"].items())) or "—"
        fee = f"¥{row['known_fee_cny']:.2f}" if completed else "—"
        if row["fee_missing_runs"]:
            fee += f"（缺 {row['fee_missing_runs']} 次）"
        lines.append(f"| {label[row['role']]} | {row['branch']} | {resolved} | {fmt(row['score'])} | "
                     f"{fmt(row['turns'])} | {delta} | {ending} | {fee} |")
    lines.extend([
        "", "轮数差值仅使用同一道题在两次运行中都留有轮数的样本。35B H0 的历史成绩为 4/10，"
        "Flash 为 9/10。H0 历史运行使用的重试配置不同，未在本阶段重跑。",
        "", "## 组件观测", "",
        "| Target | 分支 | 修改文件数 | 离线加载 | 正式轨迹有加载证据的题数 | 实际调用次数 | Hook 报错 | 工具报错 |",
        "| --- | --- | ---: | --- | --- | --- | ---: | ---: |",
    ])
    for row in data["variants"]:
        offline = "、".join(f"{names[k]} {'通过' if v else '失败'}"
                           for k, v in row["offline_loaded"].items())
        loaded = "、".join(f"{names[k]} {v}/{row['completed']}"
                          for k, v in row["loaded_runs"].items()) if row["completed"] else "—"
        calls = "、".join(f"{names[k]} {v if v is not None else '不适用'}"
                         for k, v in row["calls"].items()) if row["completed"] else "—"
        lines.append(f"| {label[row['role']]} | {row['branch']} | {len(row['changed_paths'])} | "
                     f"{offline} | {loaded} | {calls} | {row['hook_errors']} | {row['tool_error_results']} |")
    lines.extend([
        "", "P 通过传入系统提示加载。S、T、A 的调用数统计有非错误工具结果的调用。H 使用 SDK "
        "记录的 Hook 响应，另列报错；无 Hook 触发的轨迹缺少运行期加载证据。",
        "", "## 运行异常", "",
    ])
    incidents = [(row, detail) for row in data["rows"] if (detail := anomaly(root, row))]
    counts = Counter(detail for _, detail in incidents)
    if counts:
        lines.append("、".join(f"{name} {count} 次" for name, count in sorted(counts.items())) + "。")
        lines.append("")
        for row, detail in incidents:
            resolved = {True: "通过", False: "未通过", None: "无判分"}[row["official_resolved"]]
            lines.append(f"- {label[row['role']]} {row['branch']} 第 {row['index']:02d} 题，"
                         f"{detail}，官方评分{resolved}。")
    else:
        lines.append("已评分任务未记录求解异常。")
    lines.extend(["", "## 停止状态", ""])
    for role in "SL":
        state = states[role]
        detail = "，" + state["error"].splitlines()[0] if state.get("error") else ""
        lines.append(f"- {label[role]} {state['status']}{detail}。")
    if repaired:
        repair = read(repair_exit)
        detail = "，" + repair["error"].splitlines()[0] if repair.get("error") else ""
        status = "已完成" if repair["status"] == "finished" else "已停止"
        lines.append(f"- 35B H-only 补跑{status}{detail}，耗时 {duration(repair['wall_seconds'])}。"
                     "冻结盲选仍为 H-only。")
    lines.extend([
        "", "逐题指标和原版轨迹位于服务器 `~/swe-step0/pro/step2a2-train42/`。"
        "价格按可识别的用量估算，以百炼账单为准。",
        "[35B 北京计价](https://help.aliyun.com/zh/model-studio/qwen3-5-35b-a3b) · "
        "[Flash 北京计价](https://help.aliyun.com/zh/model-studio/qwen3-8-flash)",
    ])
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    tmp = root / "STEP2A2_REPORT.tmp"
    tmp.write_text(report(root))
    tmp.replace(root / "STEP2A2_REPORT.md")
