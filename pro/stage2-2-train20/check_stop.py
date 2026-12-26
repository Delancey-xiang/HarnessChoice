"""Run inside the network-disabled image, using the frozen Stop hook and the normal turn limit."""
import asyncio
import json
import threading
from http.server import HTTPServer
from pathlib import Path

from flashrsi.agents.claude_code import ClaudeCode
from flashrsi.core import Snapshot
from test_components import Fixture


async def main():
    folder = Path("/probe/candidate")
    snapshot = Snapshot.load(folder / "snapshot.json")
    cfg = json.loads((folder / "target-runtime.json").read_text())
    with HTTPServer(("127.0.0.1", 0), Fixture) as stub:
        stub.requests = []
        threading.Thread(target=stub.serve_forever, daemon=True).start()
        cfg["llm"].update(api_key="offline", base_url=f"http://127.0.0.1:{stub.server_port}")
        agent = ClaudeCode(cfg)
        agent.update(snapshot)
        try:
            record = await agent.run("Offline load check: reply OK.", working_dir=Path.cwd())
        finally:
            stub.shutdown()
    stops = [m["data"]["exit_code"] for m in record.messages
             if m.get("subtype") == "hook_response" and m["data"]["hook_event"] == "Stop"]
    print(json.dumps(dict(status=record.status, snapshot=snapshot.id, stops=stops,
                          max_turns=cfg["max_turns"], error=record.error_message)))
    assert record.status == "finished" and stops[-1] == 0


if __name__ == "__main__":
    asyncio.run(main())
