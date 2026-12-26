"""Read the 8 tasks' saved official evaluations and native events. No model or Docker calls."""
import csv
from collections import Counter
from statistics import mean

from activation import ROOT, TASKS, ARMS, base, trials
from check_trace import verification, metrics
from summarize22 import detail


def references(model, split, index):
    directory = base.ROOT / "runs" / model / split
    folders = [directory / f"r{r}" for r in (1, 2, 3)]
    if split == "train2":
        folders[0] = base.MODELS[model]["train2_r1_dir"]
    rows = [base.read(p / f"{index:02d}" / "cell.json") for p in folders]
    for row in rows:
        assert row["task"] == "swebench-pro/" + base.SPLITS[split]["tasks"][index-1]
        assert row["official_evaluation_performed"] and row["official_resolved"] is not None
    return rows


def save(name, rows):
    if not rows:
        return
    with (ROOT / name).open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def extract():
    cells, events, h0 = [], [], {}
    for job in trials():
        key = job.model, job.split, job.index
        if key not in h0:
            h0[key] = references(*key)
        marker = job.out / "cell.json"
        if not marker.exists():
            continue
        raw = base.read(marker)
        assert raw["task"] == h0[key][0]["task"]
        assert raw["model_key"] == job.model
        row = detail(raw, h0[key])
        row.update(branch=job.branch, origin="previous" if job.old else "new",
                   rate_limit=raw["rate_limit"], official=raw["official_evaluation_performed"])
        native = ROOT.parents[1] / row["native_run"]
        messages = base.read(native / "trajectories/000002-test.json")["trajectories"][0]["messages"]
        calls = verification(messages)
        row.update(metrics(calls))
        components = raw["components"]
        assert row["verify_attempts"] == components["attempts"].get("verify_changes", 0)
        assert row["verify_returns"] == components["success"].get("verify_changes", 0)
        cells.append(row)
        for call in calls:
            events.append({**job._asdict(), **call})
    return cells, events, h0


def summary(cells):
    ok = [r for r in cells if not r["issue"] and r["official"] and r["resolved"] is not None]
    for model in ("flash", "plus"):
        for arm in ARMS:
            group = [r for r in ok if r["model"] == model and r["branch"] == arm]
            if not group:
                continue
            new = [r for r in group if r["origin"] == "new"]
            stats = ("attempted", "successful", "verify_attempts", "verify_returns", "verify_executed",
                     "verify_pass", "verify_fail", "verify_incomplete", "verify_after_first", "verify_after_last")
            rates = {k+"_tasks": sum(bool(r[k]) for r in group) for k in stats}
            yield dict(model=model, branch=arm, n=len(group), new=len(new),
                       resolved=sum(r["resolved"] for r in group), final=sum(r["final"] for r in group),
                       delta_pp=round(mean(r["resolved"]-r["h0_mean"] for r in group)*100, 3),
                       delta_r23_pp=round(mean(r["resolved"]-(r["h0_r2"]+r["h0_r3"])/2 for r in group)*100, 3),
                       **rates, verify_calls=sum(r["verify_returns"] for r in group),
                       turns=round(mean(r["sdk_turns"] for r in group if r["sdk_turns"] is not None), 2)
                       if any(r["sdk_turns"] is not None for r in group) else None,
                       timeouts=sum(r["end"]=="timeout" for r in group),
                       max_turns=sum(r["end"]=="max_turns" for r in group),
                       minutes=round(mean(r["seconds"] for r in group)/60, 2),
                       new_cny=round(sum(r["estimated_cny"] or 0 for r in new), 6),
                       unpriced=sum(r["estimated_cny"] is None for r in new))


def main():
    cells, events, h0 = extract()
    save("cells59.csv", cells)
    save("verify_events.csv", events)
    save("groups59.csv", list(summary(cells)))
    save("h0_panel.csv", [dict(model=m, split=s, index=i, rep=n, task=r["task"],
                               resolved=r["official_resolved"], final=r["final_score"])
                          for (m,s,i), rows in h0.items() for n,r in enumerate(rows, 1)])
    new = [r for r in cells if r["origin"] == "new"]
    print("New", len(new), Counter(r["model"] for r in new), "old", len(cells)-len(new),
          "issues", sum(bool(r["issue"]) for r in cells), "direct verification calls", len(events),
          "estimated", round(sum(r["estimated_cny"] or 0 for r in new), 5))


if __name__ == "__main__":
    main()
