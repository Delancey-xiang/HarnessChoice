import json, random, re, subprocess
from collections import defaultdict, Counter
from pathlib import Path

def split(ids):
    rng = random.Random(42)
    groups = defaultdict(list)
    for name in sorted(ids):
        if name.startswith("instance_ansible__ansible-d62496fe416623e88b90139dc7917080cb04ce70-"):
            continue
        repo = re.split(r"-[0-9a-f]{40}(?:-|$)", name, maxsplit=1)[0]
        groups[repo].append(name)
    assert len(ids) == 642 and len(groups) == 11
    weights = {repo: len(tasks) for repo,tasks in groups.items()}
    total = sum(weights.values())
    assert total == 641
    for tasks in groups.values():
        rng.shuffle(tasks)
    used = Counter()
    manifest = {"seed":42, "source_count":642, "excluded":"previous Ansible d62496fe smoke", "splits":{}}
    for label,n in [("train1",10), ("train2",10), ("train3",10), ("dev",30), ("test",50)]:
        selected = []
        for _ in range(n):
            k = sum(used.values())+1
            repo = max(weights, key=lambda r: k*weights[r]-used[r]*total)
            used[repo]+=1
            selected.append(groups[repo].pop())
        rng.shuffle(selected)
        manifest["splits"][label] = selected
    assert len(set(sum(manifest["splits"].values(), []))) == 110
    return manifest

if __name__ == "__main__":
    import os
    root = Path(os.environ["V2"])
    ids = subprocess.check_output(["git","-C",root,"ls-tree","--name-only","HEAD:v2/tasks"], text=True).splitlines()
    data = split(ids)
    assert data == split(ids[::-1])
    with open("split_manifest.json","x") as f:
        json.dump(data,f,indent=2)
    Path("train1.txt").write_text("\n".join(data["splits"]["train1"])+"\n")
    print({s:len(v) for s,v in data["splits"].items()})

