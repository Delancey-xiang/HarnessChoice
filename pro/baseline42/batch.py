"""Resume Train 1 only, one independent slot per model."""
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

from report import BASE, row


def completed(job):
    directory = BASE / "runs" / job
    if not directory.exists():
        return False
    elapsed, = directory.glob("*/elapsed.txt")
    r = row(elapsed.parent)
    if not r["official_evaluation_performed"] or not r["tests"]:
        raise RuntimeError(f"Check official scoring for {job}")
    if job in {"S02", "L05"} and r["end"] == "api_error":
        return True  # Reviewed S02 quota error and L05 request timeout.
    if r["end"] in {"max_turns", "timeout"}:
        return True
    if r["end"] == "error":
        for path in (BASE / "artifacts" / job).glob("*/result.json"):
            exc = json.loads(path.read_text()).get("exception_info") or {}
            if exc.get("exception_message", "").startswith("Container agent exited with 124:"):
                return True  # Native timeout with completed official replay.
    if r["status"] == "error" or r["end"] == "api_error":
        raise RuntimeError(f"Review {job}: {r['end']}")
    return True


def ready(pending, active):
    occupied = {job[0] for job in active}
    for job in pending:
        if job[0] not in occupied and (BASE / f"images/{int(job[1:])}.ok").exists():
            occupied.add(job[0])
            yield job


def main():
    for job in ("L01", "S01", "S02"):
        if not completed(job):
            raise RuntimeError(f"Missing previous result {job}")
    pending = [job for i in range(1, 11) for job in (f"S{i:02}", f"L{i:02}") if not completed(job)]
    active = {}
    try:
        while pending or active:
            for job, proc in list(active.items()):
                if proc.poll() is not None:
                    del active[job]
                    if proc.returncode or not completed(job):
                        raise RuntimeError(f"Inspect {job}")
                    print("done", job, flush=True)
            if (BASE / "pause").exists():
                break
            available = int(Path("/proc/meminfo").read_text().split("MemAvailable:")[1].split()[0])
            if available < 2 * 1024**2 or shutil.disk_usage(BASE).free < 15 * 1024**3:
                raise RuntimeError("Low memory or disk space")
            for job in list(ready(pending, active)):
                with (BASE / f"{job}.log").open("x") as log:
                    active[job] = subprocess.Popen(
                        [sys.executable, "-u", "one.py", job[0], str(int(job[1:]))],
                        stdout=log, stderr=subprocess.STDOUT, cwd=BASE)
                pending.remove(job)
                print("start", job, flush=True)
            if pending and not active and (BASE / "images/errors").exists():
                raise RuntimeError("Check image downloads")
            time.sleep(5)
    finally:
        for proc in active.values():
            proc.wait()


if __name__ == "__main__":
    main()

