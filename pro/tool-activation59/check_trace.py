"""Post-hoc verification diagnostics on native Claude Code messages."""
import re
from collections import Counter

VERIFY = {"mcp__verify-tools__verify_changes", "mcp__plugin_flashrsi_verify-tools__verify_changes"}
CHECK = re.compile(r"^\[(PASS|FAIL|TIMEOUT|SKIP|NO-TOOL)\] ", re.M)
VERDICT = re.compile(r"^RESULT: (PASS|FAIL|INCOMPLETE)\b", re.M)


def tool_text(block):
    body = block["content"] or ""
    if isinstance(body, str):
        return body
    return "\n".join(item.get("text", "") for item in body if isinstance(item, dict))


def verification(messages):
    calls, replies = [], {}
    for i, message in enumerate(messages):
        if message["type"] not in ("AssistantMessage", "UserMessage"):
            continue
        for b in message["content"]:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "ToolUseBlock":
                calls.append((i, b))
            elif b.get("type") == "ToolResultBlock":
                replies[b["tool_use_id"]] = (i, b)

    # Direct file-edit tool results provide timing. Shell-based writes are reviewed separately.
    edits = [replies[b["id"]][0] for _, b in calls
             if b["name"] in ("Edit", "Write", "NotebookEdit", "MultiEdit")
             and b["id"] in replies and not replies[b["id"]][1].get("is_error")]
    events = []
    for pos, b in calls:
        if b["name"] not in VERIFY:
            continue
        end, reply = replies.get(b["id"], (None, None))
        success = reply is not None and not reply.get("is_error")
        text = tool_text(reply) if success else ""
        verdicts = VERDICT.findall(text)
        verdict = "MISSING" if not reply else "ERROR" if not success else "NO_REPORT"
        counts = Counter(CHECK.findall(text))
        events.append(dict(message=pos, returned=end, success=success,
                           status=verdicts[-1] if verdicts else verdict,
                           pass_count=counts["PASS"], fail_count=counts["FAIL"],
                           timeout_count=counts["TIMEOUT"], skipped=counts["SKIP"]+counts["NO-TOOL"],
                           after_first=bool(edits and pos > min(edits)),
                           after_last=bool(edits and pos > max(edits)),
                           later_edit=bool(end and edits and max(edits) > end)))
    return events


def metrics(events):
    success = [event for event in events if event["success"]]
    ran = [event for event in success
           if event["pass_count"] + event["fail_count"] + event["timeout_count"]]
    return dict(verify_attempts=len(events), verify_returns=len(success), verify_executed=len(ran),
                verify_pass=sum(e["status"] == "PASS" for e in ran),
                verify_fail=sum(e["status"] == "FAIL" for e in ran),
                verify_incomplete=sum(e["status"] in ("INCOMPLETE", "NO_REPORT") for e in success),
                verify_after_first=sum(e["after_first"] for e in success),
                verify_after_last=sum(e["after_last"] for e in success),
                verify_reedited=sum(e["later_edit"] for e in success),
                verification_sequence=" ".join(e["status"] for e in events))
