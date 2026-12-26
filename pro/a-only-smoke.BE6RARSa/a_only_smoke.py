"""One real-SDK smoke session for two staggered background subagents."""

import argparse
import asyncio
import json
from collections.abc import Mapping
from importlib.metadata import version
from pathlib import Path
from time import monotonic

from flashrsi._records import _trajectory_record
from flashrsi.agents.claude_code import ClaudeCode
from flashrsi.core import Snapshot

MODEL = "qwen3.8-flash"
BASE_URL = "https://dashscope.aliyuncs.com/apps/anthropic"
AGENTS = {
    "alpha": """---
name: alpha
description: Return the alpha marker immediately for the smoke test.
model: inherit
---
Return exactly ALPHA_READY. Do not call tools.
""",
    "beta": """---
name: beta
description: Return the beta marker after the alpha acknowledgement.
model: inherit
tools: Bash
---
Run exactly this Bash command once:
  while [ ! -f alpha.ack ]; do sleep 1; done; sleep 12
When it exits, return exactly BETA_READY.
""",
}
PROMPT = """This is a smoke test of notifications for two background subagents.
Launch flashrsi:alpha and flashrsi:beta in the same initial turn using two Agent
calls, with run_in_background true for both. Pass no model override. Let alpha
report ALPHA_READY immediately and beta wait for alpha.ack before reporting
BETA_READY. End the initial turn with DISPATCHED so notifications can arrive.
Do not poll or await either task manually.

When the ALPHA_READY completion notification arrives, use Bash to create
alpha.ack with the command `touch alpha.ack`, then end that turn with the exact
text A_ONLY_ALPHA_ACK. When the BETA_READY completion notification arrives, end
its separate turn with the exact text A_ONLY_BETA_ACK.
"""


def _write(path, value):
    with path.open("x") as stream:
        json.dump(value, stream, indent=2, ensure_ascii=False, default=dict)
        stream.write("\n")


def summarize(trace):
    starts = {}
    completions = []
    turns = []
    pending = []
    models = {"parent": set(), "child": set()}
    for message in trace.messages:
        kind = message["type"]
        if kind == "TaskStartedMessage" and message.get("task_type") == "local_agent":
            starts[message["task_id"]] = {
                "agent": message["data"].get("subagent_type"),
                "background": message["data"].get("is_backgrounded"),
            }
        elif kind == "TaskNotificationMessage" and message["task_id"] in starts:
            completions.append({"id": message["task_id"], "status": message["status"]})
            pending.append(("notification", message["task_id"]))
        elif kind == "AssistantMessage":
            role = "child" if message.get("parent_tool_use_id") else "parent"
            models[role].add(message["model"])
            if role == "parent":
                for block in message["content"]:
                    if block["type"] == "TextBlock":
                        for marker in ("A_ONLY_ALPHA_ACK", "A_ONLY_BETA_ACK"):
                            if marker in block["text"]:
                                pending.append(("ack", marker))
        elif kind == "ResultMessage":
            turns.append({"events": pending, "rounds": message.get("num_turns"),
                          "is_error": message["is_error"]})
            pending = []
    return {
        "status": trace.status,
        "error": trace.error_message,
        "starts": starts,
        "completions": completions,
        "turn_results": turns,
        "models": {role: sorted(values) for role, values in models.items()},
        "usage": dict(trace.usage),
    }


def passed(summary):
    ack_turn = {}
    notified = {}
    for i, turn in enumerate(summary["turn_results"]):
        for kind, value in turn["events"]:
            if kind == "notification":
                name = summary["starts"][value]["agent"].rsplit(":", 1)[-1]
                notified[name] = i
            else:
                ack_turn[value] = i
    usage = summary["usage"]
    return (
        summary["status"] == "finished"
        and len(summary["starts"]) == 2
        and all(s["background"] is True for s in summary["starts"].values())
        and len({c["id"] for c in summary["completions"] if c["status"] == "completed"}) == 2
        and summary["models"] == {"parent": [MODEL], "child": [MODEL]}
        and all(not t["is_error"] for t in summary["turn_results"])
        and all(
            name in notified and marker in ack_turn and notified[name] <= ack_turn[marker]
            for name, marker in (("alpha", "A_ONLY_ALPHA_ACK"), ("beta", "A_ONLY_BETA_ACK"))
        )
        and ack_turn["A_ONLY_ALPHA_ACK"] < ack_turn["A_ONLY_BETA_ACK"]
        and all(usage.get(key, 0) > 0 for key in ("num_turns", "input_tokens", "output_tokens"))
    )


async def main(args):
    if not args.check:
        (args.output / "started").touch(exist_ok=False)
    agent = ClaudeCode({
        "llm": {
            "model_name": MODEL,
            "base_url": BASE_URL,
            "api_key": "offline" if args.check else args.key_file.read_text().strip(),
            "max_retries": 0,
        },
        "tools": ["Agent", "Bash"],
        "allowed_tools": ["Agent", "Bash"],
        "max_turns": 12,
        "timeout": 150,
    })
    agent.update(Snapshot.load(args.baseline))
    agent.set_scope({"agent": "rw"})
    baseline = agent.snapshot
    with baseline.check_out() as directory:
        for name, body in AGENTS.items():
            path = directory / "agents" / f"{name}.md"
            path.parent.mkdir(exist_ok=True)
            path.write_text(body)
        candidate = baseline.commit(directory)
    changed = baseline.changed_paths(candidate)
    assert changed == ("agents/alpha.md", "agents/beta.md"), changed
    agent.update(candidate)
    print(f"SDK {version('claude-agent-sdk')} · {MODEL} · {', '.join(changed)}", flush=True)
    if args.check:
        return

    candidate.save(args.output / "snapshot.json")
    work = args.output / "work"
    work.mkdir()
    began = monotonic()
    trace = await agent.run(PROMPT, working_dir=work)
    _write(args.output / "trajectory.json", _trajectory_record(trace))
    summary = summarize(trace)
    summary["seconds"] = round(monotonic() - began, 2)
    summary["changed_paths"] = changed
    summary["passed"] = passed(summary)
    _write(args.output / "summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    if not summary["passed"]:
        raise SystemExit("Smoke acceptance conditions did not pass")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--key-file", required=True, type=Path)
    parser.add_argument("--check", action="store_true")
    asyncio.run(main(parser.parse_args()))
