"""Extract observed tool calls. Never execute a command from a trajectory."""
import json
import re
import shlex
from collections import Counter, defaultdict
from dataclasses import dataclass

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
# Require a diagnostic, not just a substring such as error.py, TestInvalid or a timeout flag.
ERROR = re.compile(
    r"^(?:exit (?:code|status) [1-9]\d*\b|FAIL(?:ED)?(?:\s|:|$)|--- FAIL:|fatal:|"
    r"(?:[A-Za-z.]*Error|error|panic):\s|E\s+(?:[A-Za-z.]*Error|assert)\b|"
    r"\S+\.go:\d+:\d+:\s+(?!warning:)\S|[^\n]*\(\d+,\d+\): error TS\d+|"
    r"(?:.*?: )?(?:command not found|no such file or directory|undefined:)\b)|"
    r"\b(?:cannot find module|TLS handshake timeout|failed to compile|build failed|"
    r"Exceeded timeout of \d+ ms|error TS\d+)\b", re.I)
ABORT = re.compile(r"Fatal Python error:|Aborted \(core dumped\)|Segmentation fault", re.I)
PYTEST = re.compile(r"^\d+ (?:passed|failed|skipped|errors?|xfailed|deselected|warnings?)\b.*", re.I)
CHECK = re.compile(
    r"(?:go (?:test|build|vet)|(?:python(?:\d(?:\.\d+)?)? -m )?"
    r"(?:pytest|unittest|py_compile|mypy|ruff|tox)|"
    r"(?:(?:npx|yarn|pnpm|npm) (?:run )?)?(?:tsc|jest|vitest|eslint|type-?check|lint|build|check)|"
    r"(?:npm|yarn|pnpm) (?:run )?test|make|cargo (?:test|check|build))(?=$|\s|:)", re.I)


def compact(value, width):
    text = " ".join(value.split())
    if len(text) <= width:
        return text
    left = (width - 3) // 2
    return text[:left] + "..." + text[-(width - left - 3):]


def command_excerpt(command, check):
    # Keep test selectors and pipeline filters for the common, short test commands.
    return compact(command, 200 if check else 108)


def check_command(command):
    """Recognize named build/test/lint tools. A match is a request, not proof of coverage."""
    for line in command.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parser = shlex.shlex(line, posix=True, punctuation_chars=";&|")
        parser.whitespace_split = True
        try:
            tokens = list(parser)
        except ValueError:
            # A multiline inline program is not a shell list of check invocations.
            break
        start = True
        for i, token in enumerate(tokens):
            if token in ("&&", "||", ";", "|", "&"):
                start = True
            elif start:
                if token in ("env", "xvfb-run", "-a", "timeout") or re.match(
                        r"^(?:[A-Za-z_]\w*=|\d+[smh]?$)", token):
                    continue
                head = [token.rsplit("/", 1)[-1], *tokens[i+1:i+4]]
                if CHECK.match(" ".join(head)):
                    return True
                start = False
        if "<<" in line:
            break
    return False


def body(block):
    value = block.get("content") or ""
    if isinstance(value, list):
        value = "\n".join(item.get("text", "") for item in value if isinstance(item, dict))
    return ANSI.sub("", str(value)).strip()


