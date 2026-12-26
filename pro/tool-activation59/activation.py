"""One eight-task pilot. Reuse the native Stage 2-2 setup, not its dispatch queue."""
import asyncio
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PREV = ROOT.parent / "stage2-2-train20"
sys.path.insert(0, str(PREV))
import experiment as prev
import run22

base = prev.base
TASKS = [(s, i) for s in ("train2", "train3") for i in range(1, 5)]
ARMS = ("T", "T+P", "P", "T+E")
COMMON = "After editing source files, verify your changes before finishing. "
GENERAL = COMMON + "Use a check of your choice."
EXPLICIT = COMMON + "Use the verify_changes tool for this check."
TEXT = {"P": GENERAL, "T+P": GENERAL, "T+E": EXPLICIT}
REUSE = {"flash": {("train2", 2), ("train2", 4), ("train3", 3)},
         "plus": {("train2", 1), ("train2", 4)}}


class Trial(prev.Job):
    @property
    def old(self):
        return self.branch == "T" and (self.split, self.index) in REUSE[self.model]

    @property
    def out(self):
        if self.old:
            return prev.Job(self.model, "T-L", self.split, self.index).out
        return ROOT / "runs" / self.path

    @property
    def folder(self):
        return ROOT / "candidates" / prev.ROLES[self.model] / self.branch


def trials():
    for turn in range(len(ARMS)):
        for pos, (split, index) in enumerate(TASKS):
            for offset, model in enumerate(prev.ROLES):
                yield Trial(model, ARMS[(turn + pos + offset) % len(ARMS)], split, index)


def build(model, arm):
    snapshot, runtime = prev.candidate(model, "H0" if arm == "P" else "T-L")
    if arm in TEXT:
        with snapshot.check_out() as folder:
            (folder / "CLAUDE.md").write_text(TEXT[arm] + "\n")
            new = snapshot.commit(folder)
        assert snapshot.changed_paths(new) == ("CLAUDE.md",)
        snapshot = new
    return snapshot, runtime


def settings(job, key):
    cfg, name = prev.config(job, key)
    cfg.agent.harbor.artifacts_dir = str(ROOT / "artifacts" / job.path)
    return cfg, name


def prepare():
    h0 = base.Snapshot.load(base.H0_PATH)
    folders = {}
    for model, role in prev.ROLES.items():
        for arm in ARMS:
            job = Trial(model, arm, *prev.FIRST)
            folder = folders[role, arm] = job.folder
            folder.mkdir(parents=True, exist_ok=True)
            snapshot, runtime = build(model, arm)
            snapshot.save(folder / "snapshot.json")
            base.write(folder / "target-runtime.json", runtime)
            base.write(folder / "review.json", {"status": "accepted", "paths": h0.changed_paths(snapshot)})
    split, index = prev.FIRST
    info = base.SPLITS[split]
    task = info["tasks"][index - 1]
    prev.probe.run(ROOT, task, info["inputs"] / task / "environment/docker-compose.yaml", folders)
    for key, folder in folders.items():
        check = prev.load_check(folder)
        assert check["status"] == "passed" and all(check["loaded"].values())
        if key[1] != "P":
            assert "verify_changes" in check["servers"][0]["tools"]
        print(*key, check["status"], check["loaded"])
    base.write(ROOT / "plan.json", [dict(j._asdict(), reuse=j.old) for j in trials()])


async def cell(job):
    if job.old or job.out.exists():
        raise RuntimeError(f"Refuse to repeat {job.path}")
    cfg, _ = settings(job, (Path.home() / ".swe-b42-key").read_text().strip())
    start = time.monotonic()
    directory, _ = await base._evaluate(cfg)
    elapsed = round(time.monotonic() - start, 2)
    (directory / "elapsed.txt").write_text(str(elapsed))
    row = run22.read_result(job, directory, elapsed)
    base.write(job.out / "cell.json", row)
    run22.log("done", job.path, row["official_resolved"], row["end"], row["estimated_api_cny"],
              row["components"]["success"])
    if row["issue"]:
        raise SystemExit(row["issue"])


async def dispatch(batch, lanes):
    todo = list(run22.pending(batch))
    queues = {m: iter([j for j in todo if j.model == m]) for m in prev.ROLES}
    stopped = asyncio.Event()

    async def lane(model):
        for job in queues[model]:
            if stopped.is_set() or (ROOT / "PAUSE").exists():
                stopped.set()
                return
            mem = int(Path("/proc/meminfo").read_text().split("MemAvailable:")[1].split()[0]) / 2**20
            disk = shutil.disk_usage(ROOT).free / 2**30
            if mem < 2 or disk < 15:
                run22.log("resource pause", mem, disk)
                stopped.set()
                return
            run22.log("start", job.path, f"mem={mem:.2f}", f"disk={disk:.2f}")
            child = await asyncio.create_subprocess_exec(
                sys.executable, "-B", "-u", __file__, "cell", *map(str, job))
            if await child.wait():
                stopped.set()
                run22.log("stopped", job.path)
                return

    await asyncio.gather(*(lane(m) for m in prev.ROLES for _ in range(lanes)))
    if stopped.is_set():
        raise SystemExit("Paused after in-flight tasks drained.")


async def run():
    jobs = [j for j in trials() if not j.old]
    assert len(jobs) == len(set(jobs)) == 59
    for folder in {j.folder for j in jobs}:
        prev.load_check(folder)
    first = [Trial("flash", "T+E", *prev.FIRST), Trial("plus", "T+P", *prev.FIRST)]
    run22.log("first pair included in 59")
    await dispatch(first, 1)
    await dispatch([j for j in jobs if j not in first], 2)
    assert not list(run22.pending(jobs))
    run22.log("complete", len(jobs))


if __name__ == "__main__":
    if sys.argv[1:] == ["prepare"]:
        prepare()
    elif sys.argv[1:] == ["run"]:
        asyncio.run(run())
    elif sys.argv[1] == "cell":
        _, _, model, arm, split, number = sys.argv
        job = Trial(model, arm, split, int(number))
        if job not in set(trials()):
            raise ValueError(job)
        asyncio.run(cell(job))
