"""Read only completed native Step 0 outputs. No API requests or scoring."""

import argparse
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def pro_tests(role, verdict):
    """Read the verifier's required-test totals without recalculating its reward."""
    directory = verdict.get("regrade_artifacts", {}).get("directory")
    if not directory:
        return None
    trial = ROOT / "pro/artifacts" / role / Path(directory).name
    log = trial / "verifier/test-stdout.txt"
    if not log.is_file():
        return None
    values = dict(
        re.findall(r"^(Required tests(?: that passed)?): (\d+)", log.read_text(), re.MULTILINE)
    )
    if len(values) == 2:
        return {
            "passed": int(values["Required tests that passed"]),
            "total": int(values["Required tests"]),
        }
    return None


def estimated_cny(model, usage, peak_input):
    """Bailian Beijing list prices per million tokens, 2026-12-18."""
    if model == "qwen3.5-9b":
        return 0.0  # Local GPU, API cost only.
    if not usage["usage_entries"] or usage["usage_entries_missing_tokens"]:
        return None
    if model == "qwen3.5-35b-a3b":
        # A session total does not identify per-request price tiers.
        if not peak_input or peak_input > 128_000:
            return None
        return round((usage["input_tokens"] * 0.4 + usage["output_tokens"] * 3.2) / 1_000_000, 6)
    if model != "qwen3.8-flash":
        return None
    cached = usage["cache_read_tokens"]
    written = usage["cache_write_tokens"]
    uncached = usage["input_tokens"] - cached - written
    return round(
        (uncached * 0.8 + cached * 0.1 + written * 1.25 + usage["output_tokens"] * 2.7) / 1_000_000,
        6,
    )


def summarize(run):
    role = run.parent.name.split("-")[0]
    record = read(run / "trajectories/000002-test.json")
    (trajectory,) = record["trajectories"]
    messages = trajectory["messages"]
    latest = {m["type"]: m for m in messages}
    init = next((m["data"] for m in messages if m.get("subtype") == "init"), {})
    model = latest["RunConfig"]["config"]["llm"]["model_name"]
    pro = latest.get("SWEBenchProVerifier")
    verdict = pro or latest.get("SWEBenchVerifier", {})
    patch = pro or latest.get("SWEBenchPatch", {})
    applied = verdict.get("patch_successfully_applied")
    if pro and pro.get("patch_apply_exit") is not None:
        applied = pro["patch_apply_exit"] == 0
    result = latest.get("ResultMessage", {})
    usage = read(run / "end-summary.json")["usage"]["total"]
    models = trajectory["usage"].get("model_usage") or {}
    peak_input = max(
        (
            (m.get("usage") or {}).get("input_tokens", 0)
            for m in messages
            if m["type"] == "AssistantMessage"
        ),
        default=0,
    )
    tools = Counter(
        block["name"]
        for msg in messages
        if msg["type"] == "AssistantMessage"
        for block in msg["content"]
        if block["type"] == "ToolUseBlock"
    )
    tool_errors = sum(
        1
        for msg in messages
        if msg["type"] == "UserMessage"
        for block in msg["content"]
        if isinstance(block, dict) and block["type"] == "ToolResultBlock" and block.get("is_error")
    )
    return {
        "role": role,
        "model": model,
        "task": trajectory["task"]["task_id"],
        "snapshot": record["snapshot_id"],
        "status": trajectory["status"],
        "end": result.get("terminal_reason") or result.get("subtype") or trajectory["status"],
        "stop_reason": result.get("stop_reason"),
        "final_score": read(run / "result.json")["test_score"],
        "official_resolved": verdict.get("resolved"),
        "official_evaluation_performed": verdict.get(
            "official_evaluation_performed", "resolved" in verdict
        ),
        "tests": pro_tests(role, verdict) if pro else verdict.get("tests"),
        "patch_applied": applied,
        "empty_solution": not patch["model_patch"].strip() if "model_patch" in patch else None,
        "patch_bytes": patch.get("patch_bytes"),
        "loaded_plugins": [p["name"] for p in init.get("plugins", [])],
        "sdk_limits": {
            model: {k: row.get(k) for k in ("contextWindow", "maxOutputTokens")}
            for model, row in models.items()
        },
        "permission_denials": [d.get("tool_name") for d in result.get("permission_denials") or []],
        "turns": trajectory["usage"].get("num_turns"),
        "thinking_progress_events": sum(m.get("subtype") == "thinking_tokens" for m in messages),
        "tools": dict(tools),
        "tool_error_results": tool_errors,
        "seconds": float((run / "elapsed.txt").read_text()),
        "usage": {
            k: usage[k]
            for k in (
                "input_tokens",
                "output_tokens",
                "cache_read_tokens",
                "cache_write_tokens",
                "usage_entries_missing_tokens",
            )
        },
        "peak_assistant_input_tokens": peak_input,
        "estimated_api_cny": estimated_cny(model, usage, peak_input),
        "native_run": str(run.relative_to(ROOT)),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pro", action="store_true")
    root = ROOT / "pro" if parser.parse_args().pro else ROOT
    runs = [summarize(p.parent) for p in sorted((root / "runs").glob("*/*/elapsed.txt"))]
    report = {
        "component_probe": read(root / "evidence/components.json")["loaded"],
        "h0_only": all(r["snapshot"] == read(ROOT / "H0.json")["id"] for r in runs)
        if runs
        else None,
        "runs": runs,
        "completed": len(runs),
        "official_verdicts": sum(r["official_resolved"] is not None for r in runs),
        "estimated_api_cny": round(sum(r["estimated_api_cny"] for r in runs), 6)
        if runs and all(r["estimated_api_cny"] is not None for r in runs)
        else None,
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))
