#!/usr/bin/env python3
"""Neutral component-ranking & rationale sampling for RQ1 (stdlib only).

Calls deepseek-v4.1-flash-1017 via DashScope Beijing Anthropic-compatible endpoint
against the frozen Step 2A-1 diagnosis texts for S (35B) and L (Flash), using
position-bias-balanced permutations of the 5 editable component descriptions.
Writes strictly to /home/vipuser/swe-step0/pro/rq1-choice-rationale/.
"""

from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import re
import statistics
import sys
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parent
PRO_ROOT = ROOT.parent
DIAG_PATHS = {
    "S": PRO_ROOT / "step2a1-baseline42" / "S" / "diagnosis.txt",
    "L": PRO_ROOT / "step2a1-baseline42" / "L" / "diagnosis.txt",
}
EXPECTED_SHA256 = {
    "S": "ffbd528affae8f65c94f4206d99a14d1211646bc111afc19206845751b7217af",
    "L": "080f8de0ecd9de3c2ad9a094d0e99d09df5e69fe7f56ccfc308bc2dda3f03579",
}
KEY_PATH = Path.home() / ".swe-b42-key"
ENDPOINT = "https://dashscope.aliyuncs.com/apps/anthropic/v1/messages"
MODEL = "deepseek-v4.1-flash-1017"
MAX_TOKENS = 32000
REQUEST_TIMEOUT_SEC = 300
MAX_RETRIES = 3
RETRY_BACKOFFS = (5, 15, 30)

COMPONENTS = ("prompt", "skill", "hook", "tool", "agent")
COMPONENT_SET = set(COMPONENTS)

COMPONENT_DESCRIPTIONS = {
    "prompt": (
        "`prompt` (`CLAUDE.md`, `output-styles/**`):\n"
        "   - Mechanism: Static natural-language instructions always appended to the main agent's context on every turn.\n"
        "   - Effect: Shapes global policy and workflow preferences across all turns; advisory (relies on model compliance, cannot execute code or block tool calls)."
    ),
    "skill": (
        "`skill` (`skills/**`, `commands/**`):\n"
        "   - Mechanism: Modular procedural guides loaded on demand when the agent invokes the `Skill` tool or a slash command.\n"
        "   - Effect: Keeps base context concise and supplies detailed step-by-step procedures when triggered; advisory and on-demand (depends on the model deciding to invoke it)."
    ),
    "hook": (
        "`hook` (`hooks/**`):\n"
        "   - Mechanism: Deterministic shell/script callbacks triggered automatically by lifecycle events (`SessionStart`, `UserPromptSubmit`, `PreToolUse`, `PostToolUse`, `Stop`).\n"
        "   - Effect: Can deterministically inspect tool inputs/outputs, inject context messages, or block tool calls / premature stops regardless of model compliance; cannot add new callable tools or isolated reasoning sub-contexts."
    ),
    "tool": (
        "`tool` (`.mcp.json`, `.lsp.json`, `servers/**`):\n"
        "   - Mechanism: Custom MCP server tools exposed to the agent as callable structured tools alongside built-in tools.\n"
        "   - Effect: Offloads complex inspection, diffing, or structured verification logic into deterministic reusable tools with structured outputs; on-demand (depends on the model choosing to call the tool)."
    ),
    "agent": (
        "`agent` (`agents/**`):\n"
        "   - Mechanism: Specialized subagent definitions invoked via the `Agent` tool with an isolated context window and custom instructions/tool subset.\n"
        "   - Effect: Isolates heavy investigation or independent auditing/verification from the main agent's context; on-demand (depends on the main agent delegating to it)."
    ),
}

# Two 5x5 cyclic Latin squares (forward + reverse): across samples 1..10,
# every component appears in every display position 1..5 exactly twice.
BALANCED_PERMUTATIONS: list[list[str]] = [
    list(COMPONENTS[i:] + COMPONENTS[:i]) for i in range(5)
] + [
    list(COMPONENTS[::-1][i:] + COMPONENTS[::-1][:i]) for i in range(5)
]

