"""Read native Claude Code events. Only count calls to the installed extensions."""
from collections import Counter


def observe(messages, check, prompt):
    init = next((m["data"] for m in messages if m.get("subtype") == "init"), {})
    request = next((m for m in messages if m["type"] == "RunInput"), {})
    system = request.get("system_prompt") or {}
    assistants = [m for m in messages if m["type"] == "AssistantMessage"]
    results = {b["tool_use_id"]: not b.get("is_error") for m in messages if m["type"] == "UserMessage"
               for b in m["content"] if isinstance(b, dict) and b.get("type") == "ToolResultBlock"}
    loaded, names = {}, {}
    if "prompt" in check["loaded"]:
        loaded["prompt"] = bool(prompt) and prompt.strip() in system.get("append", "")
    for kind in ("skill", "agent"):
        if kind in check["loaded"]:
            key = kind + "s"
            names[kind] = {n for n in check[key] if n.startswith("flashrsi:")}
            loaded[kind] = bool(names[kind]) and names[kind].issubset(init.get(key, []))

    mcp = {}
    discovered = []
    if "tool" in check["loaded"]:
        server, = check["servers"]
        name = server["name"]
        mcp = {f"mcp__{prefix}{name}__{t}": t for t in server["tools"]
               for prefix in ("", "plugin_flashrsi_")}
        status = next((m for m in reversed(messages) if m["type"] == "MCPStatus"), {})
        servers = status.get("servers", init.get("mcp_servers", []))
        live = next((s for s in servers if s["name"] == name), {})
        discovered = live.get("tools", []) or [mcp[t] for t in init.get("tools", []) if t in mcp]
        # The SDK omits final MCPStatus at max_turns or timeout. Keep init evidence separate.
        loaded["tool"] = live.get("status") == "connected"
        if "servers" in status:
            loaded["tool"] &= set(discovered) == set(server["tools"])

    attempts, success, counts = Counter(), Counter(), Counter()
    for msg in assistants:
        for block in msg["content"]:
            if block.get("type") != "ToolUseBlock":
                continue
            tool, args = block["name"], block.get("input", {})
            kind, label = "", ""
            if tool in mcp:
                kind, label = "tool", mcp[tool]
            elif tool == "Skill" and args.get("skill") in names.get("skill", ()):
                kind, label = "skill", args["skill"]
            elif tool in ("Agent", "Task") and args.get("subagent_type") in names.get("agent", ()):
                kind, label = "agent", args["subagent_type"]
            if not kind:
                continue
            attempts[label] += 1
            if block["id"] not in results:
                counts["missing"] += 1
            elif results[block["id"]]:
                success[label] += 1
                counts["subagent" if msg.get("parent_tool_use_id") else "main"] += 1
            else:
                counts["error"] += 1

    hooks = [m["data"] for m in messages if m.get("subtype") == "hook_response"]
    if "tool" in check["loaded"] and success and "servers" not in status:
        loaded["tool"] = True
    if "hook" in check["loaded"]:
        loaded["hook"] = any(m.get("subtype") == "hook_started" for m in messages)
    return dict(changed=check["changes"], loaded=loaded, observed=bool(assistants),
                discovered=discovered, attempts=dict(attempts), success=dict(success), counts=dict(counts),
                hooks=dict(Counter(h["hook_event"] for h in hooks)),
                hook_exits=dict(Counter(str(h.get("exit_code")) for h in hooks)),
                assistant_turns=sum(not m.get("parent_tool_use_id") for m in assistants),
                models=sorted(set(m["model"] for m in assistants if m.get("model"))))


def issue(row):
    if row["rate_limit"]:
        return "rate limit"
    if not row["official_evaluation_performed"] or row["official_resolved"] is None:
        return "missing official verdict"
    if row["status"] == "error" and row["end"] != "max_turns" and not row["timeout"]:
        return "agent or infrastructure error"
    if any(n and n.startswith("mcp__") for n in row["permission_denials"]):
        return "MCP permission denied"
    components = row["components"]
    if not components["observed"]:
        return "missing assistant trace"
    if not all(components["loaded"].values()):
        return "check live extension loading"
    return None
