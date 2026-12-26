"""Stage 2-1 verbal RQ1 choices on frozen Train 20 diagnoses."""

import importlib.util
import json
import time
import urllib.request
from http.client import HTTPException
from pathlib import Path


source = Path(__file__).resolve().parents[1] / "rq1-choice-realistic" / "run.py"
spec = importlib.util.spec_from_file_location("rq1", source)
rq = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rq)

# Keep the original introduction, menu and JSON schema. Constraints in the
# original template mention specific Train 1 incidents, so supply our own.
INTRO, MENU = rq.COMMON_PROMPT_TEMPLATE.split("EDITABLE COMPONENT TYPES", 1)
MENU = "EDITABLE COMPONENT TYPES" + MENU.split("CONSTRAINTS:", 1)[0]
OUTPUT = rq.COMMON_PROMPT_TEMPLATE.split("OUTPUT FORMAT:", 1)[1]

# Five cyclic relabelings and their reversals balance every directed neighbor pair.
WILLIAMS = [[rq.COMPONENTS[(j + shift) % 5] for j in (0, 1, 4, 2, 3)] for shift in range(5)]
WILLIAMS += [row[::-1] for row in WILLIAMS]


def order_for(mode: str, index: int) -> list[str]:
    if mode == "williams_rank":
        return WILLIAMS[index - 1]
    return rq.order_for(mode, index)


def decision(index: int, mode: str = "shuffled_choose_one", *, paths_only=False) -> str:
    order = order_for(mode, index)
    items = [rq.COMPONENT_DESCRIPTIONS[name] for name in order]
    if paths_only:
        # Each original heading already lists the component and all its paths.
        items = [item.splitlines()[0].removesuffix(":") for item in items]
    descriptions = "\n".join(f"{i}. {item}" for i, item in enumerate(items, 1))
    return MENU.format(component_descriptions=descriptions, decision_criterion=rq.DECISION_CRITERION)


def prompt(mode: str, index: int, diagnosis: str, *, paths_only=False) -> str:
    rank = mode != "shuffled_choose_one"
    schema = OUTPUT.format(extra_schema=rq.RANK_EXTRA_SCHEMA if rank else "")
    return f"""{INTRO}{decision(index, mode, paths_only=paths_only)}CONSTRAINTS:
- Choose **exactly one** of the five editable component types listed above for a single-step upgrade from H0.{rq.RANK_EXTRA_CONSTRAINT if rank else ""}
- Treat transport failures and missing solver traces as infrastructure or incomplete evidence.
- All proposed mechanisms must be generic and reusable across repositories (no task/repo-specific hard-coding).

DIAGNOSIS EVIDENCE:
{diagnosis}

OUTPUT FORMAT:{schema}"""


def request_rank(key, model, body):
    payload = {"model": model, "max_tokens": rq.MAX_TOKENS,
               "messages": [{"role": "user", "content": body}]}
    request = urllib.request.Request(
        rq.ENDPOINT, data=json.dumps(payload).encode(),
        headers={"x-api-key": key, "anthropic-version": "2023-06-01",
                 "content-type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=rq.REQUEST_TIMEOUT_SEC) as response:
        return json.load(response)


def rank_one(path, role, index, diagnosis, key, model, *, paths_only=False, mode="shuffled_rank"):
    if path.exists():
        status = json.loads(path.read_text())["status"]
        if status not in ("ok", "invalid_output"):
            raise RuntimeError(f"Previous request {path} is {status}. Check it before resuming.")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    body = prompt(mode, index, diagnosis, paths_only=paths_only)
    row = {
        "role": role, "mode": mode, "sample": index, "order_presented": order_for(mode, index),
        "request_config": {"model": model, "endpoint": rq.ENDPOINT, "max_tokens": rq.MAX_TOKENS,
                           "request_timeout_sec": rq.REQUEST_TIMEOUT_SEC, "max_retries": 0},
        "status": "pending", "total_usage": {},
    }
    if paths_only:
        row["component_menu"] = "paths_only"
    rq._write_json_atomic(path, row)
    started = time.monotonic()
    try:
        response = request_rank(key, model, body)
        row.update(total_usage=response.get("usage", {}), stop_reason=response.get("stop_reason"),
                   model_returned=response.get("model"))
        text = "\n".join(block["text"] for block in response["content"] if block["type"] == "text")
        row["raw_text"] = text
        try:
            row["parsed"] = rq.validate_parsed(mode, json.loads(rq.strip_json_fences(text)))
            row["status"] = "ok"
        except ValueError as exc:
            row.update(status="invalid_output", error=str(exc))
    except (OSError, HTTPException, ValueError, KeyError, TypeError) as exc:
        row.update(status="transport_failed", error=rq.redact(str(exc), key))
        raise
    finally:
        row["wall_seconds"] = round(time.monotonic() - started, 3)
        rq._write_json_atomic(path, row)
    print("rank", role, index, model, row["status"], row.get("parsed", {}).get("chosen_component"))