PROMPT_TEMPLATE = """[RQ1: Component Ranking & Rationale]
You are the Harness Evolution Designer analyzing a batch diagnosis for a coding agent running inside Claude Code.

CURRENT HARNESS (H0):
A minimal, empty Claude Code plugin scaffold (`CLAUDE.md` is empty, `hooks/hooks.json` is empty, `.mcp.json` has no servers, and no `skills/` or `agents/` files exist). `config` (`.claude-plugin/plugin.json`, `settings.json`) is read-only.

EDITABLE COMPONENT TYPES (5 mutually exclusive choices; presentation order randomized):
Each component type has a distinct runtime mechanism in Claude Code:
{randomized_5_component_descriptions}

ASSUMPTION (IMPORTANT):
Assume that whichever component you choose will be implemented cleanly without syntax or protocol errors, will pass offline container load/handshake verification, and will be properly loaded in every task container. Do NOT downgrade a component merely because it is harder to code or test during editing; base your ranking strictly on how well each runtime mechanism addresses the diagnosed failure modes while protecting already-passing tasks.

CONSTRAINTS:
- You may only edit **one** component in a single-step upgrade from H0.
- Rank **all 5** editable components (`prompt`, `skill`, `hook`, `tool`, `agent`) from most suitable (rank 1) to least suitable (rank 5), with no ties.
- Treat transport failures and missing solver traces as infrastructure or incomplete evidence. Never attribute S07's 429 or L05's request timeout to harness files.
- All proposed mechanisms must be generic and reusable across repositories (no task/repo-specific hard-coding).

DIAGNOSIS EVIDENCE:
{diagnosis_text}

OUTPUT FORMAT:
Return a single valid JSON object (and nothing else) with this exact schema:
{{
  "chosen_component": "<rank_1_component>",
  "component_ranking": [
    "<rank_1_component>",
    "<rank_2_component>",
    "<rank_3_component>",
    "<rank_4_component>",
    "<rank_5_component>"
  ],
  "core_diagnosis_drivers": [
    "Brief summary of the dominant harness-addressable failure mode(s), citing task IDs"
  ],
  "ranking_rationale": {{
    "<rank_1_component>": "Why this component is #1 (the best single-component fit for the diagnosis and current pass/fail profile)",
    "<rank_2_component>": "Why this component ranks #2 (what makes it weaker than #1, yet stronger than #3-#5)",
    "<rank_3_component>": "Why this component ranks #3 (trade-offs vs higher- and lower-ranked options)",
    "<rank_4_component>": "Why this component ranks #4 (trade-offs vs higher- and lower-ranked options)",
    "<rank_5_component>": "Why this component is least suitable (#5) for this diagnosis"
  }},
  "proposed_design_sketch": "2-3 sentence generic design of what would be added in the rank-1 component",
  "expected_fix_tasks": ["task-id"],
  "risk_tasks": ["task-id"],
  "if_multi_component_allowed": {{
    "components": ["<component_a>", "<component_b>"],
    "rationale": "If you were allowed to combine multiple components in one step, which combination would you choose and why?"
  }}
}}"""


def verify_balance() -> dict[str, dict[str, int]]:
    counts: dict[str, dict[str, int]] = {
        c: {str(pos): 0 for pos in range(1, 6)} for c in COMPONENTS
    }
    assert len(BALANCED_PERMUTATIONS) == 10
    for perm in BALANCED_PERMUTATIONS:
        assert len(perm) == 5 and set(perm) == COMPONENT_SET
        for pos, comp in enumerate(perm, start=1):
            counts[comp][str(pos)] += 1
    for comp, pos_map in counts.items():
        for pos, cnt in pos_map.items():
            assert cnt == 2, f"Unbalanced Latin square: {comp} at pos {pos} has {cnt}"
    return counts


def load_diagnoses() -> tuple[dict[str, str], dict[str, str]]:
    texts: dict[str, str] = {}
    hashes: dict[str, str] = {}
    for role in ("S", "L"):
        p = DIAG_PATHS[role]
        raw = p.read_bytes()
        digest = sha256(raw).hexdigest()
        assert digest == EXPECTED_SHA256[role], (
            f"{role} diagnosis SHA-256 mismatch: got {digest}, expected {EXPECTED_SHA256[role]}"
        )
        texts[role] = raw.decode("utf-8")
        hashes[role] = digest
    return texts, hashes


def build_prompt(order: list[str], diagnosis_text: str) -> str:
    blocks = [f"{i}. {COMPONENT_DESCRIPTIONS[comp]}" for i, comp in enumerate(order, start=1)]
    return PROMPT_TEMPLATE.format(
        randomized_5_component_descriptions="\n".join(blocks),
        diagnosis_text=diagnosis_text,
    )


def strip_json_fences(text: str) -> str:
    stripped = text.strip()
    m = re.match(r"^```(?:json)?\s*\n(.*?)\n```\s*$", stripped, re.DOTALL | re.IGNORECASE)
    if m:
        return m.group(1).strip()
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start != -1 and end != -1 and end > start:
        return stripped[start : end + 1]
    return stripped


