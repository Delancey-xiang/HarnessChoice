"""Summarize completed Stage 2-2 records without connecting to an API or a container."""
import csv
from collections import defaultdict
from statistics import mean, median

import run_stage1 as base
from experiment import ROOT, BRANCHES, ROLES, TASKS, jobs


def reference(model):
    rows = defaultdict(list)
    for row in base.load_model_rows(model):
        key = row["split"], row["index"]
        if key in TASKS:
            rows[key].append(row)
    assert len(rows) == len(TASKS)
    for group in rows.values():
        group.sort(key=lambda r: r["rep"])
        assert [r["rep"] for r in group] == [1, 2, 3]
    return rows


def interaction(groups, h0, plain, routed):
    a, b, control = groups.get(plain, {}), groups.get(routed, {}), groups["H0+R"]
    common = a.keys() & b.keys() & control.keys() & h0.keys()
    if not common:
        return 0, None
    return len(common), round(100 * mean(b[k] - a[k] - control[k] + h0[k] for k in common), 3)


def paired_tool(flash, plus):
    pairs = [(flash[k], plus[k]) for k in flash.keys() & plus.keys()]
    return tuple(pairs.count(pair) for pair in [(True, True), (True, False), (False, True), (False, False)])


def call_gap(rows):
    """Paired successful-call counts for Plus vs Flash on identical (branch, task) cells."""
    calls = defaultdict(lambda: defaultdict(dict))
    for r in rows:
        if r["successful"] is None or not r["loaded"]:
            continue
        calls[r["branch"]][(r["split"], r["index"])][r["model"]] = r["successful"]
    out = []
    for b in list(BRANCHES) + ["ALL"]:
        cells = []
        if b == "ALL":
            for branch_map in calls.values():
                cells.extend(branch_map.values())
        else:
            cells.extend(calls.get(b, {}).values())
        paired = [c for c in cells if "flash" in c and "plus" in c]
        if not paired:
            continue
        f = sum(c["flash"] for c in paired)
        p = sum(c["plus"] for c in paired)
        out.append(dict(branch=b, n_paired=len(paired),
                        flash_calls=f, plus_calls=p, diff_plus_minus_flash=p - f,
                        flash_tasks_with_call=sum(c["flash"] > 0 for c in paired),
                        plus_tasks_with_call=sum(c["plus"] > 0 for c in paired)))
    return out


def save_csv(filename, rows):
    if not rows:
        return
    with (ROOT / filename).open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def detail(row, baseline):
    c = row["components"]
    usage = row["usage"]
    trials = [int(r["official_resolved"]) for r in baseline]
    active = bool(set(c["loaded"]) & {"tool", "skill", "agent"})
    calls = sum(c["success"].values()) if active and c["observed"] else None
    scores = dict(h0_r1=trials[0], h0_r2=trials[1], h0_r3=trials[2], h0_mean=mean(trials))
    return dict(model=row["model_key"], branch=row["branch"], split=row["split"], index=row["index"],
                task=row["task"], resolved=row["official_resolved"], final=row["final_score"], **scores,
                tests_passed=(row["tests"] or {}).get("passed"), tests_total=(row["tests"] or {}).get("total"),
                end="timeout" if row["timeout"] else row["end"], issue=row["issue"],
                sdk_turns=row["turns"], assistant_messages=c["assistant_turns"], seconds=row["seconds"],
                input_tokens=usage["input_tokens"], output_tokens=usage["output_tokens"],
                cache_read=usage["cache_read_tokens"], cache_write=usage["cache_write_tokens"],
                estimated_cny=row["estimated_api_cny"], files_changed=len(c["changed"]),
                loaded=all(c["loaded"].values()), observed=c["observed"],
                attempted=sum(c["attempts"].values()) if calls is not None else None,
                successful=calls, main=c["counts"].get("main", 0), subagent=c["counts"].get("subagent", 0),
                tool_errors=c["counts"].get("error", 0), missing=c["counts"].get("missing", 0),
                tool_names=" ".join(f"{k}={v}" for k, v in c["success"].items()),
                hook_events=sum(c["hooks"].values()), hook_exit2=c["hook_exits"].get("2", 0),
                bash=row["tools"].get("Bash", 0), native_run=row["native_run"])


