"""Launch each native evaluation once. A stopped queue never retries a started task."""
import argparse
import asyncio
import shutil
import sys
import time
from pathlib import Path

import run_stage1 as base
from experiment import ROOT, ROLES, TOOLS, OTHERS, Job, config, jobs, load_check, smoke
from observe import issue, observe


def log(*fields):
    print(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), *fields, flush=True)


def read_result(job, directory, elapsed):
    row = base.result_row(directory, job.model, job.split, 1, job.index, elapsed)
    check = load_check(job.folder)
    snapshot = base.Snapshot.load(job.folder / "snapshot.json")
    assert row["snapshot"] == snapshot.id and row["model"] == base.MODELS[job.model]["model_name"]
    assert row["task"] == "swebench-pro/" + base.SPLITS[job.split]["tasks"][job.index - 1]
    messages = base.read(directory / "trajectories/000002-test.json")["trajectories"][0]["messages"]
    prompt = snapshot.files.get("CLAUDE.md")
    components = observe(messages, check, prompt.content.decode() if prompt else "")
    row.update(branch=job.branch, role=ROLES[job.model], components=components,
               timeout=row["error"].startswith("Claude Code timed out after"))
    row["issue"] = issue(row)
    return row


async def evaluate(job):
    if job.out.exists():
        raise RuntimeError(f"Already started: {job.path}")
    cfg, _ = config(job, (Path.home() / ".swe-b42-key").read_text().strip())
    started = time.monotonic()
    directory, _ = await base._evaluate(cfg)
    elapsed = round(time.monotonic() - started, 2)
    (directory / "elapsed.txt").write_text(str(elapsed))
    row = read_result(job, directory, elapsed)
    base.write(job.out / "cell.json", row)
    log("done", job.path, "resolved", row["official_resolved"], "score", row["final_score"],
        "end", "timeout" if row["timeout"] else row["end"], "seconds", elapsed,
        "cny", row["estimated_api_cny"], "calls", row["components"]["success"])
    if row["issue"]:
        raise SystemExit(row["issue"])


def pending(batch):
    for job in batch:
        marker = job.out / "cell.json"
        if marker.exists():
            if base.read(marker)["issue"]:
                raise RuntimeError(f"Review {marker}")
        elif job.out.exists():
            raise RuntimeError(f"Incomplete attempt at {job.out}. No automatic retry.")
        else:
            yield job


async def run_batch(name, batch, lanes):
    todo = list(pending(batch))
    queues = {m: iter([j for j in todo if j.model == m]) for m in ROLES}
    stopped = asyncio.Event()
    log(name, "remaining", len(todo), "lanes per model", lanes)

    async def lane(model):
        for job in queues[model]:
            if stopped.is_set() or (ROOT / "PAUSE").exists():
                stopped.set()
                return
            mem = int(Path("/proc/meminfo").read_text().split("MemAvailable:")[1].split()[0]) / 2**20
            disk = shutil.disk_usage(ROOT).free / 2**30
            if mem < 2 or disk < 15:
                log("resource pause", job.path, mem, disk)
                stopped.set()
                return
            log("start", job.path, f"mem={mem:.2f}", f"disk={disk:.2f}")
            process = await asyncio.create_subprocess_exec(
                sys.executable, "-B", "-u", __file__, "cell", *map(str, job))
            if await process.wait():
                stopped.set()
                log("stopped", job.path, process.returncode)
                return

    await asyncio.gather(*(lane(model) for model in ROLES for _ in range(lanes)))
    if stopped.is_set():
        raise SystemExit(f"Paused during {name}. In-flight tasks drained.")
    log("complete", name, len(batch))


async def main(args):
    if args.mode == "cell":
        model, branch, split, index = args.cell
        job = Job(model, branch, split, int(index))
        if job not in set(jobs()):
            raise ValueError(job)
        await evaluate(job)
        return
    for folder in {j.folder for j in jobs()}:
        load_check(folder)
    if args.mode == "smoke":
        await run_batch("smoke", list(smoke()), 1)
        return
    if list(pending(smoke())):
        raise RuntimeError("Complete the four Tool checks before expanding.")
    for name, group in (("tools", TOOLS), ("other", OTHERS)):
        await run_batch(name, [j for j in jobs() if j.branch in group], args.lanes)
    log("finished", "Stage 2-2")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("smoke", "run", "cell"))
    parser.add_argument("cell", nargs="*")
    parser.add_argument("--lanes", type=int, choices=(1, 2), default=2)
    asyncio.run(main(parser.parse_args()))