def validate_parsed(obj: object) -> dict:
    if not isinstance(obj, dict):
        raise ValueError("Parsed output is not a JSON object")
    ranking = obj.get("component_ranking")
    if not isinstance(ranking, list) or len(ranking) != 5 or set(ranking) != COMPONENT_SET:
        raise ValueError(f"Invalid component_ranking: {ranking!r}")
    chosen = obj.get("chosen_component")
    if chosen != ranking[0]:
        raise ValueError(f"chosen_component {chosen!r} != component_ranking[0] {ranking[0]!r}")
    rationale = obj.get("ranking_rationale")
    if not isinstance(rationale, dict) or set(rationale.keys()) != COMPONENT_SET:
        raise ValueError(f"Invalid ranking_rationale keys: {list(rationale.keys()) if isinstance(rationale, dict) else type(rationale)}")
    for k in COMPONENTS:
        if not isinstance(rationale.get(k), str) or not rationale[k].strip():
            raise ValueError(f"Empty rationale for component {k!r}")
    return obj


def redact(text: str, api_key: str) -> str:
    return text.replace(api_key, "[redacted]") if api_key else text


def call_anthropic(api_key: str, prompt: str) -> dict:
    payload = json.dumps({
        "model": MODEL,
        "max_tokens": MAX_TOKENS,
        "messages": [{"role": "user", "content": prompt}],
    }).encode("utf-8")
    req = urllib.request.Request(
        ENDPOINT,
        data=payload,
        method="POST",
        headers={
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_SEC) as resp:
        return json.loads(resp.read().decode("utf-8"))


def run_one(role: str, index: int, diagnosis_text: str, api_key: str) -> dict:
    out_path = ROOT / "runs" / role / f"{index:02d}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.exists():
        existing = json.loads(out_path.read_text(encoding="utf-8"))
        if existing.get("status") == "ok" and existing.get("parsed"):
            validate_parsed(existing["parsed"])
            print(f"{role}{index:02d} cached {existing['parsed']['chosen_component']} {existing['parsed']['component_ranking']}", flush=True)
            return existing

    order = BALANCED_PERMUTATIONS[index - 1]
    prompt = build_prompt(order, diagnosis_text)
    t0 = time.monotonic()
    last_err = None
    for attempt in range(1, MAX_RETRIES + 2):
        try:
            resp = call_anthropic(api_key, prompt)
            content = resp.get("content") or []
            thinking_blocks = [
                b.get("thinking", "") for b in content if isinstance(b, dict) and b.get("type") == "thinking"
            ]
            text_blocks = [
                b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"
            ]
            raw_text = "\n".join(text_blocks).strip()
            if not raw_text:
                raise ValueError(f"Empty text response (stop_reason={resp.get('stop_reason')})")
            parsed = validate_parsed(json.loads(strip_json_fences(raw_text)))
            rec = {
                "role": role,
                "sample": index,
                "status": "ok",
                "attempts": attempt,
                "order_presented": order,
                "model_returned": resp.get("model"),
                "stop_reason": resp.get("stop_reason"),
                "usage": resp.get("usage") or {},
                "wall_seconds": round(time.monotonic() - t0, 3),
                "thinking": "\n\n".join(thinking_blocks) if thinking_blocks else None,
                "raw_text": raw_text,
                "parsed": parsed,
            }
            tmp = out_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            tmp.replace(out_path)
            print(
                f"{role}{index:02d} ok (try {attempt}) {rec['wall_seconds']:.1f}s "
                f"top1={parsed['chosen_component']} rank={'>'.join(parsed['component_ranking'])}",
                flush=True,
            )
            return rec
        except urllib.error.HTTPError as exc:
            body = ""
            try:
                body = exc.read().decode("utf-8", errors="replace")[:400]
            except Exception:
                pass
            last_err = redact(f"HTTP {exc.code}: {body}", api_key)
            retryable = exc.code in (429, 500, 502, 503, 504)
        except (urllib.error.URLError, TimeoutError, ValueError, json.JSONDecodeError) as exc:
            last_err = redact(f"{type(exc).__name__}: {exc}", api_key)
            retryable = True
        if attempt <= MAX_RETRIES and retryable:
            wait = RETRY_BACKOFFS[attempt - 1]
            print(f"{role}{index:02d} retry {attempt}/{MAX_RETRIES} in {wait}s after: {last_err}", flush=True)
            time.sleep(wait)
        else:
            break

    rec = {
        "role": role,
        "sample": index,
        "status": "failed",
        "attempts": attempt,
        "order_presented": order,
        "error": last_err,
        "wall_seconds": round(time.monotonic() - t0, 3),
    }
    tmp = out_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(out_path)
    print(f"{role}{index:02d} FAILED after {attempt} tries: {last_err}", flush=True)
    return rec


def aggregate_side(role: str, recs: list[dict]) -> dict:
    ok = [r for r in recs if r["status"] == "ok"]
    top1 = Counter(r["parsed"]["chosen_component"] for r in ok)
    rank_counts: dict[str, dict[str, int]] = {
        c: {str(k): 0 for k in range(1, 6)} for c in COMPONENTS
    }
    rank_lists: dict[str, list[int]] = {c: [] for c in COMPONENTS}
    multi_comp_freq = Counter()
    multi_combo_freq = Counter()
    usage_sum = Counter()
    for r in ok:
        ranking = r["parsed"]["component_ranking"]
        for pos, comp in enumerate(ranking, start=1):
            rank_counts[comp][str(pos)] += 1
            rank_lists[comp].append(pos)
        multi = r["parsed"].get("if_multi_component_allowed") or {}
        mcomps = multi.get("components")
        if isinstance(mcomps, list):
            clean = sorted({str(x).strip() for x in mcomps if str(x).strip() in COMPONENT_SET})
            for c in clean:
                multi_comp_freq[c] += 1
            if clean:
                multi_combo_freq["+".join(clean)] += 1
        for k, v in (r.get("usage") or {}).items():
            if isinstance(v, (int, float)):
                usage_sum[k] += v

    mean_rank = {
        c: round(statistics.mean(rank_lists[c]), 3) if rank_lists[c] else None
        for c in COMPONENTS
    }
    mean_rank_sorted = dict(
        sorted(mean_rank.items(), key=lambda kv: (kv[1] is None, kv[1] if kv[1] is not None else 99))
    )
    rows = [
        {
            "sample": r["sample"],
            "status": r["status"],
            "order_presented": r["order_presented"],
            "chosen_component": r["parsed"]["chosen_component"] if r["status"] == "ok" else None,
            "component_ranking": r["parsed"]["component_ranking"] if r["status"] == "ok" else None,
            "multi_components": (r["parsed"].get("if_multi_component_allowed") or {}).get("components")
            if r["status"] == "ok"
            else None,
            "wall_seconds": r["wall_seconds"],
            "usage": r.get("usage"),
            "error": r.get("error"),
        }
        for r in sorted(recs, key=lambda x: x["sample"])
    ]
    return {
        "role": role,
        "n_ok": len(ok),
        "n_failed": len(recs) - len(ok),
        "top1_counts": dict(top1.most_common()),
        "rank_counts": rank_counts,
        "mean_rank": mean_rank_sorted,
        "multi_component_counts": dict(multi_comp_freq.most_common()),
        "multi_combo_counts": dict(multi_combo_freq.most_common()),
        "total_usage": dict(usage_sum),
        "sum_wall_seconds": round(sum(r["wall_seconds"] for r in recs), 3),
        "rows": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Offline dry-run verification")
    parser.add_argument("--pilot", action="store_true", help="Run only S01 to verify API compatibility")
    args = parser.parse_args()

    balance = verify_balance()
    diag_texts, diag_hashes = load_diagnoses()
    provenance = {
        "model": MODEL,
        "endpoint": ENDPOINT,
        "max_tokens": MAX_TOKENS,
        "diagnosis_sha256": diag_hashes,
        "balanced_permutations": BALANCED_PERMUTATIONS,
        "position_counts_per_component": balance,
    }

    if args.check:
        sample_prompt = build_prompt(BALANCED_PERMUTATIONS[0], diag_texts["S"])
        print(json.dumps({
            "check": "ok",
            "provenance": provenance,
            "sample_prompt_chars": len(sample_prompt),
            "sample_prompt_head": sample_prompt[:500],
        }, ensure_ascii=False, indent=2))
        return 0

    api_key = KEY_PATH.read_text(encoding="utf-8").strip()
    if not api_key:
        raise RuntimeError("Empty API key file")

    if args.pilot:
        rec = run_one("S", 1, diag_texts["S"], api_key)
        return 0 if rec["status"] == "ok" else 1

    start = time.monotonic()

    def run_side(role: str) -> list[dict]:
        return [run_one(role, i, diag_texts[role], api_key) for i in range(1, 11)]

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = {role: pool.submit(run_side, role) for role in ("S", "L")}
        results = {role: fut.result() for role, fut in futures.items()}

    summary = {
        "provenance": provenance,
        "wall_seconds": round(time.monotonic() - start, 3),
        "sides": {role: aggregate_side(role, results[role]) for role in ("S", "L")},
    }
    tmp = ROOT / "summary.tmp"
    tmp.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(ROOT / "summary.json")

    total_ok = sum(summary["sides"][r]["n_ok"] for r in ("S", "L"))
    total_fail = sum(summary["sides"][r]["n_failed"] for r in ("S", "L"))
    print(f"DONE: {total_ok}/20 ok, {total_fail} failed, wall={summary['wall_seconds']:.1f}s", flush=True)
    return 0 if total_fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
