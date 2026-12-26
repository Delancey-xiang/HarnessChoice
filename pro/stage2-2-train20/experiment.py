"""Frozen Stage 2-2 candidates and Train-only evaluation matrix."""
from pathlib import Path
from typing import NamedTuple

import probe
import run_stage1 as base
from flashrsi.core import Snapshot

ROOT = Path(__file__).resolve().parent
FROZEN = ROOT.parent / "stage2-train20"
ROLES = {"flash": "S", "plus": "L"}
TOOLS = ("T-S", "T-L", "T-S+R", "T-L+R", "H0+R")
OTHERS = ("P-only", "H-only", "S-only", "S+R", "A-only", "A+R", "Choose-One")
BRANCHES = TOOLS + OTHERS
ROUTE = ("Review the available extensions before starting the task.\n"
         "When an extension is relevant to your current step, consider using it before "
         "implementing an equivalent workflow manually.")
TASKS = [("train2", i) for i in range(1, 10)] + [("train3", i) for i in range(1, 11)]
FIRST = ("train2", 4)


class Job(NamedTuple):
    model: str
    branch: str
    split: str
    index: int

    @property
    def path(self):
        return Path(self.model, self.branch, self.split, f"{self.index:02d}")

    @property
    def out(self):
        return ROOT / "runs" / self.path

    @property
    def folder(self):
        return ROOT / "candidates" / ROLES[self.model] / self.branch


def smoke():
    for a, b in (("T-S", "T-L"), ("T-L", "T-S")):
        yield Job("flash", a, *FIRST)
        yield Job("plus", b, *FIRST)


def jobs():
    # Rotate branch order over tasks. The first four cells also belong to the matrix.
    yield from smoke()
    for group in (TOOLS, OTHERS):
        for turn in range(len(group)):
            for pos, task in enumerate(TASKS):
                for offset, model in enumerate(ROLES):
                    branch = group[(turn + pos + offset) % len(group)]
                    if task == FIRST and branch in ("T-S", "T-L"):
                        continue
                    yield Job(model, branch, *task)


def candidate(model, branch):
    target = ROLES[model]
    tag = branch.removesuffix("+R")
    if tag.startswith("T-"):
        source, name = tag[-1], "T-only"
    else:
        source = target
        name = {"H0": "P-only", "A": "A-only", "S": "S-only"}.get(tag, tag)
    folder = FROZEN / source / "branches" / name
    runtime = base.read(folder / "target-runtime.json")
    runtime["llm"].update(model_name=base.MODELS[model]["model_name"], max_retries=6)
    snapshot = Snapshot.load(base.H0_PATH if tag == "H0" else folder / "snapshot.json")
    if tag != "H0":
        check = base.read(folder / "load.json")
        assert check["status"] == "passed" and snapshot.id == check["snapshot"]
    if branch.endswith("+R"):
        with snapshot.check_out() as checkout:
            (checkout / "CLAUDE.md").write_text(ROUTE)
            routed = snapshot.commit(checkout)
        assert snapshot.changed_paths(routed) == ("CLAUDE.md",)
        snapshot = routed
    return snapshot, runtime


def config(job, key):
    if (job.split, job.index) not in TASKS:
        raise ValueError("Not part of the 19-task panel")
    cfg, _, name = base.cell_config(job.model, job.split, 1, job.index, key)
    runtime = base.read(job.folder / "target-runtime.json")
    cfg.agent.allowed_tools = runtime["allowed_tools"]
    cfg.run.snapshot = str(job.folder / "snapshot.json")
    cfg.run.output_dir = str(job.out)
    cfg.agent.harbor.artifacts_dir = str(ROOT / "artifacts" / job.path)
    return cfg, name


def load_check(folder):
    check = base.read(folder / "load.json")
    if check["status"] != "passed":
        # The 1-turn stub cannot continue after a Stop reminder. Keep both records.
        extra = base.read(folder / "stop_check.json")
        assert check["loaded"] == {"hook": True} and not check["plugin_errors"]
        assert extra["status"] == "finished" and extra["snapshot"] == check["snapshot"]
        assert extra["stops"][-1] == 0 and extra["max_turns"] == 80
    assert check["snapshot"] == Snapshot.load(folder / "snapshot.json").id
    return check


def prepare():
    h0 = Snapshot.load(base.H0_PATH)
    assert h0.id == base.ClaudeCode().snapshot.id
    folders = {}
    for model, role in ROLES.items():
        for branch in BRANCHES:
            job = Job(model, branch, *FIRST)
            folder = folders[role, branch] = job.folder
            folder.mkdir(parents=True, exist_ok=True)
            snapshot, runtime = candidate(model, branch)
            snapshot.save(folder / "snapshot.json")
            base.write(folder / "target-runtime.json", runtime)
            base.write(folder / "review.json", {"status": "accepted", "paths": h0.changed_paths(snapshot)})
            cfg, _ = config(job, "offline")
            assert cfg.agent.llm.model_name == runtime["llm"]["model_name"]
            assert cfg.agent.permission_mode == runtime["permission_mode"] == "acceptEdits"
    meta = base.SPLITS[FIRST[0]]
    task = meta["tasks"][FIRST[1] - 1]
    probe.run(ROOT, task, meta["inputs"] / task / "environment/docker-compose.yaml", folders)
    for key, folder in folders.items():
        check = load_check(folder)
        print(*key, check["status"], check["loaded"],
              [(s["name"], len(s.get("tools", []))) for s in check["servers"]])


if __name__ == "__main__":
    prepare()
