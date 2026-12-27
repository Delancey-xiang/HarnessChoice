"""Read-only cross-check for the frozen server batch, including the v1 preflight snapshot."""
from collections import Counter
from pathlib import Path
import hashlib
import json
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def sha(data):
    return hashlib.sha256(data).hexdigest()


def require(value, where):
    if not value:
        raise ValueError("Check failed: " + str(where))


def verify_untouched():
    original = json.loads((HERE/"baseline.json").read_bytes())
    old = {str(p.relative_to(ROOT)) for p in (ROOT/"clean-facts-v1").rglob("*") if p.is_file()}
    require(old == {n for n in original if n.startswith("clean-facts-v1/")}, "v1 file list")
    for name, info in original.items():
        path = ROOT/name
        require(sha(path.read_bytes()) == info["sha256"], name)
        require(path.stat().st_mtime_ns == info["mtime_ns"], name)
    return len(original)


def check_archive(item):
    runs = []
    for rep, source in enumerate(item["sources"]):
        raw = (ROOT/source["path"]).read_bytes()
        require(sha(raw) == source["sha256"], source["path"])
        (run,) = json.loads(raw)["trajectories"]
        require(run["task"]["task_id"] == item["task_id"], source["path"])
        (v,) = [msg for msg in run["messages"] if msg["type"] == "SWEBenchProVerifier"]
        require(bool(v["resolved"]) == item["scores"][rep], source["path"])
        if rep == 0:
            runs.append(run)
    require(len(item["sources"]) == 3, item["id"])
    return runs[0]


def main():
    if HERE.name != "clean-facts-v2":
        raise ValueError("Run from the isolated v2 directory on the archive host.")
    data = json.loads((HERE/"audit.json").read_bytes())
    totals = Counter()
    sizes = {}
    for model in ("flash", "plus"):
        filename = f"{model}_train20_facts.txt"
        v1 = (ROOT/"clean-facts-v1"/filename).read_text()
        v2 = (HERE/filename).read_text()
        sizes[model] = dict(v1=len(v1), v2=len(v2), sha256=sha(v2.encode()))
        require(not re.search("qwen|GENERAL HARNESS FIX|ranked harness interventions", v2, re.I),
                model + " unintended identifiers or recommendations")
        old, new = [re.split(r"(?m)(?=^=== T\d\d )", s)[1:] for s in (v1, v2)]
        require(len(old) == len(new) == len(data[model]) == 20, model)
        for i, (before, after, item) in enumerate(zip(old, new, data[model]), 1):
            name = f"{model} T{i:02}"
            require(item["id"] == f"T{i:02}", name)
            for pattern in (r"^=== T.*", r"^Official score:.*", r"^Agent end state \(r1\): \S+",
                            r"^Required tests passed: \d+/\d+", r"^Final patch.*"):
                hits = re.findall(pattern, before, re.M)
                require(len(hits) == 1 and hits == re.findall(pattern, after, re.M), (name, pattern))
            for card in (before, after):
                row = re.search(r"^Tools: (.*)", card, re.M)[1]
                require(all((item["uses"].get(n, 0), item["errors"].get(n, 0)) == (int(c), int(e))
                            for n, c, e in re.findall(r"(\w+)=(\d+) \(err=(\d+)\)", row)), name)
            run = check_archive(item)
            turns = run["usage"]["num_turns"]
            require(item["turns"] == turns, name + " audit turns")
            require(f"Agent end state (r1): {item['state']} (num_turns={turns})" in after.splitlines(),
                    name + " card turns")
            question = run["task"]["question"]
            task = after.split("Local execution (r1):")[0]
            require(question.split("Constraints:")[-1].strip() in task, name + " constraints")
            symbols = re.findall(r"(?m)^- Name:[ \t]*(.*)$", question.split("## New Interfaces")[1])
            require(all(s.strip().strip(chr(96)) in task.split("New Interfaces:")[1] for s in symbols),
                    name + " interfaces")
            require(after.index("Local Bash timeline") < after.index("Official verifier outcome"), name)
            totals["explicit_interface_cards"] += bool(symbols)
            msgs = run["messages"]
            uses = [(k,b) for k,m in enumerate(msgs) if m["type"] == "AssistantMessage"
                    for b in m["content"] if b["type"] == "ToolUseBlock"]
            replies = {b["tool_use_id"]:(k,b) for k,m in enumerate(msgs) if m["type"] == "UserMessage"
                       and isinstance(m["content"], list) for b in m["content"] if b["type"] == "ToolResultBlock"}
            require(Counter(b["name"] for _,b in uses) == item["uses"], name)
            require(not item["missing_results"] and all(b["id"] in replies for _,b in uses), name)
            edits = [(k,replies[b["id"]][0]) for k,b in uses if b["name"] in ("Edit","Write")
                     and not replies[b["id"]][1].get("is_error")]
            last = list(max(edits, key=lambda pair:pair[1])) if edits else None
            require(last == item["last_edit"], name + " edit")
            bash = [(k,replies[b["id"]][0]) for k,b in uses if b["name"] == "Bash"]
            require(bash == [(r["index"], r["reply"]) for r in item["bash"]], name + " Bash")
            shown = [int(k) for k in re.findall(r"(?m)^  @(\d+)->", after)]
            require(shown == item["selected"] == sorted(shown), name + " selection")
            checks = [r for r in item["bash"] if r["check"]]
            require(all(r["index"] in shown for r in checks[-3:]), name + " tail")
            for r in item["bash"]:
                if r["index"] in shown:
                    require(f"@{r['index']}->{r['reply']} " in after and r["detail"] in after, name)
            if last:
                n = sum(r["index"] > last[1] for r in checks)
                require(f"Post-last-edit checks: {n} of {len(checks)} detected checks" in after, name)
            totals.update(cards=1, archives=3, uses=len(uses), bash=len(bash), shown=len(shown),
                          checks=len(checks), checks_in_reserved_tail=min(3,len(checks)))
        for event in (["1195->1196", "1172->1173", "1207->1210", "PASS (local package)",
                       "undefined: keystore.KeyType", "Required tests passed: 0/2"]
                      if model == "flash" else ["1542->1543", "1544->1547", "Required tests passed: 2/2"]):
            require(event in new[2], (model, "T03", event))
        for event in (["197 passed, 1 skipped, 20 deselected", "ABORTED", "progress only [ 60%]"]
                      if model == "flash" else ["14947->14950", "14964->14967", "15655->15658",
                                              'not proxy and not pac', "202 passed, 1 skipped, 13 deselected"]):
            require(event in new[14], (model, "T15", event))
    print(json.dumps(dict(verified=dict(totals), untouched=verify_untouched(), bundles=sizes), indent=2))


if __name__ == "__main__":
    main()