def bash_status(result, notes=()):
    """Retain the terminal summary. Do not equate a shell's is_error=False with passing tests."""
    if result is None:
        return "unknown", "no result recorded"
    text = body(result)
    if re.search(r"(?:moved to|running in) (?:the )?background", text, re.I):
        state = ", ".join(f"{s} @{i}" for i, s in notes) or "no completion notice"
        return "background", "backgrounded, " + state
    lines = [s.strip(" \t=") for s in text.splitlines() if s.strip(" \t=")]
    if any(ABORT.search(line) for line in lines):
        return "aborted", "ABORTED"
    # Find the last test aggregate before looking at individual cases or diagnostic excerpts.
    summary = next((s for s in reversed(lines) if PYTEST.match(s)
                    or s.startswith(("Tests:", "Test Suites:"))), "")
    diag = next((s for s in lines if ERROR.search(s) and not s.startswith("Exit code")), "")
    exit_code = re.search(r"(?im)^exit (?:code|status) ([1-9]\d*)\b", text)
    if result.get("is_error") or exit_code:
        why = f"exit {exit_code[1]}" if exit_code else "SDK error"
        return "error", why + (": " + compact(summary or diag, 92) if summary or diag else "")
    if summary:
        if re.search(r"\b[1-9]\d* (?:failed|errors?)\b", summary, re.I):
            return "failed", summary
        if re.search(r"\b[1-9]\d* passed\b", summary, re.I):
            return "passed", summary
        return "partial", summary
    if any(re.search(r"\[no tests to run\]|\bno tests ran\b", s, re.I) for s in lines):
        return "partial", "no tests run"
    if diag:
        return "diagnostic", "output: " + compact(diag, 100)
    if any(re.match(r"^ok\s+\S+\s+(?:\d+[\d.]*s|\(cached\))", s) for s in lines):
        return "passed", "PASS (local package)"
    if "PASS" in lines:
        return "passed", "stdout: PASS"
    progress = [s for s in lines if re.search(r"\[\s*\d+%\]", s)]
    if progress:
        return "partial", "progress only " + re.search(r"\[\s*\d+%\]", progress[-1])[0]
    if not text or text == "(Bash completed with no output)":
        return "unknown", "no output"
    return "unknown", "no recognized summary"


@dataclass
class Call:
    at: int
    actor: str
    tool: str
    args: dict
    reply_at: int
    reply: object
    notes: list

    @property
    def accepted_edit(self):
        return (self.tool in ("Write", "Edit") and self.reply is not None
                and not self.reply.get("is_error"))


def tool_calls(messages):
    calls, replies, types, starts = [], {}, {}, {}
    notes = defaultdict(list)
    for idx, msg in enumerate(messages):
        if msg["type"] == "TaskStartedMessage":
            starts[msg["task_id"]] = msg.get("tool_use_id")
        if msg["type"] == "TaskNotificationMessage":
            key = msg.get("tool_use_id") or starts.get(msg.get("task_id"))
            notes[key].append((idx, msg.get("status", "unknown")))
        if msg["type"] not in ("AssistantMessage", "UserMessage") or not isinstance(msg.get("content"), list):
            continue
        for b in msg["content"]:
            if b["type"] == "ToolUseBlock" and msg["type"] == "AssistantMessage":
                key = b["id"]
                if key in types:
                    raise ValueError(f"duplicate tool use at {idx}")
                types[key] = b["name"]
                calls.append((idx, "sub" if msg.get("parent_tool_use_id") else "main", b))
            if b["type"] == "ToolResultBlock" and msg["type"] == "UserMessage":
                key = b["tool_use_id"]
                if key in replies:
                    raise ValueError(f"duplicate tool result at {idx}")
                replies[key] = (idx, b)
    linked = [Call(idx, actor, b["name"], b["input"], *replies.get(b["id"], (-1, None)),
                   notes.get(b["id"], [])) for idx, actor, b in calls]
    statuses = Counter((types.get(key, "unknown"), status)
                       for key, events in notes.items() for _, status in events)
    return linked, statuses


