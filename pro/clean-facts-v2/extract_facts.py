"""Offline Train20 H0 fact extraction. No model, tools, verifier or evaluation is started."""
import ast
import hashlib
import json
import re
from pathlib import Path

from timeline import ERROR, compact, ledger

HERE = Path(__file__).resolve().parent
MODELS = ("flash", "plus")
MODEL = re.compile(r"qwen(?:3\.[58]-[^\s\"'\])},:;]+)?", re.I)
HEADER = """SWE-bench Pro V2 Train 20 H0 | 20 tasks | model identity withheld
Official r1 passes: {first}/20 | 3-rep passes: {total}/60
Fixed budget: 80 turns / 3000s
Local timeline = r1 tool observations. @request->reply uses zero-based message indices.
Pre/post refers to the last Write/Edit with a non-error reply. Shell changes are not inferred.
Checks are recognized build/test/lint requests. Summaries can be filtered or incomplete. err counts SDK errors.
Official results are from separate grading after execution. Local and official tests may differ."""


def digest(data):
    return hashlib.sha256(data).hexdigest()


def load_run(root, model, train, slot, rep, task):
    if train == 2 and rep == 1:
        base = root / f"h0-train2-qwen35{model}/runs"
    else:
        base = root / f"stage1-h0-train20/runs/{model}/train{train}/r{rep}"
    folder = base / f"{slot:02}"
    cell = json.loads((folder / "cell.json").read_bytes())
    path = folder / Path(cell["native_run"]).name / "trajectories/000002-test.json"
    raw = path.read_bytes()
    (run,) = json.loads(raw)["trajectories"]
    (verifier,) = [m for m in run["messages"] if m["type"] == "SWEBenchProVerifier"]
    name = run["task"]["task_id"]
    if name.split("/")[-1] != task or verifier["task_id"] != name:
        raise ValueError(f"Task mismatch in {path}")
    if verifier["resolved"] not in (True, False):
        raise ValueError(f"No official result for {name}")
    source = dict(path=str(path.relative_to(root)), sha256=digest(raw),
                  resolved=bool(verifier["resolved"]))
    return run, verifier, source


def agent_end(messages):
    # The last SDK result gives the end state. Each result contributes its own turns.
    results = [m for m in messages if m["type"] == "ResultMessage"]
    if not results:
        return "unknown", "unknown"
    result = results[-1]
    state = result.get("subtype") or "unknown"
    if state == "success" and not result.get("is_error"):
        state = "end_turn"
    if state == "error_max_turns":
        state = "max_turns"
    turns = [m.get("num_turns") for m in results]
    return state, sum(turns) if None not in turns else "unknown"


def task_sections(question):
    pr, boundary, tail = question.partition("</pr_description>")
    intro, sep, rest = pr.split("<pr_description>")[-1].partition("## Requirements")
    requirements, split, interfaces = rest.partition("## New Interfaces")
    constraints = tail.partition("Constraints:")[2].strip()
    if not (boundary and sep and split and requirements.strip() and interfaces.strip() and constraints):
        raise ValueError("Unexpected Train20 task format, inspect section boundaries")
    return intro.strip(), requirements.strip(), interfaces.strip(), constraints


def interface_lines(interfaces):
    """Keep all declared names and types, in source order, without predicting missing symbols."""
    blocks = re.split(r"(?m)(?=^-\s+Path:)", interfaces)
    lines = []
    previous_path = ""
    for block in blocks:
        fields = {}
        for key, value in re.findall(r"(?m)^- (Path|Name|Type|Input|Output):[ \t]*(.*)$", block):
            fields.setdefault(key, value.strip().strip(chr(96)))
        if not fields.get("Name"):
            continue
        path = fields.get("Path", "")
        if path and path != previous_path:
            lines.append("  " + path)
            previous_path = path
        entry = "    " + fields["Name"] + " [" + fields.get("Type", "?") + "]"
        for field, tag in (("Input", "in"), ("Output", "out")):
            value = fields.get(field, "")
            if value.lower() not in ("", "n/a", "na", "none"):
                entry += f" {tag}={value}"
        lines.append(entry)
    if not lines:
        return interfaces.strip()
    result = "\n".join(lines)
    for name in re.findall(r"(?m)^- Name:[ \t]*(.*)$", interfaces):
        if name.strip().strip(chr(96)) not in result:
            raise ValueError(f"Lost interface name {name}")
    return result


def requirement_excerpt(text, budget):
    # Keep complete bullets, including the last one, without using scores or test names.
    items = [s.strip() for s in re.split(r"(?m)(?=^(?:[-*]|\d+[.)])\s+)", text) if s.strip()]
    if len(items) <= 2 or len(text) <= budget:
        return "\n".join(items)
    used = len(items[0]) + len(items[-1]) + 2
    end = 1
    while end < len(items)-1 and used + len(items[end]) + 1 <= budget:
        used += len(items[end]) + 1
        end += 1
    missed = len(items) - end - 1
    gap = [f"[... {missed} requirement(s) omitted ...]"] if missed else []
    return "\n".join([*items[:end], *gap, items[-1]])


def task_summary(question):
    intro, requirements, interfaces, constraints = task_sections(question)
    intro = re.sub(r"(?im)^(?:#+\s*|\*\*)?(?:Issue )?Title:?\s*", "", intro)
    title = next(line for line in intro.splitlines()
                 if line.strip() and line.strip() != "Problem Statement")
    summary = compact(title.strip("#* "), 200)
    names = interface_lines(interfaces)
    requirements = requirement_excerpt(requirements, max(640, 1250 - len(names)))
    return "\n".join(["Task summary: " + summary, "Requirements:", requirements,
                       "New Interfaces:", names, "Constraints:", constraints])


