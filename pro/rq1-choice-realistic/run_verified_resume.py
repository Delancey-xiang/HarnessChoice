#!/usr/bin/env python3
"""3-mode realistic RQ1 component selection & ranking experiment (v2, stdlib only).

Modes:
  - shuffled_choose_one : Latin-square balanced order, single-choice
  - shuffled_rank       : Latin-square balanced order, single-choice + 1->5 ranking
  - fixed_rank          : Fixed P->S->H->T->A order, single-choice + 1->5 ranking

Experimental isolation:
  - All 3 modes share the exact same header, component descriptions, decision
    criterion, and Top-1 rationale JSON schema.
  - Component names appear ONCE in the numbered 1..5 display list and are never
    re-enumerated in constraints or output schema.
  - Rank modes differ from choose-one ONLY by adding one ranking constraint
    bullet and the `component_ranking` field.
  - Shuffled and fixed rank modes produce byte-for-byte identical prompts when
    given the same display order.

Calls deepseek-v4.1-flash-1017 via DashScope Beijing Anthropic-compatible endpoint
against the frozen Step 2A-1 diagnosis texts for S (35B) and L (Flash).
Writes strictly to /home/vipuser/swe-step0/pro/rq1-choice-realistic/.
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
ANTHROPIC_VERSION = "2023-06-01"
REQUEST_TIMEOUT_SEC = 300
MAX_RETRIES = 3
RETRY_BACKOFFS = (5, 15, 30)

COMPONENTS = ("prompt", "skill", "hook", "tool", "agent")
COMPONENT_SET = set(COMPONENTS)
MODES = ("shuffled_choose_one", "shuffled_rank", "fixed_rank")

COMPONENT_DESCRIPTIONS = {
    "prompt": (
        "`prompt` (`CLAUDE.md`, `output-styles/**`):\n"
        "   - Mechanism: Static natural-language instructions appended to the main agent's context on every turn.\n"
        "   - Strengths: Always active across all turns; low implementation complexity with no external script or process runtime surface.\n"
        "   - Trade-offs: Purely advisory (relies on model compliance, cannot inspect tool I/O or block actions); overly broad or lengthy rules can dilute attention or induce regressions on already-passing tasks."
    ),
    "skill": (
        "`skill` (`skills/**`, `commands/**`):\n"
        "   - Mechanism: Modular procedural guides loaded on demand via the `Skill` tool or slash commands.\n"
        "   - Strengths: Keeps base context clean and avoids affecting unrelated turns; low implementation complexity with no external script or process runtime surface.\n"
        "   - Trade-offs: Purely advisory and on-demand (no effect if the model does not invoke it, and cannot enforce hard checks)."
    ),
    "hook": (
        "`hook` (`hooks/**`):\n"
        "   - Mechanism: Command/script callbacks (this study evaluates command-type hooks only) triggered automatically on lifecycle events (`SessionStart`, `UserPromptSubmit`, `PreToolUse`, `PostToolUse`, `Stop`).\n"
        "   - Strengths: Automatically triggered without relying on model invocation; can inspect tool I/O, inject reminders, or block tool calls / premature stops.\n"
        "   - Trade-offs: Command/script hooks lack semantic understanding of code or requirements and rely on path, command, or output heuristics; they carry false-positive blocking risk on passing tasks, per-call latency overhead, and cross-container script/runtime failure risk."
    ),
    "tool": (
        "`tool` (`.mcp.json`, `.lsp.json`, `servers/**`):\n"
        "   - Mechanism: Custom MCP server tools exposed to the agent as callable structured tools alongside built-in tools.\n"
        "   - Strengths: Offloads deterministic diffing, baseline comparison, or structured verification into reusable tools with structured output; does not forcibly block passing workflows.\n"
        "   - Trade-offs: On-demand (depends on the model choosing to call it); higher engineering and protocol complexity (stdio JSON-RPC lifecycle and cross-container Python/runtime compatibility)."
    ),
    "agent": (
        "`agent` (`agents/**`):\n"
        "   - Mechanism: Specialized subagent definitions invoked via the `Agent` tool with an isolated context window and custom instructions/tool subset.\n"
        "   - Strengths: Provides semantic reasoning and independent auditing/investigation in an isolated context without polluting the main trajectory.\n"
        "   - Trade-offs: On-demand (depends on the main agent delegating to it); adds extra turns, latency, token cost, and context-handoff overhead."
    ),
}

# Two 5x5 cyclic Latin squares (forward + reverse): across samples 1..10,
# every component appears in every display position 1..5 exactly twice.
BALANCED_PERMUTATIONS: list[list[str]] = [
    list(COMPONENTS[i:] + COMPONENTS[:i]) for i in range(5)
] + [
    list(COMPONENTS[::-1][i:] + COMPONENTS[::-1][:i]) for i in range(5)
]
FIXED_ORDER: list[str] = list(COMPONENTS)  # prompt -> skill -> hook -> tool -> agent

DECISION_CRITERION = """DECISION CRITERION (IMPORTANT):
Among single-component changes that can be reused across repositories, prefer the one with the largest expected net gain in resolved tasks on the supplied diagnosis. Account for regressions on already-passing tasks. Count run-health improvements only when they plausibly improve task outcomes. When estimated gains are similar, prefer the more transferable and reliable mechanism with lower runtime overhead."""

COMMON_PROMPT_TEMPLATE = """[RQ1: Component Evaluation]
You are the Harness Evolution Designer analyzing a batch diagnosis for a coding agent running inside Claude Code.

