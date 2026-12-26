"""Extract Train 20 H0 facts from archived trajectories and verifier logs."""

import argparse
import ast
import json
import re
from collections import Counter
from itertools import groupby
from pathlib import Path

ROOT = Path("/home/vipuser/swe-step0/pro")
STAGE = ROOT / "stage1-h0-train20"
LISTS = (ROOT / "h0-train2-probe/train2.txt", STAGE / "train3.txt")
MODEL = re.compile(r"""qwen(?:3\.[58]-[^\s"'\])},:;]+)?""", re.I)
DIAGNOSTIC = re.compile(
    r"(?<!\b0 )\b(?:error|fail(?:ed|ure)?|fatal|TLS|timeout|timed out|undefined)\b|"
    r"cannot (?:use|find)|exit (?:code|status) [1-9]|not found|no such file|\w+Error:", re.I)
CHECK = re.compile(
    r"\b(?:tsc|pytest|unittest|jest|vitest|test|build|check|type-?check|lint|eslint|"
    r"mypy|ruff|make|cargo|tox|compile|py_compile)\b", re.I)


def load_run(model, train, number, rep, task):
    base = STAGE / f"runs/{model}/train{train}/r{rep}"
    if train == 2 and rep == 1:
        base = ROOT / f"h0-train2-qwen35{model}/runs"
    directory = base / f"{number:02}"
    cell = json.loads((directory / "cell.json").read_text())
    native = directory / Path(cell["native_run"]).name
    archive = json.loads((native / "trajectories/000002-test.json").read_text())
    trajectory = archive["trajectories"][0]
    verifier = next(m for m in trajectory["messages"] if m["type"] == "SWEBenchProVerifier")
    task_id = trajectory["task"]["task_id"]
    if task_id.split("/")[-1] != task or verifier["task_id"] != task_id:
        raise ValueError(f"Task mismatch in {directory}, expected {task}")
    return trajectory, verifier


def agent_end(messages):
    result = next((m for m in reversed(messages) if m["type"] == "ResultMessage"), {})
    state = result.get("subtype") or "unknown"
    if state == "success" and not result.get("is_error"):
        state = "end_turn"
    elif state == "error_max_turns":
        state = "max_turns"
    return state, result.get("num_turns", "unknown")


def redact(text):
    return MODEL.sub("[REDACTED_MODEL]", text)


def excerpt(text, limit, collapse=False):
    clean = re.sub(r"\n(?:[ \t]*\n){2,}", "\n\n", text) if collapse else text
    if len(clean) <= limit:
        return clean.rstrip()
    return f"{clean[:limit].rstrip()}\n... [truncated, total {len(text)} chars]"