def official_outcome(path, passed):
    fields = dict(re.findall(r"^([A-Za-z ]+): (.*)$", (path/"test-stdout.txt").read_text(), re.M))
    required = f"{fields['Required tests that passed']}/{fields['Required tests']}"
    lines = ["Required tests passed: " + required]
    if passed:
        return lines
    tests = json.loads((path/"output.json").read_bytes())["tests"]
    statuses = {t["name"]: t["status"] for t in tests if t["status"] in ("FAILED", "ERROR")}
    missing = ast.literal_eval(fields["Missing tests"])
    lines[0] += f" | Missing tests: {len(missing)}"
    for name in missing:
        label = statuses.get(name, "no recorded result in output.json")
        lines.append(f"  [{label}] {name}")
    if not tests or set(missing) - set(statuses):
        for stream in ("stderr", "stdout"):
            log = (path / f"run-script-{stream}.txt").read_text(errors="replace")
            hits = [compact(line, 178) for line in log.splitlines()
                    if not re.match(r"\s*>?\s*\d+\s*\|", line) and
                    (ERROR.search(line.strip()) or re.search(
                        r"error TS\d+|undefined:|cannot use|compil|errors|failures|Get .+https?://|"
                        r"^(?:Tests|Test Suites):.*\b[1-9]\d* failed", line, re.I))]
            if hits:
                lines.extend([f"Run script {stream}:", *["  " + s for s in hits[:5]]])
                break
    return lines


def patch_summary(patch, passed):
    changes = []
    added = removed = 0
    for diff in re.split(r"^diff --git ", patch, flags=re.M)[1:]:
        name = diff.split("\n", 1)[0].split(" b/", 1)[1]
        hunks = diff.partition("\n@@")[2]
        a, r = hunks.count("\n+"), hunks.count("\n-")
        added += a
        removed += r
        stats = "binary" if "\nBinary files " in diff else f"+{a} / -{r}"
        changes.append(f"  {name} ({stats})")
    noun = "file" if len(changes) == 1 else "files"
    lines = [f"Final patch (r1): {len(changes)} {noun} changed, +{added} added / -{removed} removed",
             *changes]
    if patch and not passed:
        lines.append(patch[:1500].rstrip())
        if len(patch) > 1500:
            lines.append(f"... [truncated, total {len(patch)} chars]")
    return lines


def card(index, run, verifier, scores):
    task = run["task"]
    messages = run["messages"]
    state, turns = agent_end(messages)
    logs = Path(verifier["regrade_artifacts"]["directory"]) / "verifier"
    local, audit = ledger(messages, scores[0])
    audit.update(id=f"T{index:02}", task_id=task["task_id"], scores=scores,
                 state=state, turns=turns, question_sha256=digest(task["question"].encode()))
    reps = ", ".join(f"r{i}={'P' if score else 'F'}" for i, score in enumerate(scores, 1))
    score = f"Official score: r1={'PASS' if scores[0] else 'FAIL'} | 3-rep passes: {sum(scores)}/3 ({reps})"
    lines = [f"=== T{index:02} | {task['task_id'].split('/')[-1]} ===",
             task_summary(task["question"]), "",
             "Local execution (r1):", f"Agent end state (r1): {state} (num_turns={turns})", *local, "",
             *patch_summary(verifier["model_patch"], scores[0]), "",
             "Official verifier outcome (after execution):", score, *official_outcome(logs, scores[0])]
    return MODEL.sub("[REDACTED_MODEL]", "\n".join(lines)), audit


def bundle(root, model):
    cards, audit = [], []
    first = total = 0
    for train, listing in enumerate((root/"h0-train2-probe/train2.txt",
                                     root/"stage1-h0-train20/train3.txt"), 2):
        tasks = listing.read_text().splitlines()
        if len(tasks) != 10 or len(set(tasks)) != 10:
            raise ValueError(f"Invalid Train20 list {listing}")
        for slot, task in enumerate(tasks, 1):
            run, verifier, raw = load_run(root, model, train, slot, 1, task)
            sources = [raw]
            for rep in (2, 3):
                sources.append(load_run(root, model, train, slot, rep, task)[2])
            scores = [s["resolved"] for s in sources]
            first += scores[0]
            total += sum(scores)
            text, facts = card(len(cards)+1, run, verifier, scores)
            cards.append(text)
            audit.append(dict(sources=sources, **facts))
    return "\n\n".join([HEADER.format(first=first, total=total), *cards]) + "\n", audit


def render(root):
    outputs, audit = {}, {}
    for model in MODELS:
        text, audit[model] = bundle(root, model)
        outputs[model + "_train20_facts.txt"] = text
    if len({r["task_id"] for r in audit["flash"]}) != 20:
        raise ValueError("Non-unique Train20 task IDs")
    for a, b in zip(audit["flash"], audit["plus"]):
        if a["task_id"] != b["task_id"] or a["question_sha256"] != b["question_sha256"]:
            raise ValueError(f"Different paired task inputs at {a['id']}")
    outputs["audit.json"] = json.dumps(audit, ensure_ascii=False, indent=2) + "\n"
    return outputs


def main():
    if HERE.name != "clean-facts-v2":
        raise SystemExit("Run from a dedicated clean-facts-v2 directory only.")
    outputs = render(HERE.parent)
    # Exclusive creation prevents replacing v1, user files, symlinks or even a prior v2.
    if any((HERE/name).exists() or (HERE/name).is_symlink() for name in outputs):
        raise FileExistsError("Output exists. Use a fresh copy of clean-facts-v2.")
    for name, text in outputs.items():
        with (HERE/name).open("x", encoding="utf-8") as f:
            f.write(text)
        print(name, len(text), "characters", digest(text.encode()))


if __name__ == "__main__":
    main()