def select_commands(rows, limit):
    """Never group repeated invocations. Reserve the last three checks first."""
    checks = [i for i, row in enumerate(rows) if row["check"]]
    chosen = set(checks[-3:])
    def take(i):
        if len(chosen) < limit and i is not None:
            chosen.add(i)
    take(next((i for i in reversed(checks) if rows[i]["phase"] == "before"), None))
    for i in reversed(checks[-3:]):
        take(rows[i].get("first_identical"))
    if checks:
        take(checks[0])
    if rows:
        take(len(rows) - 1)
    # Retain the most recent positive and negative summaries without a per-error bonus.
    for states in (("passed",), ("error", "failed", "aborted", "diagnostic")):
        take(next((i for i in reversed(checks) if rows[i]["status"] in states), None))
    for pool in (checks, range(len(rows))):
        rest = [i for i in pool if i not in chosen]
        count = min(limit - len(chosen), len(rest))
        for n in range(count):
            take(rest[(2*n+1)*len(rest)//(2*count)])
    return sorted(chosen)


def ledger(messages, passed):
    calls, notes = tool_calls(messages)
    counts = Counter(c.tool for c in calls)
    errors = Counter(c.tool for c in calls if c.reply and c.reply.get("is_error"))
    names = ["Bash", "Read", "Glob", "Grep", "Write", "Edit", "Agent"]
    names += sorted(set(counts) - set(names))
    lines = ["Tools: " + ", ".join(f"{n}={counts[n]} (err={errors[n]})" for n in names)]
    if notes:
        lines.append("Task notifications: " + ", ".join(
            f"{name} {status}={n}" for (name, status), n in sorted(notes.items())))
    for c in calls:
        if c.tool == "SendMessage" and c.reply and not c.reply.get("is_error"):
            try:
                payload = json.loads(body(c.reply))
            except ValueError:
                continue
            if isinstance(payload, dict) and payload.get("success") is False:
                lines.append(f"SendMessage @{c.at}: response success=false")
    edits = [c for c in calls if c.accepted_edit]
    paths = list(dict.fromkeys(c.args["file_path"] for c in edits))
    if paths:
        lines.append(f"Write/Edit paths ({len(paths)}): " + ", ".join(paths[:15])
                     + (f" (+{len(paths)-15} more)" if len(paths)>15 else ""))
    last = max(edits, key=lambda c: c.reply_at, default=None)
    rows, first_seen = [], {}
    for c in calls:
        if c.tool != "Bash":
            continue
        cmd = c.args["command"]
        status, detail = bash_status(c.reply, c.notes)
        phase = ("unanchored" if not last else "after" if c.at > last.reply_at else
                 "before" if c.at < last.at else "overlap")
        check = check_command(cmd)
        rows.append(dict(index=c.at, reply=c.reply_at, actor=c.actor, phase=phase,
                         command=command_excerpt(cmd, check), check=check,
                         first_identical=first_seen.setdefault(cmd, len(rows)),
                         status=status, detail=detail))
    selected = select_commands(rows, 4 if passed else 10)
    checks = [row for row in rows if row["check"]]
    after = [row for row in checks if row["phase"] == "after"]
    if last:
        lines.append(f"Last confirmed Write/Edit: @{last.at}->{last.reply_at} {last.actor} "
                     f"{last.tool} {last.args['file_path']}")
        later = [c for c in calls if c.tool in ("Write", "Edit") and c.at > last.at
                 and not c.accepted_edit]
        if later:
            lines.append(f"Later unconfirmed Write/Edit attempts: {len(later)}")
        lines.append(f"Post-last-edit checks: {len(after)} of {len(checks)} detected checks")
    else:
        lines.append(f"No confirmed Write/Edit. Detected checks: {len(checks)}")
    lines.append(f"Local Bash timeline (showing {len(selected)} of {len(rows)}):")
    for i in selected:
        row = rows[i]
        kind = "check" if row["check"] else "shell"
        phase = {"before": "pre-edit ", "after": "post-edit ", "overlap": "overlap ",
                 "unanchored": ""}[row["phase"]]
        result = row["reply"] if row["reply"] != -1 else "?"
        lines.append(f"  @{row['index']}->{result} {row['actor']} {phase}{kind} | "
                     f"{row['command']} -> {row['detail']}")
    audit = dict(uses=dict(counts), errors=dict(errors), missing_results=sum(c.reply is None for c in calls),
                 notifications={f"{n}.{s}": k for (n,s), k in notes.items()},
                 last_edit=[last.at, last.reply_at] if last else None,
                 selected=[rows[i]["index"] for i in selected], bash=rows)
    return lines, audit