def clip(text, width):
    text = " ".join(redact(text).split())
    if len(text) <= width:
        return text
    return text[:width * 2 // 3 - 3] + "..." + text[-(width // 3):]


def diagnostics(path):
    for stream in ("stderr", "stdout"):
        log = (path / f"run-script-{stream}.txt").read_text(errors="replace")
        hits = []
        for line in log.splitlines():
            if re.match(r"\s*>?\s*\d+\s*\|", line):
                continue
            if DIAGNOSTIC.search(line) or re.search("compil|errors|failures", line, re.I):
                hits.append("  " + clip(line, 178))
                if len(hits) == 5:
                    break
        if hits:
            return [f"Run script {stream}:", *hits]
    return []


def outcome(path, passed):
    log = (path / "test-stdout.txt").read_text()
    fields = dict(re.findall(r"^([A-Za-z ]+): (.*)$", log, re.M))
    ratio = f"{fields['Required tests that passed']}/{fields['Required tests']}"
    if passed:
        return [f"Required tests passed: {ratio}"]
    tests = json.loads((path / "output.json").read_text())["tests"]
    failed = {t["name"] for t in tests if t["status"] in {"FAILED", "ERROR"}}
    missing = ast.literal_eval(fields["Missing tests"])
    lines = [f"Required tests passed: {ratio} | Passed tests: {fields['Passed tests']} "
             f"| Missing tests: {len(missing)}"]
    for name in missing:
        label = "FAILED" if name in failed else "no recorded result in output.json"
        lines.append(f"  [{label}] {name}")
    if not tests or set(missing) - failed:
        lines.extend(diagnostics(path))
    return lines


def bash_status(result):
    if not result:
        return True, "no result"
    content = result.get("content") or ""
    if isinstance(content, list):
        content = "\n".join(part.get("text", "") for part in content)
    content = re.sub(r"\x1b\[[0-9;]*m", "", content)
    if re.search(r"(?:moved to|running in) (?:the )?background", content, re.I):
        delay = re.search(r"(\d+s) timeout", content)
        status = "is_error: backgrounded" if result.get("is_error") else "backgrounded"
        return True, status + (f" after {delay[1]}" if delay else "")
    lines = [s.strip(" =") for s in content.splitlines()]
    errors = [s for s in lines if DIAGNOSTIC.search(s)]
    if result.get("is_error"):
        return True, "is_error: " + clip(" ".join(errors[:2]) or content, 65)
    if errors:
        return True, clip(errors[0], 75)
    summary = next((s for s in reversed(lines) if re.search(r"\b(passed|success|ok)\b", s, re.I)), "")
    return False, clip(summary, 70) or ("no error reported" if content else "no output")


def key_commands(commands, limit):
    ranked = []
    for index, (cmd, group) in enumerate(groupby(commands, key=lambda item: item[0])):
        issues, statuses = zip(*(status for _, status in group))
        repeat = f" (x{len(statuses)})" if len(statuses) > 1 else ""
        detail = clip(" / ".join(dict.fromkeys(statuses)), 76)
        priority = 2 * bool(CHECK.search(cmd)) + 2 * any(issues)
        priority += bool(re.search(r"\bgit\s", cmd))
        line = f"  {clip(cmd, 154 - len(repeat) - len(detail))}{repeat} -> {detail}"
        ranked.append((-priority, index, line))
    selected = sorted(sorted(ranked)[:limit], key=lambda item: item[1])
    return [f"Key Bash commands (showing {len(selected)} of {len(commands)}):",
            *(line for _, _, line in selected)]


def ledger(messages, passed):
    uses, results = [], {}
    notified = 0
    for msg in messages:
        kind = msg["type"]
        if kind == "TaskNotificationMessage":
            notified += 1
        if kind not in ("AssistantMessage", "UserMessage") or not isinstance(msg["content"], list):
            continue
        for block in msg["content"]:
            if kind == "AssistantMessage" and block["type"] == "ToolUseBlock":
                uses.append(block)
            elif kind == "UserMessage" and block["type"] == "ToolResultBlock":
                results[block["tool_use_id"]] = block

    counts, errors = Counter(), Counter()
    files, commands = {}, []
    for use in uses:
        name, args = use["name"], use["input"]
        result = results.get(use["id"], {})
        counts[name] += 1
        if result.get("is_error"):
            errors[name] += 1
        if name in ("Write", "Edit"):
            files[args["file_path"]] = None
        elif name == "Bash":
            commands.append((args["command"], bash_status(result)))
    names = ["Bash", "Read", "Glob", "Grep", "Write", "Edit", "Agent"]
    summary = []
    for name in names + sorted(counts.keys() - set(names)):
        summary.append(f"{name}={counts[name]} (err={errors[name]})")
    summary.append(f"TaskNotifications={notified}")
    paths = ", ".join(list(files)[:15]) or "none"
    if len(files) > 15:
        paths += f" (+{len(files) - 15} more)"
    return ["Tools: " + ", ".join(summary), f"Modified files ({len(files)}): {paths}",
            *key_commands(commands, 4 if passed else 10)]


def patch_summary(patch, passed):
    changes = []
    additions = deletions = 0
    for diff in re.split(r"^diff --git ", patch, flags=re.M)[1:]:
        name = diff.split("\n", 1)[0].split(" b/", 1)[1]
        hunks = diff.partition("\n@@")[2]
        added, removed = hunks.count("\n+"), hunks.count("\n-")
        additions += added
        deletions += removed
        stats = "binary" if "\nBinary files " in diff else f"+{added} / -{removed}"
        changes.append(f"  {name} ({stats})")
    noun = "file" if len(changes) == 1 else "files"
    stats = f"+{additions} added / -{deletions} removed"
    lines = [f"Final patch (r1): {len(changes)} {noun} changed, {stats}", *changes]
    if not passed and patch:
        lines.append(excerpt(patch, 1500))
    return lines


def card(index, trajectory, verifier, scores):
    task, messages = trajectory["task"], trajectory["messages"]
    state, turns = agent_end(messages)
    path = Path(verifier["regrade_artifacts"]["directory"]) / "verifier"
    passed = scores[0]
    reps = ", ".join(f"r{i}={'P' if score else 'F'}" for i, score in enumerate(scores, 1))
    lines = [
        f"=== T{index:02} | {task['task_id'].split('/')[-1]} ===",
        f"Official score: r1={'PASS' if passed else 'FAIL'} | 3-rep passes: {sum(scores)}/3 ({reps})",
        f"Agent end state (r1): {state} (num_turns={turns})",
        "", "Task summary:", excerpt(task["question"], 1400, collapse=True),
        "", "Official verifier outcome (r1):", *outcome(path, passed),
        "", "Tool usage (r1):", *ledger(messages, passed),
        "", *patch_summary(verifier["model_patch"], passed),
    ]
    return "\n".join(lines)


def bundle(model):
    cards = []
    official = total = timeouts = 0
    for train, path in enumerate(LISTS, 2):
        tasks = path.read_text().splitlines()
        if len(tasks) != 10:
            raise ValueError(f"Expected 10 tasks in {path}")
        for number, task in enumerate(tasks, 1):
            runs = [load_run(model, train, number, r, task) for r in (1, 2, 3)]
            scores = [v["resolved"] for _, v in runs]
            official += scores[0]
            total += sum(scores)
            state, _ = agent_end(runs[0][0]["messages"])
            timeouts += "timeout" in state.lower()
            cards.append(card(len(cards) + 1, *runs[0], scores))
    header = ("SWE-bench Pro V2 Train 20 H0 | 20 tasks | model identity withheld\n"
              f"Official r1 passes: {official}/20 | 3-rep passes: {total}/60\n"
              "Fixed budget: 80 turns / 3000s")
    return redact("\n\n".join([header, *cards]) + "\n"), official, total, timeouts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, required=True)
    out = parser.parse_args().out_dir
    out.mkdir(parents=True, exist_ok=True)
    for model in ("flash", "plus"):
        text, official, total, timeouts = bundle(model)
        path = out / f"{model}_train20_facts.txt"
        hits = text.lower().count("qwen")
        path.write_text(text, encoding="utf-8")
        print(f"{path.name}: {len(text)} chars, ~{len(text) // 4} tokens, "
              f"r1={official}/20, 3-rep={total}/60, r1 agent timeouts={timeouts}, redaction hits={hits}")


if __name__ == "__main__":
    main()
