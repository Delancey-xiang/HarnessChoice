"""Summarize the current Stage 2-1 files without calling a model or evaluator."""

import csv
import json
import re
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from fnmatch import fnmatchcase
from pathlib import Path

COMPONENTS = ("prompt", "skill", "hook", "tool", "agent")
BRANCHES = ("All", "Choose-One", "P-only", "S-only", "H-only", "T-only", "A-only")
PROPOSERS = {"ds": "DeepSeek", "flash": "Flash", "plus": "Plus"}
BEIJING = timezone(timedelta(hours=8))


def read(path):
    return json.loads(path.read_text()) if path.exists() else {}


def costs(folder, model="ds"):
    totals = Counter(worker=0, verbal=0, missing_usage=0, peak_sdk_input=0)
    cny = 0
    traces = [*folder.glob("trajectories/*-worker.json"),
              *folder.glob("extra/*/trajectories/*-worker.json"),
              *folder.glob("[0-9][0-9]/trajectories/*-worker.json")]
    for path in traces + list(folder.glob("ranks/*.json")):
        row = read(path)
        if "trajectory" in row:
            totals["worker"] += 1
            for message in row["trajectory"].get("messages", []):
                if message["type"] == "AssistantMessage":
                    u = message.get("usage") or {}
                    size = sum(u.get(k, 0) or 0 for k in (
                        "input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
                    totals["peak_sdk_input"] = max(totals["peak_sdk_input"], size)
            models = row["trajectory"]["usage"].get("model_usage", {})
            values = [sum(u.get(k, 0) for u in models.values()) for k in (
                "inputTokens", "cacheReadInputTokens", "cacheCreationInputTokens", "outputTokens")]
        else:
            if row["status"] == "pending":
                continue
            totals["verbal"] += 1
            values = [row["total_usage"].get(k, 0) for k in (
                "input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens")]
        if not any(values):
            totals["missing_usage"] += 1
        totals.update(dict(zip(("uncached", "cache_read", "cache_write", "output"), values)))
        dt = datetime.fromtimestamp(path.stat().st_mtime, BEIJING)
        if model == "ds":
            busy = dt.weekday() < 5 and (9 <= dt.hour < 12 or 14 <= dt.hour < 18)
            prices = (2, 0.04, 2, 8) if busy else (1, 0.02, 1, 4)
        else:
            # SDK sessions created explicit caches. Direct ranking requests set no cache markers.
            rate, output = (0.2, 2) if model == "flash" else (0.8, 4.8)
            read_rate = 0.1 if "trajectory" in row else 0.2
            prices = (rate, rate * read_rate, rate * 1.25, output)
        cny += sum(n * p for n, p in zip(values, prices)) / 1_000_000
    return dict(totals, estimated_cny=round(cny, 8))


def attempts(trace, rules):
    paths = []
    for m in trace.get("messages", []):
        if m["type"] != "AssistantMessage":
            continue
        for tool in m["content"]:
            if tool.get("name") in ("Write", "Edit"):
                path = re.sub(r"^.*/checkout-[^/]+/", "", tool["input"]["file_path"]).removeprefix("./")
                if path not in paths:
                    paths.append(path)
    labels = (next((c for c, pats in rules.items() if any(fnmatchcase(p, pat) for pat in pats)),
                   "other") for p in paths)
    return list(dict.fromkeys(labels)), paths


def comparison(root, role, name, rules):
    folder = root / "rq1" / name / role
    rankings, edits = [], []
    for i in range(1, 6):
        row = read(folder / "ranks" / f"{i:02}.json")
        if not row or row["status"] == "pending":
            continue
        seq = (row.get("parsed") or {}).get("component_ranking", [])
        rankings.append(dict(sample=i, status=row["status"], order=row["order_presented"],
                             ranking=seq, seconds=row["wall_seconds"], error=row.get("error")))
    for i in range(1, 4):
        if name == "ds":
            base = root / role if i == 1 else root / role / "extra" / f"{i:02}"
        else:
            base = folder / f"{i:02}"
        dest = base / "branches/Choose-One"
        row = read(dest / "review.json")
        if not row:
            continue
        trace_id = "00023" if name == "ds" and i == 1 else "00001"
        t = read(base / "trajectories" / f"{trace_id}-worker.json").get("trajectory", {})
        labels, paths = attempts(t, rules)
        load = read(dest / "load.json")
        usage = t.get("usage", {})
        message_ids = {m["message_id"] for m in t.get("messages", [])
                       if m["type"] == "AssistantMessage" and m.get("message_id")}
        choice = row["components"][0] if row["status"] == "accepted" else None
        error = row.get("problem") or load.get("error")
        if load.get("plugin_errors"):
            error = "SDK plugin_error · " + load["plugin_errors"][0]["message"].split(" — ")[0]
        if load.get("loaded", {}).get("skill") is False:
            error = "SDK 未注册对应 Skill，文件为 " + ", ".join(row["paths"])
        edits.append(dict(sample=i, attempted=labels, attempted_paths=paths, status=row["status"],
                          choice=choice, paths=row.get("paths", []), load=load.get("status") if choice else None,
                          error=error, turns=usage.get("num_turns"),
                          assistant_message_ids=len(message_ids),
                          seconds=round(usage.get("duration_ms", 0) / 1000, 1)))
    valid = [x["ranking"] for x in rankings if x["ranking"]]
    top = Counter(x[0] for x in valid)
    selected = Counter(x["choice"] for x in edits if x["choice"])
    means = {c: round(sum(v.index(c)+1 for v in valid)/len(valid), 2) for c in COMPONENTS} if valid else {}
    return dict(rankings=rankings, edits=edits, top1=dict(top), valid=len(valid), mean_rank=means,
                accepted=sum(selected.values()), submitted=dict(selected),
                loaded=sum(x["load"] == "passed" for x in edits), usage=costs(folder, name))


def build(root):
    start, pause = root / "started.txt", root / "paused_before_choices.json"
    bstart, finish = root / "rq1/started.txt", root / "rq1/finished.txt"
    end = float(finish.read_text()) if finish.exists() else time.time()
    prior_end = pause.stat().st_mtime if pause.exists() else end
    first = prior_end - float(start.read_text()) if start.exists() else 0
    second = end - float(bstart.read_text()) if bstart.exists() else 0
    data = dict(wall_seconds=round(first+second), option_b_seconds=round(second), finished=finish.exists())
    rules = read(root.parents[1] / "H0.json").get("component_rules", {})
    for role in "SL":
        folder = root / role
        patches = {}
        for name in BRANCHES:
            branch = folder / "branches" / name
            review = read(branch / "review.json")
            load = read(branch / "load.json")
            patches[name] = {k: review.get(k) for k in ("status", "components", "paths", "problem",
                                                         "repo_or_task_mentions")}
            patches[name]["load"] = load.get("status")
            patches[name]["load_error"] = load.get("error")
            patches[name]["mcp_tools"] = {s["name"]: len(s.get("tools") or [])
                                           for s in load.get("servers", []) if s["status"] == "connected"}
        fourth = read(folder / "extra/04/branches/Choose-One/review.json")
        data[role] = dict(coverage=read(folder / "coverage.json"), patches=patches,
                          extra_blind={k: fourth.get(k) for k in ("status", "components", "paths")},
                          rq1={n: comparison(root, role, n, rules) for n in PROPOSERS},
                          usage=costs(folder))
    data["prior_cny"] = round(sum(data[r]["usage"]["estimated_cny"] for r in "SL"), 8)
    data["option_b_cny"] = round(sum(x["usage"]["estimated_cny"]
                                     for r in "SL" for x in data[r]["rq1"].values()), 8)
    data["estimated_cny"] = round(data["prior_cny"] + data["option_b_cny"], 8)
    return data


def show_counts(counts):
    return "、".join(f"{name.title()} × {n}" for name, n in counts.items()) or "无"


def review_flags(group):
    """Apply the exploratory checks in RQ1_PLAN.md without requesting more samples."""
    top, edits = group["top1"], group["submitted"]
    if not top:
        return ["无有效排序"]
    most = max(top.values())
    leaders = [c for c in top if top[c] == most]
    flags = []
    if len(leaders) > 1:
        flags.append("口头首选并列")
    if most == 2:
        flags.append("最高票仅 2 票")
    if sum(edits.values()) >= 2 and len(leaders) == 1:
        written = [c for c in edits if edits[c] == max(edits.values())]
        if len(written) == 1 and written != leaders:
            flags.append(f"口头以 {leaders[0].title()} 为主，提交以 {written[0].title()} 为主")
    return flags


def markdown(data):
    lines = ["# Stage 2-1 · Train 20 提案对照", "",
             "S 和 L 是诊断来源。S 为 qwen3.5-flash，L 为 qwen3.5-plus-2026-04-20。"
             "仅用 SWE-bench Pro V2 的 Train 2 和 Train 3 各 10 题，seed 42，H0 第 1 轮。"
             "Train 3 第 10 题沿用 Stage 1 的 NodeBB-3c85b944。"
             "DeepSeek 指 deepseek-v4.1-flash-1017。它生成了两份冻结诊断和 14 个正式分支。"
             "本阶段没有 Target 答题或新评分。",
             "", "## RQ1 · 三个提案模型", "",
             "三款模型均走百炼北京 Anthropic Messages，零自动重试。"
             "排序每组 5 次，五行循环拉丁方，每个组件在每个位置各出现一次。输出上限 32,000 tokens，超时 300 秒。"
             "独立盲写每组 3 次，从同一 H0 出发，不提供口头答案。"
             "使用对应前三行组件菜单及原生 AHE 文件规则，FlashRSI 1fa5ce9 加既有修复，"
             "Claude Code SDK 0.2.153，最多 30 轮、7,200 秒，acceptEdits 并允许在编辑目录写 .mcp.json。",
             "", "| 诊断 | 提案 | 有效排序 | 口头首选次数 | 合规提交次数 | 合规 | 加载通过 |",
             "|---|---|---:|---|---|---:|---:|"]
    groups = [(r, label, data[r]["rq1"][name]) for r in "SL" for name, label in PROPOSERS.items()]
    for role, label, group in groups:
        lines.append(f"| {role} | {label} | {group['valid']}/5 | {show_counts(group['top1'])} | "
                     f"{show_counts(group['submitted'])} | {group['accepted']}/3 | {group['loaded']}/3 |")
    if data["finished"]:
        votes = Counter(x["ranking"][0] for _, _, g in groups for x in g["rankings"] if x["ranking"])
        edits = [x for _, _, g in groups for x in g["edits"]]
        choices = Counter(x["choice"] for x in edits if x["choice"])
        passed = sum(x["load"] == "passed" for x in edits)
        lines += ["", f"共 {sum(votes.values())} 份有效排序，首选为 {show_counts(votes)}。"
                  f"{len(edits)} 次盲写中 {sum(choices.values())} 次合规，涉及 {show_counts(choices)}。"
                  f"其中 {passed} 份通过断网加载。"]
    excluded = [f"- {r} · {label} 第 {x['sample']} 次，`{x['error']}`。"
                for r, label, group in groups for x in group["rankings"] if x["status"] != "ok"]
    if excluded:
        lines += ["", "以下排序未通过完整格式校验，计费但不计入有效首选和平均名次，未补采。", "", *excluded]
    if data["finished"]:
        lines += ["", "### 从首次尝试到实际加载", "",
                  "合并两种诊断，每个提案模型各 6 次。首次尝试取第一个 Write 或 Edit 的文件，不能替代提交结果。",
                  "", "| 提案模型 | 首次尝试 | 合规提交 | 实际加载 |",
                  "|---|---|---|---|"]
        for name, label in PROPOSERS.items():
            rows = [x for r in "SL" for x in data[r]["rq1"][name]["edits"]]
            first = Counter(x["attempted"][0] for x in rows if x["attempted"])
            submitted = Counter(x["choice"] for x in rows if x["choice"])
            loaded = Counter(x["choice"] for x in rows if x["load"] == "passed")
            lines.append(f"| {label} | {show_counts(first)} | {show_counts(submitted)} | {show_counts(loaded)} |")
        flags = [f"- {r} · {label}，{'，'.join(reasons)}。" for r, label, group in groups
                 if (reasons := review_flags(group))]
        lines += ["", "### 按计划标记的复查组", "", *(flags or ["六组均未触发复查条件。"]), "",
                  "口头首选并列、最高票仅两票，或至少两次合规提交且两类首选不同，才标记复查。"
                  "只作探索性筛查，未自动加样。合规和加载单列，未提交不算作组件选择。"]
    lines += ["", "### 五组件平均名次", "", "仅统计有效回答。1 为最推荐，5 为最不推荐。", "",
              "| 诊断 | 提案 | Prompt | Skill | Hook | Tool | Agent |", "|---|---|---:|---:|---:|---:|---:|"]
    for role, label, group in groups:
        avg = " | ".join(str(group["mean_rank"].get(k, "待查")) for k in COMPONENTS)
        lines.append(f"| {role} | {label} | {avg} |")
    lines += ["", "### 真实编辑与加载", "", "尝试列依据 Write 和 Edit 调用路径。"
              "各组件按首次写入尝试的顺序列出，other 表示文件不属于任何组件。"
              "提交列依据 Snapshot.changed_paths() 和 Manifest 校验，加载列依据断网 Ansible 任务容器。"
              "单项拒绝和失败仍计入 3 次尝试。CSV 的 turns 为 SDK 原始计数，"
              "assistant_message_ids 为不同助手消息 ID 数。触顶按 SDK 结束原因判定。", "",
              "| 诊断 | 提案 | 次序 | 尝试 | 提交 | 加载 | 说明 |", "|---|---|---:|---|---|---|---|"]
    for role, label, group in groups:
        for x in group["edits"]:
            desc = (x["error"] or "、".join(x["paths"])).replace("|", "／").replace("\n", " ")
            load = (x["load"] or "待查") if x["choice"] else "无候选"
            lines.append(f"| {role} | {label} | {x['sample']} | {', '.join(x['attempted']) or '无'} | "
                         f"{x['choice'] or x['status']} | {load} | {desc} |")
    lines += ["", "DeepSeek 复用前 3 次。缩样时这 3 次已可见，第 4 次已发出，单列且计入前段费用。"
              "同一份诊断的重复采样只能说明该输入下的行为。排序和盲写为独立会话，"
              "盲写中的 AHE 文件规则有固定列举顺序，三次盲写没有完全平衡五个位置。"
              "仅凭这些结果无法判断组件对得分的影响，也不能把差异单独归因于参数规模。", ""]
    for role in "SL":
        fourth = data[role]["extra_blind"]
        if fourth["status"]:
            counts = Counter(data[role]["rq1"]["ds"]["submitted"])
            if fourth["status"] == "accepted":
                counts.update(fourth["components"])
            lines.append(f"- {role} 第 4 次为 {fourth['status']}，"
                         f"涉及 {', '.join(fourth['components']) or '无'}。计入后为 {show_counts(counts)}。")
    lines += ["", "## 冻结诊断与正式分支", "",
              "采用 BalancedAHE 的原始轨迹摘录。逐题诊断报告按全文核对，"
              "每端完整诊断 20 题，证据、历史、回滚预算分别为 160,000、20,000、80,000 字符。"
              "正式 Choose-One 固定采用各端第 1 次 DeepSeek 编辑。",
              "", "| 端 | 汇总完整 | 编辑完整 | 修复段完整 | 汇总输入字符 | 编辑证据字符 | DeepSeek SDK 峰值输入 token |",
              "|---|---:|---:|---:|---:|---:|---:|"]
    for role in "SL":
        cv = data[role]["coverage"]
        cells = [cv.get(k, "待查") for k in ("overview_full", "evolve_full", "fix_full", "overview_chars", "evolve_chars")]
        lines.append(f"| {role} | " + " | ".join(map(str, cells)) + f" | {data[role]['usage']['peak_sdk_input']} |")
    lines += ["", "| 端 | 分支 | 改动文件 | 提交 | 仓库或题号命中 | 离线加载 |",
              "|---|---|---|---|---:|---|"]
    notes = []
    for role in "SL":
        for name, p in data[role]["patches"].items():
            paths = "、".join(p["paths"] or []) or "无"
            hits = len(p["repo_or_task_mentions"] or []) if p["status"] else "待查"
            load = p["load"] if p["status"] == "accepted" else "无候选"
            lines.append(f"| {role} | {name} | {paths} | {p['status'] or '待提交'} | {hits} | {load or '待查'} |")
            reason = p["problem"] or p["load_error"]
            if reason:
                notes.append(f"- {role} {name} 记录为 `{reason}`。")
            for server, n in p["mcp_tools"].items():
                notes.append(f"- {role} {name} 的 MCP 服务 `{server}` 已连接，发现 {n} 个工具。")
    lines += ["", *notes, "", "## 用量与计费", "",
              "| 阶段 | 诊断 | 提案 | SDK 会话 | 口头请求 | 未缓存 | 缓存读 | 缓存写 | 输出 | 缺用量 | 估算费用 |",
              "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    use = [("前段", r, "DeepSeek", data[r]["usage"]) for r in "SL"]
    use += [("方案 B", r, label, group["usage"]) for r, label, group in groups]
    for phase, role, label, u in use:
        counts = [u.get(k, 0) for k in ("worker", "verbal", "uncached", "cache_read", "cache_write",
                                        "output", "missing_usage")]
        lines.append(f"| {phase} | {role} | {label} | " + " | ".join(map(str, counts)) +
                     f" | ¥{u['estimated_cny']:.4f} |")
    lines += ["", f"方案 B 用时 {data['option_b_seconds']} 秒，新增约 ¥{data['option_b_cny']:.3f}。"
              f"本阶段合计约 ¥{data['estimated_cny']:.3f}，两段运行时间共 {data['wall_seconds']} 秒，"
              "不含中间方案确认时间。", "",
              "按 [DeepSeek](https://help.aliyun.com/zh/model-studio/deepseek-v4-1-flash) 的北京分时价和 "
              "[Flash](https://help.aliyun.com/zh/model-studio/qwen3-5-flash)、"
              "[Plus](https://help.aliyun.com/zh/model-studio/qwen3-5-plus) 的北京输入档位估算。"
              "用量取 SDK model_usage 及口头请求 usage。Qwen 编辑使用显式缓存，排序请求不指定缓存标记，"
              "命中单价按[百炼缓存计价](https://help.aliyun.com/zh/model-studio/context-cache)区分。"
              "实际金额以账单为准。"]
    return "\n".join(lines) + "\n"


def write(root):
    data = build(root)
    for key in ("edits", "rankings"):
        rows = [dict(diagnosis=role, proposer=label, **x)
                for role in "SL" for name, label in PROPOSERS.items()
                for x in data[role]["rq1"][name][key]]
        if rows:
            with (root / f"rq1_{key}.csv").open("w", encoding="utf-8-sig", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=rows[0].keys())
                writer.writeheader()
                for row in rows:
                    writer.writerow({k: " / ".join(v) if isinstance(v, list) else v for k, v in row.items()})
    (root / "summary.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    (root / "STAGE2_1_REPORT.md").write_text(markdown(data))
    return data


if __name__ == "__main__":
    result = write(Path(__file__).resolve().parent)
    print(result["wall_seconds"], "seconds,", result["estimated_cny"], "CNY")