def summarize(rows):
    attempts = [r for r in rows if r["successful"] is not None and r["loaded"]]
    sdk = [r["sdk_turns"] for r in rows if r["sdk_turns"] is not None]
    return dict(n=len(rows), resolved=sum(r["resolved"] for r in rows),
                final=sum(r["final"] for r in rows),
                delta_pp=round(100 * mean(r["resolved"] - r["h0_mean"] for r in rows), 3),
                delta_r23_pp=round(100 * mean(r["resolved"] - (r["h0_r2"] + r["h0_r3"]) / 2 for r in rows), 3),
                wins_r1=sum(r["resolved"] > r["h0_r1"] for r in rows),
                losses_r1=sum(r["resolved"] < r["h0_r1"] for r in rows),
                loaded=sum(r["loaded"] for r in rows), observed=sum(r["observed"] for r in rows),
                callable_n=len(attempts), tried=sum(r["attempted"] > 0 for r in attempts),
                adopted=sum(r["successful"] > 0 for r in attempts),
                calls=sum(r["successful"] for r in attempts),
                median_calls=median(r["successful"] for r in attempts) if attempts else None,
                hook_events=sum(r["hook_events"] for r in rows), sdk_turns=round(mean(sdk), 2) if sdk else None,
                timeouts=sum(r["end"] == "timeout" for r in rows),
                turn_limit=sum(r["end"] == "max_turns" for r in rows),
                issues=sum(bool(r["issue"]) for r in rows),
                mean_minutes=round(mean(r["seconds"] for r in rows)/60, 2),
                cny=round(sum(r["estimated_cny"] or 0 for r in rows), 5),
                unpriced=sum(r["estimated_cny"] is None for r in rows))


def main():
    rows, scores, use = [], defaultdict(dict), defaultdict(dict)
    h0 = {m: reference(m) for m in ROLES}
    for j in jobs():
        marker = j.out / "cell.json"
        if not marker.exists():
            continue
        k = j.split, j.index
        raw = base.read(marker)
        assert all(r["task"] == raw["task"] for r in h0[j.model][k])
        row = detail(raw, h0[j.model][k])
        rows.append(row)
        if row["issue"]:
            continue
        scores[j.model, j.branch][k] = int(row["resolved"])
        if row["successful"] is not None and row["loaded"]:
            use[j.model, j.branch][k] = row["successful"] > 0
    aggregate, comparisons = [], []
    for model in ROLES:
        for b in BRANCHES:
            group = [r for r in rows if r["model"] == model and r["branch"] == b]
            if group:
                aggregate.append(dict(model=model, branch=b, **summarize(group)))
        groups = {b: scores[model, b] for b in BRANCHES}
        ctrl = {k: mean(r["official_resolved"] for r in group) for k, group in h0[model].items()}
        for a, b in (("T-S","T-S+R"), ("T-L","T-L+R"), ("S-only","S+R"), ("A-only","A+R")):
            n, gain = interaction(groups, ctrl, a, b)
            before, after = use[model, a], use[model, b]
            both = before.keys() & after.keys()
            change = round(100 * mean(after[k] - before[k] for k in both), 3) if both else None
            comparisons.append(dict(model=model, component=a, score_n=n, interaction_pp=gain,
                                    usage_n=len(both), adoption_change_pp=change))
    pairs = []
    for b in ("T-S", "T-L", "T-S+R", "T-L+R"):
        both, f, p, neither = paired_tool(use["flash", b], use["plus", b])
        pairs.append(dict(branch=b, n=both+f+p+neither, both=both, flash_only=f, plus_only=p, neither=neither))
    gaps = call_gap(rows)
    save_csv("cells.csv", rows)
    save_csv("groups.csv", aggregate)
    save_csv("interactions.csv", comparisons)
    save_csv("tool_pairs.csv", pairs)
    save_csv("call_gap.csv", gaps)
    print("completed", len(rows), "pending", len(list(jobs())) - len(rows))
    for model in ROLES:
        group = [r for r in rows if r["model"] == model]
        if group:
            print(model, summarize(group))
    print("call gap (Plus - Flash, paired):")
    for g in gaps:
        print(" ", g)


if __name__ == "__main__":
    main()
