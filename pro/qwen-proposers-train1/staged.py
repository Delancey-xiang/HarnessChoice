"""Bound Train 1 image caching to available space. Never prune shared Docker data."""
import os, json, time, subprocess as sp, re, fcntl, shutil, signal, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent
B=Path(os.environ['B'])
CACHE=ROOT/'images'
G=2**30
TASKS=(B/'train1.txt').read_text().splitlines()
assert len(set(TASKS))==len(TASKS)==10 and all(re.fullmatch('instance_[A-Za-z0-9_.-]+',t) for t in TASKS)
ORDER=[5,1,2,3,4,6,7,8,9,10]

def image(i):
    tag='ghcr.io/scaleapi/swe-bench_pro-v2:'+TASKS[i-1]
    assert tag in (B/'inputs'/TASKS[i-1]/'task.toml').read_text()
    return tag

def expected(i):
    return (B/'images'/f'{i}.ok').read_text().strip()

def inspect(i):
    p=sp.run(['docker','image','inspect','-f','{{.Os}}/{{.Architecture}} {{.Size}} {{.Id}}',image(i)],capture_output=True,text=True)
    if p.returncode:
        if 'no such image' not in p.stderr.lower() and 'no such object' not in p.stderr.lower():
            raise RuntimeError('Docker inspect failed for '+str(i))
        return None
    # Docker storage size can vary by a filesystem block. Match immutable image digest.
    ids={line.split()[1] for log in (B/'images').glob(f'{i}.*log')
         for line in log.read_text(errors='replace').splitlines() if line.startswith('Digest: sha256:')}
    platform,_,image_id=p.stdout.split()
    assert platform==expected(i).split()[0]=='linux/amd64' and ids=={image_id}, (i,ids,image_id)
    return p.stdout.strip()

def complete(i):
    for role in 'SL':
        for worker in ['flash','plus']:
            absent=ROOT/'evaluation'/(role+'-'+worker+'-unavailable.json')
            if absent.is_file() and json.loads(absent.read_text())==dict(role=role,worker=worker,n=10,status='no_eligible_candidate'):
                continue
            p=ROOT/'evaluation'/'runs'/role/worker/f'{i:02d}'/'cell.json'
            if not p.is_file(): return False
            row=json.loads(p.read_text())
            if not (row['official_evaluation_performed'] and type(row['official_resolved']) is bool and
                    row['task']=='swebench-pro/'+TASKS[i-1] and row['role']==role and row['branch']==worker
                    and not row['rate_limit']): return False
    return True

def release(i):
    # Only this job's previously absent, reproducible cache entries are eligible.
    marker=CACHE/f'{i}.owned'
    if not marker.exists() or (CACHE/f'{i}.released').exists() or not complete(i): return False
    identity=inspect(i)
    if not identity or identity!=marker.read_text().strip(): return False
    used=sp.check_output(['docker','ps','-aq','--filter','ancestor='+image(i)],text=True).strip()
    if used: return False
    p=sp.run(['docker','image','rm','--no-prune',image(i)],capture_output=True,text=True)
    if p.returncode: return False
    (CACHE/f'{i}.released').write_text(identity+chr(10))
    print('released temporary cache after all eligible evaluations',i,flush=True)
    return True

def free():
    return shutil.disk_usage('/').free/G

def room(i):
    need=int(expected(i).split()[1])/G
    limit=max(19+need,16+1.50*need)
    began=time.monotonic()
    waiting=False
    while free()<limit:
        for j in ORDER[:ORDER.index(i)]:
            if release(j): break
        if free()>=limit: break
        if not waiting:
            print('waiting for finished tasks',i,'free GiB',round(free(),1),'need',round(limit,1),flush=True)
            waiting=True
        if time.monotonic()-began>18*3600: raise RuntimeError('disk wait timeout')
        time.sleep(60)

def main():
    os.umask(0o077)
    CACHE.mkdir(exist_ok=True)
    lock=(CACHE/'staged.lock').open('a')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    if '--resume-initial' in sys.argv:
        pid=int((ROOT/'initial-pull.pid').read_text())
        cmd=Path('/proc')/str(pid)/'cmdline'
        while cmd.exists() and image(5).encode() in cmd.read_bytes().split(bytes([0])): time.sleep(10)
    for i in ORDER:
        if complete(i): continue
        identity=inspect(i)
        own=False
        # The first version recorded its own fresh pulls in this directory.
        log=CACHE/f'{i}.log'
        if identity and i==5 and '--resume-initial' in sys.argv and log.exists() and 'Downloaded newer image for '+image(i) in log.read_text(): own=True
        for attempt in range(3):
            if identity: break
            room(i)
            print('pull',i,attempt+1,'free GiB',round(free(),2),flush=True)
            offset=log.stat().st_size if log.is_file() else 0
            with log.open('a') as handle:
                sp.run(['timeout','7200','docker','pull','--platform','linux/amd64',image(i)],stdout=handle,stderr=sp.STDOUT)
            identity=inspect(i)
            if identity:
                own='Downloaded newer image for '+image(i) in log.read_bytes()[offset:].decode(errors='replace')
                break
            time.sleep(45)
        if not identity: raise RuntimeError('image unavailable '+str(i))
        if own: (CACHE/f'{i}.owned').write_text(identity+chr(10))
        marker=CACHE/f'{i}.ok'
        tmp=marker.with_suffix('.tmp'); tmp.write_text(identity+chr(10)); tmp.replace(marker)
        print('verified',i,'temporary',own,'free GiB',round(free(),2),flush=True)
    print('Train 1 images ready or already scored',flush=True)
if __name__=='__main__':
    main()
