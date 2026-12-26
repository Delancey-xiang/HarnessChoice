"""Run with networking disabled. The loopback fixture serves one canned answer."""

import asyncio
import json
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from flashrsi.agents.claude_code import ClaudeCode


class Fixture(BaseHTTPRequestHandler):
    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append(request)
        events = [
            (
                "message_start",
                {
                    "message": {
                        "id": "msg_probe",
                        "type": "message",
                        "role": "assistant",
                        "model": request["model"],
                        "content": [],
                        "usage": {"input_tokens": 10, "output_tokens": 1},
                    }
                },
            ),
            ("content_block_start", {"index": 0, "content_block": {"type": "text", "text": ""}}),
            ("content_block_delta", {"index": 0, "delta": {"type": "text_delta", "text": "OK"}}),
            ("content_block_stop", {"index": 0}),
            (
                "message_delta",
                {
                    "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                    "usage": {"output_tokens": 2},
                },
            ),
            ("message_stop", {}),
        ]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for name, fields in events:
            data = json.dumps(dict(type=name, **fields))
            self.wfile.write(f"event: {name}\ndata: {data}\n\n".encode())


def test_components():
    with HTTPServer(("127.0.0.1", 0), Fixture) as stub, tempfile.TemporaryDirectory() as tmp:
        stub.requests = []
        threading.Thread(target=stub.serve_forever, daemon=True).start()
        agent = ClaudeCode(
            {
                "timeout": 90,
                "llm": {
                    "model_name": "qwen3.5-9b",
                    "max_retries": 0,
                    "api_key": "offline-probe",
                    "base_url": f"http://127.0.0.1:{stub.server_port}",
                },
            }
        )
        h0 = agent.snapshot
        marker = Path(tmp) / "hook-ran"
        hook = {"type": "command", "command": f"touch {marker}"}
        tool = "from mcp.server import MCPServer\nm=MCPServer('demo')\n@m.tool()\ndef ping()->str: return 'ok'\nm.run()"
        files = {
            "CLAUDE.md": "SWE_OFFLINE_PROMPT_CHECK",
            "skills/probe-skill/SKILL.md": "---\nname: probe-skill\ndescription: Probe skill\n---\nSay OK.",
            "agents/probe-agent.md": "---\nname: probe-agent\ndescription: Probe agent\nmodel: inherit\n---\nSay OK.",
            "hooks/hooks.json": json.dumps({"hooks": {"UserPromptSubmit": [{"hooks": [hook]}]}}),
            ".mcp.json": json.dumps(
                {"mcpServers": {"demo": {"command": sys.executable, "args": ["-c", tool]}}}
            ),
        }
        with h0.check_out() as path:
            for name, value in files.items():
                (path / name).parent.mkdir(parents=True, exist_ok=True)
                (path / name).write_text(value)
            probe = h0.commit(path)
        assert set(h0.changed_paths(probe)) == set(files)
        agent.update(probe)
        try:
            result = asyncio.run(agent.run("Reply OK."))
        finally:
            stub.shutdown()
        init = next((e["data"] for e in result.messages if e.get("subtype") == "init"), {})
        servers = [
            s for e in result.messages if e.get("type") == "MCPStatus" for s in e.get("servers", [])
        ]
        loaded = {
            "P": any("SWE_OFFLINE_PROMPT_CHECK" in str(r.get("system")) for r in stub.requests),
            "S": "flashrsi:probe-skill" in init.get("skills", []),
            "H": marker.exists(),
            "T": any(
                s["name"] == "demo" and s["status"] == "connected" and "ping" in s["tools"]
                for s in servers
            ),
            "A": "flashrsi:probe-agent" in init.get("agents", []),
        }
        stream = any(r.get("stream") for r in stub.requests)
        print(
            json.dumps(
                {
                    "h0": h0.id,
                    "probe": probe.id,
                    "loaded": loaded,
                    "stream": stream,
                    "status": result.status,
                    "error": result.error_message,
                    "servers": servers,
                }
            )
        )
        assert result.status == "finished" and stream and all(loaded.values()), init
        assert ClaudeCode().snapshot.id == h0.id


if __name__ == "__main__":
    test_components()
