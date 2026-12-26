"""Read completed Train 1 runs. No model calls or rescoring."""
import json
import re
from pathlib import Path

from summarize import summarize

BASE = Path(__file__).resolve().parent


def row(directory):
    info = summarize(directory)
    job = directory.parent.name
    logs = list((BASE / "artifacts" / job).glob("*/verifier/test-stdout.txt"))
    info["tests"] = None
    for log in logs:
        counts = re.findall(r"^Required tests(?: that passed)?: (\d+)", log.read_text(errors="replace"), re.M)
        if len(counts) == 2:
            info["tests"] = dict(total=int(counts[0]), passed=int(counts[1]))
    return info


def resources():
    samples = [list(map(int, line.split())) for line in (BASE / "resources.tsv").read_text().splitlines()
               if len(line.split()) == 5]
    return {key: round(fn(r[i] for r in samples) / 2**20, 3)
            for key, i, fn in [("peak_memory_GiB", 1, max), ("min_available_GiB", 2, min),
                               ("peak_disk_GiB", 3, max), ("min_disk_free_GiB", 4, min)]}


if __name__ == "__main__":
    rows = [row(p.parent) for p in sorted((BASE / "runs").glob("*/*/elapsed.txt"))]
    print(json.dumps({"resources": resources(), "runs": rows}, indent=2))

