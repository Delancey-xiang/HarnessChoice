"""Compare the two RQ1 menus on matched diagnosis, proposer and order."""

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

from report import COMPONENTS, PROPOSERS, costs, read


def pairs(root, *, train1=False):
    for role in "SL":
        for name, label in PROPOSERS.items():
            for i in range(1, 6):
                path = Path(name) / role / "ranks" / f"{i:02}.json"
                new = read(root / "rq1-paths" / path)
                if train1:
                    base = root.parent / "rq1-choice-realistic" if name == "ds" else root / name
                    old = read(base / "runs" / "shuffled_rank" / role / path.name)
                else:
                    old = read(root / "rq1" / path)
                fields = ["role", "sample", "order_presented", "mode", "model_returned"]
                if not train1:
                    fields.append("request_config")
                for field in fields:
                    if old[field] != new[field]:
                        raise ValueError(f"{path}: different {field}")
                row = dict(diagnosis=role, proposer=label, sample=i, order=old["order_presented"])
                for key, record in (("detailed", old), ("paths", new)):
                    row[key] = record["parsed"]["component_ranking"] if record["status"] == "ok" else []
                    row[key + "_status"] = record["status"]
                    row[key + "_error"] = record.get("error", "")
                    row[key + "_seconds"] = record["wall_seconds"]
                yield row


def distribution(rankings):
    return dict(valid=len(rankings), top1=Counter(r[0] for r in rankings),
                second=Counter(r[1] for r in rankings),
                mean_rank={c: round(sum(r.index(c) + 1 for r in rankings) / len(rankings), 3)
                           for c in COMPONENTS} if rankings else {})


def compare(rows):
    matched = [r for r in rows if r["detailed"] and r["paths"]]
    return dict(
        detailed=distribution([r["detailed"] for r in rows if r["detailed"]]),
        paths=distribution([r["paths"] for r in rows if r["paths"]]),
        paired=len(matched),
        paired_detailed=distribution([r["detailed"] for r in matched]),
        paired_paths=distribution([r["paths"] for r in matched]),
        same_top1=sum(r["detailed"][0] == r["paths"][0] for r in matched),
        same_ranking=sum(r["detailed"] == r["paths"] for r in matched),
    )


def write(root, *, train1=False):
    out = root / "rq1-paths"
    elapsed = int((out / "finished.txt").read_text()) - int((out / "started.txt").read_text())
    rows = list(pairs(root, train1=train1))
    data = dict(wall_seconds=elapsed, overall=compare(rows), groups={})
    for role in "SL":
        for name, label in PROPOSERS.items():
            group = compare([r for r in rows if r["diagnosis"] == role and r["proposer"] == label])
            group["usage"] = costs(out / name / role, name)
            data["groups"][f"{role} {label}"] = group
    data["estimated_cny"] = round(sum(g["usage"]["estimated_cny"] for g in data["groups"].values()), 6)
    (out / "comparison.json").write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    with (out / "comparison.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            writer.writerow({k: " / ".join(v) if isinstance(v, list) else v for k, v in row.items()})
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--train1", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    if args.train1:
        root = root.parent / "qwen-proposers-train1"
    result = write(root, train1=args.train1)
    print(result["overall"], result["wall_seconds"], result["estimated_cny"])
