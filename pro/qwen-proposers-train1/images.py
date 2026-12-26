import json, os, shutil, subprocess as sp, time, re, hashlib
from pathlib import Path
B = Path(os.environ['B'])
root = Path(__file__).resolve().parent / 'images'
root.mkdir(exist_ok=True)
tasks = (B/'train1.txt').read_text().splitlines()
assert len(set(tasks)) == len(tasks) == 10
images = ['ghcr.io/scaleapi/swe-bench_pro-v2:' + t for t in tasks]
assert images[4] == (root.parent.parent/'step2a2-train42/load-image.txt').read_text().strip()
for i, t in enumerate(tasks, 1):
    assert re.fullmatch('instance_[A-Za-z0-9_.-]+', t)
    assert (B/'inputs'/t).is_dir()
    assert images[i-1] in (B/'inputs'/t/'task.toml').read_text()
def inspect(i):
    p = sp.run(['docker','image','inspect','-f','{{.Os}}/{{.Architecture}} {{.Size}} {{.Id}}',images[i-1]],capture_output=True,text=True)
    if p.returncode:
        return False
    assert p.stdout.startswith((B/'images'/f'{i}.ok').read_text().strip()+' '), (i, p.stdout)
    (root/f'{i}.ok').write_text(p.stdout)
    return True
for i in [5,1,2,3,4,6,7,8,9,10]:
    if not inspect(i):
        need = int((B/'images'/f'{i}.ok').read_text().split()[1])
        for attempt in range(3):
            assert shutil.disk_usage('/').free > 11*2**30+2*need, 'low disk'
            print('pull',i,attempt+1,flush=True)
            with (root/f'{i}.log').open('a') as log:
                sp.run(['timeout','1800','docker','pull','--platform','linux/amd64',images[i-1]],stdout=log,stderr=sp.STDOUT)
            if inspect(i):
                break
            time.sleep(15)
    print('image',i,'verified' if inspect(i) else 'unavailable',flush=True)
assert all(inspect(i) for i in range(1,11))
print('10 images verified')