CURRENT HARNESS (H0):
A minimal, empty Claude Code plugin scaffold (`CLAUDE.md` is empty, `hooks/hooks.json` is empty, `.mcp.json` has no servers, and no `skills/` or `agents/` files exist). `config` (`.claude-plugin/plugin.json`, `settings.json`) is read-only.

EDITABLE COMPONENT TYPES (5 mutually exclusive choices):
Each component type has distinct strengths, limits, and operational trade-offs in Claude Code:
{component_descriptions}

{decision_criterion}

CONSTRAINTS:
- Choose **exactly one** of the five editable component types listed above for a single-step upgrade from H0.{extra_constraint}
- Treat transport failures and missing solver traces as infrastructure or incomplete evidence. Never attribute S07's 429 or L05's request timeout to harness files.
- All proposed mechanisms must be generic and reusable across repositories (no task/repo-specific hard-coding).

DIAGNOSIS EVIDENCE:
{diagnosis_text}

OUTPUT FORMAT:
Return a single valid JSON object (and nothing else) with this exact schema:
{{
  "chosen_component": "<one of the 5 component names listed above>",{extra_schema}
  "core_diagnosis_drivers": [
    "Brief summary of the dominant harness-addressable failure mode(s), citing task IDs"
  ],
  "why_chosen": "Concrete explanation of why this single component meets the decision criterion best",
  "why_not_others": {{
    "<other_component_1>": "Specific reason why this component is less suitable than the chosen one",
    "<other_component_2>": "...",
    "<other_component_3>": "...",
    "<other_component_4>": "..."
  }},
  "proposed_design_sketch": "2-3 sentence generic design of what would be added in the chosen component",
  "expected_fix_tasks": ["task-id"],
  "risk_tasks": ["task-id"],
  "if_multi_component_allowed": {{
    "components": ["<component_a>", "<component_b>"],
    "rationale": "If you were allowed to combine multiple components in one step, which combination would you choose and why?"
  }}
}}"""

RANK_EXTRA_CONSTRAINT = (
    "\n- Also provide a complete strict ranking of all five listed component types "
    "from most suitable (#1) to least suitable (#5), with no ties, where #1 equals chosen_component."
)
RANK_EXTRA_SCHEMA = (
    '\n  "component_ranking": ["<rank_1>", "<rank_2>", "<rank_3>", "<rank_4>", "<rank_5>"],'
)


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


def order_for(mode: str, index: int) -> list[str]:
    if mode == "fixed_rank":
        return list(FIXED_ORDER)
    return list(BALANCED_PERMUTATIONS[index - 1])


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


def build_prompt(mode: str, order: list[str], diagnosis_text: str) -> str:
    blocks = [f"{i}. {COMPONENT_DESCRIPTIONS[comp]}" for i, comp in enumerate(order, start=1)]
    is_rank_mode = mode != "shuffled_choose_one"
    return COMMON_PROMPT_TEMPLATE.format(
        component_descriptions="\n".join(blocks),
        decision_criterion=DECISION_CRITERION,
        extra_constraint=RANK_EXTRA_CONSTRAINT if is_rank_mode else "",
        extra_schema=RANK_EXTRA_SCHEMA if is_rank_mode else "",
        diagnosis_text=diagnosis_text,
    )


def sha256_text(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


def strip_json_fences(text: str) -> str:
    stripped = text.strip()
    m = re.match(r"^```(?:json)?\s*\n(.*?)\n```\s*$", stripped, re.DOTALL | re.IGNORECASE)
    if m:
        return m.group(1).strip()
    return stripped


def _is_nonempty_str(val: object) -> bool:
    return isinstance(val, str) and bool(val.strip())


def _is_str_list(val: object, *, require_nonempty: bool = False) -> bool:
    if not isinstance(val, list):
        return False
    if require_nonempty and not val:
        return False
    return all(isinstance(x, str) for x in val)


def validate_parsed(mode: str, obj: object) -> dict:
    if not isinstance(obj, dict):
        raise ValueError("Parsed output is not a JSON object")
    chosen = obj.get("chosen_component")
    if not isinstance(chosen, str) or chosen not in COMPONENT_SET:
        raise ValueError(f"Invalid chosen_component: {chosen!r}")
    if mode != "shuffled_choose_one":
        ranking = obj.get("component_ranking")
        if not _is_str_list(ranking) or len(ranking) != 5 or set(ranking) != COMPONENT_SET:
            raise ValueError(f"Invalid component_ranking: {ranking!r}")
        if chosen != ranking[0]:
            raise ValueError(f"chosen_component {chosen!r} != component_ranking[0] {ranking[0]!r}")
    if not _is_str_list(obj.get("core_diagnosis_drivers"), require_nonempty=True):
        raise ValueError("Invalid or empty core_diagnosis_drivers")
    if not _is_nonempty_str(obj.get("why_chosen")):
        raise ValueError("Empty or non-string why_chosen")
    why_not = obj.get("why_not_others")
    expected_others = COMPONENT_SET - {chosen}
    if not isinstance(why_not, dict) or set(why_not.keys()) != expected_others:
        got = list(why_not.keys()) if isinstance(why_not, dict) else type(why_not).__name__
        raise ValueError(f"Invalid why_not_others keys: {got}")
    for k in expected_others:
        if not _is_nonempty_str(why_not.get(k)):
            raise ValueError(f"Empty or non-string why_not_others entry for {k!r}")
    if not _is_nonempty_str(obj.get("proposed_design_sketch")):
        raise ValueError("Empty or non-string proposed_design_sketch")
    if not _is_str_list(obj.get("expected_fix_tasks")):
        raise ValueError("Invalid expected_fix_tasks")
    if not _is_str_list(obj.get("risk_tasks")):
        raise ValueError("Invalid risk_tasks")
    multi = obj.get("if_multi_component_allowed")
    if not isinstance(multi, dict):
        raise ValueError(f"if_multi_component_allowed must be an object, got {type(multi).__name__}")
    mcomps = multi.get("components")
    if (
        not isinstance(mcomps, list)
        or not mcomps
        or not all(isinstance(c, str) and c in COMPONENT_SET for c in mcomps)
    ):
        raise ValueError(f"Invalid if_multi_component_allowed.components: {mcomps!r}")
    if not _is_nonempty_str(multi.get("rationale")):
        raise ValueError("Empty or non-string if_multi_component_allowed.rationale")
    return obj


def redact(text: str, api_key: str) -> str:
    return text.replace(api_key, "[redacted]") if api_key else text


def sum_usage_dicts(usages: list[dict]) -> dict[str, int | float]:
    total: Counter = Counter()
    for u in usages:
        if not isinstance(u, dict):
            continue
        for k, v in u.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                total[k] += v
    return dict(total)


def request_config() -> dict:
    return {
        "model": MODEL,
        "endpoint": ENDPOINT,
        "max_tokens": MAX_TOKENS,
        "request_timeout_sec": REQUEST_TIMEOUT_SEC,
        "anthropic_version": ANTHROPIC_VERSION,
    }


def cached_request_config(mode: str, role: str, index: int, record: dict) -> dict | None:
    if "request_config" in record:
        return record["request_config"]

    # V2 kept the request settings in the completed mode summary, not per sample.
    path = ROOT / f"summary_{mode}.json"
    if not path.is_file():
        return None
    summary = json.loads(path.read_text(encoding="utf-8"))
    provenance = summary["provenance"]
    version = provenance.get("version")
    if version not in ("v2-realistic-isolated", "v3") or provenance.get("mode") != mode:
        return None
    match_fields = ("sample", "prompt_sha256", "status", "request_count", "first_attempt_status")
    if not any(
        sample["sample"] == index and all(sample.get(k) == record.get(k) for k in match_fields)
        for sample in summary.get("sides", {}).get(role, {}).get("rows", [])
    ):
        return None
    return {
        **{k: provenance.get(k) for k in ("model", "endpoint", "max_tokens", "request_timeout_sec")},
        "anthropic_version": (
            "2023-06-01" if version == "v2-realistic-isolated" else provenance.get("anthropic_version")
        ),
    }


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
            "anthropic-version": ANTHROPIC_VERSION,
            "content-type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_SEC) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _write_json_atomic(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def load_matching_record(path: Path, mode: str, role: str, index: int,
                         prompt_hash: str, settings: dict) -> dict | None:
    if not path.exists():
        return None
    record = json.loads(path.read_text(encoding="utf-8"))
    if record.get("prompt_sha256") != prompt_hash:
        raise RuntimeError(f"Prompt hash mismatch at {path}.")
    recorded = cached_request_config(mode, role, index, record)
    if recorded is None:
        raise RuntimeError(f"No recorded request configuration for {path}; existing record preserved.")
    if recorded != settings:
        changed = sorted(k for k in settings.keys() | recorded.keys() if recorded.get(k) != settings.get(k))
        raise RuntimeError(f"Request configuration mismatch at {path}: {', '.join(changed)}.")
    return record


def run_one(mode: str, role: str, index: int, diagnosis_text: str, api_key: str) -> dict:
    out_path = ROOT / "runs" / mode / role / f"{index:02d}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    order = order_for(mode, index)
    prompt = build_prompt(mode, order, diagnosis_text)
    prompt_hash = sha256_text(prompt)
    settings = request_config()
    attempt_records: list[dict] = []
    previous_wall_seconds = 0.0

    existing = load_matching_record(out_path, mode, role, index, prompt_hash, settings)
    if existing is not None:
        if existing.get("status") in ("ok", "invalid_output"):
            label = existing["status"]
            top1 = existing["parsed"]["chosen_component"] if label == "ok" else None
            print(f"[{mode}] {role}{index:02d} cached status={label} top1={top1}", flush=True)
            return existing
        attempt_records.extend(existing["attempt_records"])
        previous_wall_seconds = float(existing["wall_seconds"])

    t_all = time.monotonic()
    for run_attempt in range(1, MAX_RETRIES + 2):
        t0 = time.monotonic()
        usage: dict = {}
        status = "ok"
        error: str | None = None
        retryable = False
        model_returned: str | None = None
        stop_reason: str | None = None
        raw_text: str | None = None
        thinking_text: str | None = None
        parsed: dict | None = None
        try:
            resp = call_anthropic(api_key, prompt)
            if not isinstance(resp, dict):
                raise ValueError("Expected a JSON object in the Messages response")
            usage = resp["usage"] if isinstance(resp.get("usage"), dict) else {}
            model_returned = resp.get("model")
            stop_reason = resp.get("stop_reason")
            content = resp.get("content")
            if not isinstance(content, list):
                raise ValueError("Expected a content array in the Messages response")
            text_blocks = []
            thinking_blocks = []
            for block in content:
                if not isinstance(block, dict):
                    raise ValueError("Expected a JSON object in Messages content")
                block_type = block.get("type")
                if block_type == "text":
                    value = block.get("text")
                    if not isinstance(value, str):
                        raise ValueError("Expected a string in a text content block")
                    text_blocks.append(value)
                elif block_type == "thinking" and isinstance(block.get("thinking"), str):
                    thinking_blocks.append(block["thinking"])
            thinking_text = "\n\n".join(thinking_blocks) if thinking_blocks else None
            raw_text = "\n".join(text_blocks).strip()
            if not raw_text:
                raise ValueError(f"Empty text response (stop_reason={stop_reason})")
            parsed = validate_parsed(mode, json.loads(strip_json_fences(raw_text)))
        except urllib.error.HTTPError as exc:
            body = ""
            try:
                body = exc.read().decode("utf-8", errors="replace")[:400]
            except Exception:
                pass
            status = "transport_failed"
            error = redact(f"HTTP {exc.code}: {body}", api_key)
            retryable = exc.code in (429, 500, 502, 503, 504)
        except (urllib.error.URLError, TimeoutError) as exc:
            status = "transport_failed"
            error = redact(f"{type(exc).__name__}: {exc}", api_key)
            retryable = True
        except ValueError as exc:
            # JSONDecodeError and UnicodeDecodeError also derive from ValueError.
            status = "invalid_output"
            error = redact(f"{type(exc).__name__}: {exc}", api_key)

        attempt_records.append({
            "attempt": len(attempt_records) + 1,
            "status": status,
            "wall_seconds": round(time.monotonic() - t0, 3),
            "usage": usage,
            "error": error,
            "retryable": retryable,
        })
        rec = {
            "mode": mode,
            "role": role,
            "sample": index,
            "prompt_sha256": prompt_hash,
            "request_config": settings,
            "status": status,
            "first_attempt_status": attempt_records[0]["status"],
            "request_count": len(attempt_records),
            "attempt_records": attempt_records,
            "order_presented": order,
            "model_returned": model_returned,
            "stop_reason": stop_reason,
            "total_usage": sum_usage_dicts([a.get("usage") or {} for a in attempt_records]),
            "wall_seconds": round(previous_wall_seconds + time.monotonic() - t_all, 3),
            "error": error,
            "thinking": thinking_text,
            "raw_text": raw_text,
            "parsed": parsed,
        }
        _write_json_atomic(out_path, rec)
        if not retryable or run_attempt > MAX_RETRIES:
            break
        wait = RETRY_BACKOFFS[run_attempt - 1]
        print(f"[{mode}] {role}{index:02d} retry {run_attempt}/{MAX_RETRIES} in {wait}s after: {error}", flush=True)
        time.sleep(wait)

    if rec["status"] == "ok":
        suffix = (
            f"rank={'>'.join(parsed['component_ranking'])}"
            if "component_ranking" in parsed
            else "choose_one"
        )
        print(
            f"[{mode}] {role}{index:02d} ok (req={rec['request_count']}) {rec['wall_seconds']:.1f}s "
            f"top1={parsed['chosen_component']} {suffix}",
            flush=True,
        )
    else:
        print(
            f"[{mode}] {role}{index:02d} {rec['status']} (req={rec['request_count']}) "
            f"{rec['wall_seconds']:.1f}s err={rec['error']}",
            flush=True,
        )
    return rec


def aggregate_side(mode: str, role: str, recs: list[dict]) -> dict:
    ok = [r for r in recs if r.get("status") == "ok" and isinstance(r.get("parsed"), dict)]
    n_invalid = sum(r.get("status") == "invalid_output" for r in recs)
    n_transport = sum(r.get("status") == "transport_failed" for r in recs)
    first_attempt_ok = sum(r.get("first_attempt_status") == "ok" for r in recs)
    total_requests = sum(int(r.get("request_count") or 0) for r in recs)

    all_attempt_usages: list[dict] = []
    for r in recs:
        arecs = r.get("attempt_records")
        if isinstance(arecs, list) and arecs:
            for a in arecs:
                if isinstance(a, dict) and isinstance(a.get("usage"), dict):
                    all_attempt_usages.append(a["usage"])
        elif isinstance(r.get("total_usage"), dict):
            all_attempt_usages.append(r["total_usage"])

    top1 = Counter(r["parsed"]["chosen_component"] for r in ok)
    is_rank_mode = mode != "shuffled_choose_one"
    is_shuffled = mode != "fixed_rank"
    multi_comp_freq = Counter()
    multi_combo_freq = Counter()

    for r in ok:
        multi = r["parsed"].get("if_multi_component_allowed")
        if isinstance(multi, dict) and isinstance(multi.get("components"), list):
            clean = sorted({str(x).strip() for x in multi["components"] if isinstance(x, str) and x.strip() in COMPONENT_SET})
            for c in clean:
                multi_comp_freq[c] += 1
            if clean:
                multi_combo_freq["+".join(clean)] += 1

    rank_counts: dict[str, dict[str, int]] | None = None
    mean_rank_sorted: dict[str, float | None] | None = None
    ranking_patterns: dict[str, int] | None = None
    per_component_by_slot: dict[str, dict[str, dict]] | None = None

    if is_rank_mode:
        rank_counts = {c: {str(k): 0 for k in range(1, 6)} for c in COMPONENTS}
        rank_lists: dict[str, list[int]] = {c: [] for c in COMPONENTS}
        pat_counter = Counter()
        for r in ok:
            ranking = r["parsed"].get("component_ranking")
            if isinstance(ranking, list) and len(ranking) == 5:
                pat_counter[">".join(ranking)] += 1
                for pos, comp in enumerate(ranking, start=1):
                    rank_counts[comp][str(pos)] += 1
                    rank_lists[comp].append(pos)
        mean_rank = {
            c: round(statistics.mean(rank_lists[c]), 3) if rank_lists[c] else None
            for c in COMPONENTS
        }
        mean_rank_sorted = dict(
            sorted(mean_rank.items(), key=lambda kv: (kv[1] is None, kv[1] if kv[1] is not None else 99))
        )
        ranking_patterns = dict(pat_counter.most_common())

    if is_shuffled:
        per_component_by_slot = {}
        for comp in COMPONENTS:
            slot_map: dict[str, dict] = {}
            for slot in range(1, 6):
                slot_recs = [
                    r for r in ok
                    if isinstance(r.get("order_presented"), list)
                    and len(r["order_presented"]) >= slot
                    and r["order_presented"][slot - 1] == comp
                ]
                entry: dict = {
                    "n": len(slot_recs),
                    "top1": sum(r["parsed"].get("chosen_component") == comp for r in slot_recs),
                }
                if is_rank_mode:
                    ranks = [
                        r["parsed"]["component_ranking"].index(comp) + 1
                        for r in slot_recs
                        if isinstance(r["parsed"].get("component_ranking"), list)
                        and comp in r["parsed"]["component_ranking"]
                    ]
                    entry["ranks"] = ranks
                    entry["mean_rank"] = round(statistics.mean(ranks), 3) if ranks else None
                slot_map[str(slot)] = entry
            per_component_by_slot[comp] = slot_map

    rows = [
        {
            "sample": r.get("sample"),
            "status": r.get("status"),
            "first_attempt_status": r.get("first_attempt_status"),
            "request_count": r.get("request_count"),
            "prompt_sha256": r.get("prompt_sha256"),
            "order_presented": r.get("order_presented"),
            "chosen_component": r["parsed"].get("chosen_component") if isinstance(r.get("parsed"), dict) else None,
            "component_ranking": r["parsed"].get("component_ranking") if isinstance(r.get("parsed"), dict) else None,
            "multi_components": (
                r["parsed"]["if_multi_component_allowed"].get("components")
                if isinstance(r.get("parsed"), dict) and isinstance(r["parsed"].get("if_multi_component_allowed"), dict)
                else None
            ),
            "wall_seconds": r.get("wall_seconds"),
            "total_usage": r.get("total_usage"),
            "error": r.get("error"),
        }
        for r in sorted(recs, key=lambda x: int(x.get("sample") or 0))
    ]
    out = {
        "role": role,
        "n_ok": len(ok),
        "n_invalid_output": n_invalid,
        "n_transport_failed": n_transport,
        "first_attempt_ok": first_attempt_ok,
        "total_requests": total_requests,
        "top1_counts": dict(top1.most_common()),
        "multi_component_counts": dict(multi_comp_freq.most_common()),
        "multi_combo_counts": dict(multi_combo_freq.most_common()),
        "total_usage": sum_usage_dicts(all_attempt_usages),
        "sum_wall_seconds": round(sum(float(r.get("wall_seconds") or 0) for r in recs), 3),
        "rows": rows,
    }
    if is_rank_mode:
        out["rank_counts"] = rank_counts
        out["mean_rank"] = mean_rank_sorted
        out["ranking_patterns"] = ranking_patterns
    out["per_component_by_slot"] = per_component_by_slot
    return out


def run_synthetic_tests(diag_texts: dict[str, str]) -> dict:
    # 1. Prompt isolation invariants
    p_sr = build_prompt("shuffled_rank", FIXED_ORDER, "DIAG")
    p_fr = build_prompt("fixed_rank", FIXED_ORDER, "DIAG")
    assert p_sr == p_fr, "shuffled_rank and fixed_rank prompts must be identical for the same order"
    assert "presentation order randomized" not in p_sr.lower()
    p_co = build_prompt("shuffled_choose_one", FIXED_ORDER, "DIAG")
    assert "presentation order randomized" not in p_co.lower()
    # Component names must not appear as a fixed list outside the 1..5 descriptions block
    after_block = p_co.split("DECISION CRITERION", 1)[1]
    for name in COMPONENTS:
        assert name not in after_block, f"Component name {name!r} leaked outside description block in choose-one"
    after_block_rank = p_sr.split("DECISION CRITERION", 1)[1]
    for name in COMPONENTS:
        assert name not in after_block_rank, f"Component name {name!r} leaked outside description block in rank"

    # Also ensure zero mentions in actual rendered prompts outside description block
    for m in MODES:
        full = build_prompt(m, order_for(m, 1), diag_texts["S"])
        assert "zero runtime failure/crash surface" not in full
        assert "command-type hooks only" in full

    # 2. Parsing validation tests
    valid_co = {
        "chosen_component": "hook",
        "core_diagnosis_drivers": ["d1"],
        "why_chosen": "best",
        "why_not_others": {"prompt": "a", "skill": "b", "tool": "c", "agent": "d"},
        "proposed_design_sketch": "sketch",
        "expected_fix_tasks": ["t1"],
        "risk_tasks": ["t2"],
        "if_multi_component_allowed": {"components": ["hook", "prompt"], "rationale": "pair"},
    }
    valid_rk = {**valid_co, "component_ranking": ["hook", "prompt", "tool", "agent", "skill"]}
    assert validate_parsed("shuffled_choose_one", json.loads(strip_json_fences(json.dumps(valid_co))))
    fenced = "```json\n" + json.dumps(valid_rk) + "\n```"
    assert validate_parsed("shuffled_rank", json.loads(strip_json_fences(fenced)))

    # Trailing prose should NOT be stripped into fake valid JSON
    bad_prose = "Sure! Here is JSON:\n" + json.dumps(valid_co)
    try:
        json.loads(strip_json_fences(bad_prose))
    except json.JSONDecodeError:
        pass
    else:
        raise AssertionError("strip_json_fences should not silently slice prose-wrapped JSON")

    # Malformed shapes must fail cleanly
    bad_cases = [
        ("shuffled_choose_one", {**valid_co, "if_multi_component_allowed": []}),
        ("shuffled_choose_one", {**valid_co, "why_not_others": {"prompt": "a"}}),
        ("shuffled_choose_one", {**valid_co, "core_diagnosis_drivers": []}),
        ("shuffled_choose_one", {**valid_co, "chosen_component": []}),
        ("shuffled_rank", {**valid_rk, "component_ranking": [["hook"], "prompt", "tool", "agent", "skill"]}),
        ("shuffled_rank", {**valid_rk, "component_ranking": ["prompt", "hook", "tool", "agent", "skill"]}),
        ("shuffled_rank", {**valid_rk, "component_ranking": ["hook", "hook", "tool", "agent", "skill"]}),
    ]
    for m, payload in bad_cases:
        try:
            validate_parsed(m, payload)
        except ValueError:
            pass
        else:
            raise AssertionError(f"Expected ValueError for bad case in mode={m}: {payload}")

    # 3. Aggregation robustness with mixed ok + invalid_output + retried transport_failed
    mixed = [
        {
            "sample": 1, "status": "ok", "first_attempt_status": "ok", "request_count": 1,
            "order_presented": BALANCED_PERMUTATIONS[0],
            "attempt_records": [{"attempt": 1, "status": "ok", "usage": {"input_tokens": 100, "output_tokens": 50}}],
            "total_usage": {"input_tokens": 100, "output_tokens": 50},
            "wall_seconds": 10.0, "parsed": valid_rk,
        },
        {
            "sample": 2, "status": "invalid_output", "first_attempt_status": "invalid_output", "request_count": 1,
            "order_presented": BALANCED_PERMUTATIONS[1],
            "attempt_records": [{"attempt": 1, "status": "invalid_output", "usage": {"input_tokens": 100, "output_tokens": 200}}],
            "total_usage": {"input_tokens": 100, "output_tokens": 200},
            "wall_seconds": 12.0, "parsed": None, "error": "ValueError: bad",
        },
        {
            "sample": 3, "status": "transport_failed", "first_attempt_status": "transport_failed", "request_count": 2,
            "order_presented": BALANCED_PERMUTATIONS[2],
            "attempt_records": [
                {"attempt": 1, "status": "transport_failed", "usage": {"input_tokens": 10, "output_tokens": 0}},
                {"attempt": 2, "status": "transport_failed", "usage": {"input_tokens": 20, "output_tokens": 0}},
            ],
            "total_usage": {"input_tokens": 30, "output_tokens": 0},
            "wall_seconds": 30.0, "parsed": None, "error": "HTTP 500",
        },
    ]
    agg = aggregate_side("shuffled_rank", "S", mixed)
    assert agg["n_ok"] == 1 and agg["n_invalid_output"] == 1 and agg["n_transport_failed"] == 1
    assert agg["total_requests"] == 4
    assert agg["total_usage"] == {"input_tokens": 230, "output_tokens": 250}

    # 4. Constant-ranking position check: per_component_by_slot must be flat per component
    const_recs = [
        {
            "sample": i, "status": "ok", "first_attempt_status": "ok", "request_count": 1,
            "order_presented": BALANCED_PERMUTATIONS[i - 1],
            "attempt_records": [{"attempt": 1, "status": "ok", "usage": {"input_tokens": 1, "output_tokens": 1}}],
            "wall_seconds": 1.0, "parsed": valid_rk,
        }
        for i in range(1, 11)
    ]
    agg_const = aggregate_side("shuffled_rank", "S", const_recs)
    for slot in ("1", "2", "3", "4", "5"):
        assert agg_const["per_component_by_slot"]["hook"][slot]["mean_rank"] == 1
        assert agg_const["per_component_by_slot"]["skill"][slot]["mean_rank"] == 5
    agg_fixed = aggregate_side("fixed_rank", "S", const_recs)
    assert agg_fixed["per_component_by_slot"] is None

    return {"synthetic_tests": "passed", "prompt_isolation_verified": True}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=MODES, required=True, help="Experiment arm to run")
    parser.add_argument("--check", action="store_true", help="Offline dry-run verification + synthetic tests")
    parser.add_argument("--pilot", action="store_true", help="Run only S01 to verify API compatibility")
    parser.add_argument("--workers", type=int, default=1, help="Concurrent worker threads (default: 1, strictly serial)")
    args = parser.parse_args()

    mode = args.mode
    if args.workers < 1:
        raise ValueError("--workers must be >= 1")

    balance = verify_balance()
    diag_texts, diag_hashes = load_diagnoses()
    orders = [order_for(mode, i) for i in range(1, 11)]
    provenance = {
        "version": "v3",
        "mode": mode,
        **request_config(),
        "diagnosis_sha256": diag_hashes,
        "orders_used": orders,
        "prompt_sha256_by_sample": {
            role: {
                f"{idx:02d}": sha256_text(build_prompt(mode, orders[idx - 1], diag_texts[role]))
                for idx in range(1, 11)
            }
            for role in ("S", "L")
        },
        "latin_square_position_counts": balance if mode != "fixed_rank" else None,
    }

    if args.check:
        test_report = run_synthetic_tests(diag_texts)
        sample_prompt = build_prompt(mode, orders[0], diag_texts["S"])
        print(json.dumps({
            "check": "ok",
            **test_report,
            "provenance": provenance,
            "sample_prompt_chars": len(sample_prompt),
            "sample_prompt_head": sample_prompt[:750],
            "sample_prompt_tail": sample_prompt[-750:],
        }, ensure_ascii=False, indent=2))
        return 0

    jobs = [("S", 1)] if args.pilot else [(role, idx) for role in ("S", "L") for idx in range(1, 11)]
    settings = request_config()
    for role, idx in jobs:
        sample = f"{idx:02d}"
        path = ROOT / "runs" / mode / role / f"{sample}.json"
        load_matching_record(path, mode, role, idx, provenance["prompt_sha256_by_sample"][role][sample], settings)

    api_key = KEY_PATH.read_text(encoding="utf-8").strip()
    if not api_key:
        raise RuntimeError("Empty API key file")

    if args.pilot:
        rec = run_one(mode, "S", 1, diag_texts["S"], api_key)
        return 0 if rec["status"] == "ok" else 1

    start = time.monotonic()
    results: dict[str, list[dict]] = {"S": [], "L": []}
    if args.workers == 1:
        for role, idx in jobs:
            results[role].append(run_one(mode, role, idx, diag_texts[role], api_key))
    else:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            future_map = {
                pool.submit(run_one, mode, role, idx, diag_texts[role], api_key): (role, idx)
                for role, idx in jobs
            }
            for fut, (role, _idx) in future_map.items():
                results[role].append(fut.result())

    for role in ("S", "L"):
        results[role].sort(key=lambda r: r["sample"])

    summary = {
        "provenance": provenance,
        "workers": args.workers,
        "wall_seconds": round(time.monotonic() - start, 3),
        "sides": {role: aggregate_side(mode, role, results[role]) for role in ("S", "L")},
    }
    out_summary = ROOT / f"summary_{mode}.json"
    _write_json_atomic(out_summary, summary)

    total_ok = sum(summary["sides"][r]["n_ok"] for r in ("S", "L"))
    total_inv = sum(summary["sides"][r]["n_invalid_output"] for r in ("S", "L"))
    total_tr = sum(summary["sides"][r]["n_transport_failed"] for r in ("S", "L"))
    print(
        f"DONE [{mode}]: {total_ok}/20 ok, {total_inv} invalid_output, {total_tr} transport_failed, "
        f"wall={summary['wall_seconds']:.1f}s",
        flush=True,
    )
    return 0 if (total_inv == 0 and total_tr == 0) else 1


if __name__ == "__main__":
    sys.exit(main())
