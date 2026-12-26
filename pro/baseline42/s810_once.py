"""Run the two missing 35B baselines once, with no resubmission."""
import json
import re
import subprocess
import sys
from pathlib import Path

from report import BASE, row

JOBS = ("S08", "S10")
RATE = re.compile(r"\b429\b|throttl|exceeded your current quota|request rate increased too quickly",
                  re.IGNORECASE)


def disposition(trace, result, official, native_timeout=False):
    end = result.get("terminal_reason")
    error = str(trace.get("error_message") or "")
    if end == "api_error":
        error += " " + str(result.get("result") or "")
    if RATE.search(error):
        return "stop-429"
    if end == "api_error":
        return "stop-api-error"
    if not official:
        return "stop-no-official-score"
    if trace["status"] == "error" and end not in {"max_turns", "timeout"} and not native_timeout:
        return "stop-run-error"
    return "continue"


def verify(job):
    (elapsed,) = (BASE / "runs" / job).glob("*/elapsed.txt")
    directory = elapsed.parent
    trace = json.loads((directory / "trajectories/000002-test.json").read_text())["trajectories"][0]
    result = next((m for m in reversed(trace["messages"]) if m["type"] == "ResultMessage"), {})
    verdict = next((m for m in reversed(trace["messages"]) if m["type"] == "SWEBenchProVerifier"), {})
    state = disposition(trace, result, verdict.get("official_evaluation_performed") is True)
    if state == "stop-run-error":
        for path in (BASE / "artifacts" / job).glob("*/result.json"):
            exc = json.loads(path.read_text()).get("exception_info") or {}
            if exc.get("exception_message", "").startswith("Container agent exited with 124:"):
                state = "continue"
    info = row(directory)
    print(job, state, info["end"], info["official_resolved"], info["tests"], flush=True)
    return state


def main():
    for job in JOBS:
        if (BASE / "runs" / job).exists() or (BASE / f"{job}.log").exists():
            raise RuntimeError(f"{job} already has an attempt")
    for job in JOBS:
        with (BASE / f"{job}.log").open("x") as log:
            print("start", job, flush=True)
            proc = subprocess.run([sys.executable, "-u", "one.py", job[0], str(int(job[1:]))],
                                  cwd=BASE, stdout=log, stderr=subprocess.STDOUT)
        if proc.returncode:
            print(job, "stop-runner", proc.returncode, flush=True)
            return 1
        state = verify(job)
        if state != "continue":
            return 1
    print("35B requested runs complete", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

