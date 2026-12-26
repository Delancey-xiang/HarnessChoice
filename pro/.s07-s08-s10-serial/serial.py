import ctypes
import hashlib
import json
import os
from datetime import datetime
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

queue = Path(__file__).resolve().parent
base = queue.parent / 'baseline42'
task_ids = (base / 'train1.txt').read_text().splitlines()

def log(message):
    print(datetime.now().astimezone().isoformat(timespec='seconds'), message, flush=True)

def read_json(path):
    return json.loads(path.read_text())

def one_trajectory(path):
    run = read_json(path)
    trajectory, = run['trajectories']
    return trajectory

def flash_result(job):
    candidates = list((base / 'runs' / job).glob('*/elapsed.txt'))
    if len(candidates) != 1:
        return False
    directory = candidates[0].parent
    r = read_json(directory / 'result.json')
    t = one_trajectory(directory / 'trajectories/000002-test.json')
    return r.get('test_tasks') == 1 and any(
        m.get('type') == 'SWEBenchProVerifier' and m.get('official_evaluation_performed') is True
        for m in t['messages']
    )

def flash_alive():
    pid = (base / 'flash-only.pid').read_text().strip()
    try:
        argv = (Path('/proc') / pid / 'cmdline').read_bytes().split(b'\0')
    except FileNotFoundError:
        return False
    return any(arg.endswith(b'flash-only.sh') for arg in argv)

def active_solver():
    for pid in Path('/proc').iterdir():
        if not pid.name.isdigit():
            continue
        try:
            args = (pid / 'cmdline').read_bytes().split(b'\0')
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
        if any(a.endswith((b'/one.py', b'/run_one.py', b'/run_once.py')) or a == b'one.py' for a in args):
            if any(a in {b'S', b'L'} or a == os.fsencode(base) for a in args):
                return True
    return False

def wait_flash():
    log('Waiting for existing Flash queue (L08 and L10)')
    while True:
        if flash_alive() or active_solver():
            time.sleep(25)
            continue
        if not all(flash_result(job) for job in ('L08', 'L10')):
            raise RuntimeError('Flash worker exited before both L08 and L10 have official scores')
        log('Flash finished; both official scores present')
        return

def judge_limit(trajectory):
    error = str(trajectory.get('error_message') or '')
    messages = [m for m in trajectory['messages'] if m.get('type') == 'ResultMessage']
    failed = any(str(m.get('api_error_status')) == '429' for m in messages)
    failed = failed or bool(re.search(r'\(429\)|\bHTTP\s+429\b|\bstatus(?: code)?\s+429\b', error, re.I))
    if not failed:
        return None
    if re.search(r'Free allocated quota exceeded|FreeTierOnly|free quota (?:has |is )?(?:exhausted|expired)|arrears|AccessDenied|budget limit', error, re.I):
        return 'other 429'
    if re.search(r'Throttling|rate.limit|Request rate increased too quickly|You exceeded your current quota|Allocated quota exceeded|Too many concurrent requests', error, re.I):
        return 'rate limit'
    return 'other 429'

def raw_solver(stage, job, record):
    if record.is_file():
        return one_trajectory(record)
    candidates = list((stage / 'artifacts' / job).glob('*/agent/flashrsi.json'))
    if len(candidates) == 1:
        return read_json(candidates[0])
    for path in record.parent.glob('000001-rollout.json'):
        return one_trajectory(path)
    return None

def exchange(a, b):
    libc = ctypes.CDLL(None, use_errno=True)
    swap = libc.renameat2
    swap.argtypes = [ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint]
    swap.restype = ctypes.c_int
    if swap(-100, os.fsencode(a), -100, os.fsencode(b), 2):
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err), str(b))

def verify(stage, job, index, directory, track, trajectory):
    messages = trajectory['messages']
    receipt, = (m for m in messages if m.get('type') == 'SWEBenchProVerifier')
    if receipt.get('official_evaluation_performed') is not True or task_ids[index - 1] not in str(receipt.get('task_id','')):
        raise RuntimeError('Missing or mismatched official verifier')
    regrade = Path(receipt['regrade_artifacts']['directory'])
    if regrade.resolve().parent != (stage / 'artifacts' / job).resolve():
        raise RuntimeError('Unexpected verifier result directory')
    verify_dir = regrade / 'verifier'
    reward = int((verify_dir / 'reward.txt').read_text().strip())
    required = re.findall(r'^Required tests(?: that passed)?: (\d+)', (verify_dir / 'test-stdout.txt').read_text(errors='replace'), re.M)
    total, passed = map(int, required)
    if not 0 <= passed <= total or total == 0 or not read_json(verify_dir / 'output.json'):
        raise RuntimeError('Missing complete native test output')
    summary = read_json(directory / 'result.json')
    if reward not in (0, 1) or bool(reward) != receipt.get('resolved') or bool(reward) != (passed == total) or summary.get('test_score') != reward or summary.get('status') != 'finished' or summary.get('test_tasks') != 1 or not (directory/'elapsed.txt').is_file():
        raise RuntimeError('Inconsistent official score')
    ending = next((m for m in reversed(messages) if m.get('type')=='ResultMessage'), {})
    return reward, passed, total, ending, receipt

def canonicalize(stage, path, track, job):
    changed = [path / x for x in ('config.yaml','result.json','evaluation.json')] + [track]
    for artifact in (stage / 'artifacts' / job).iterdir():
        changed.extend(artifact / x for x in ('result.json','manifest.json','artifacts/manifest.json'))
    old = os.fsencode(stage) + b'/'
    new = os.fsencode(base) + b'/'
    for f in changed:
        if f.is_file():
            before = f.read_bytes()
            if old in before:
                after = before.replace(old,new)
                if f.suffix == '.json':
                    json.loads(after)
                f.write_bytes(after)

def publish(stage, job, directory, track, reward):
    rels = (Path('artifacts') / job, Path('runs') / job, Path(f'{job}.log'))
    for r in rels:
        if (base / r).exists() != (job == 'S07'):
            raise RuntimeError(f'Canonical path changed before publish: {r}')
    if job == 'S07':
        old_result, = (base / 'runs/S07').glob('*/result.json')
        if hashlib.sha256(old_result.read_bytes()).hexdigest() != 'f054db4f5fa07413913db3307e0b5fae6cda6e8e63e3dc64e6f2c89890584519':
            raise RuntimeError('Original S07 changed during queue')
    canonicalize(stage, directory, track, job)
    done=[]
    try:
        for r in rels:
            source, dest = stage / r, base / r
            if job == 'S07':
                exchange(source,dest)
            else:
                source.rename(dest)
            done.append(r)
        if read_json(base / 'runs' / job / directory.name / 'result.json').get('test_score') != reward:
            raise RuntimeError('Score verification failed after publish')
    except BaseException:
        for r in reversed(done):
            source, dest = stage / r, base / r
            if job == 'S07':
                exchange(source,dest)
            else:
                dest.rename(source)
        raise

def run_job(index):
    job = f'S{index:02d}'
    attempt = 0
    while True:
        if active_solver():
            raise RuntimeError('Another model job is active')
        attempt += 1
        stage = Path(tempfile.mkdtemp(prefix=f'.serial-{job}-try{attempt}-',dir=queue.parent))
        for name in ('inputs','images'):
            (stage / name).symlink_to(base / name, target_is_directory=True)
        log(f'{job} start attempt {attempt} in {stage.name}')
        with (stage/f'{job}.log').open('xb') as output:
            proc = subprocess.run([sys.executable,'-B','-u',str(queue/'run_one.py'),str(base),str(stage),str(index)],
                                  cwd=base,stdout=output,stderr=subprocess.STDOUT)
        directories = list((stage / 'runs' / job).glob('evaluation-*'))
        if len(directories) != 1:
            raise RuntimeError(f'{job} missing run directory; candidate retained at {stage.name}')
        directory, = directories
        track = directory/'trajectories/000002-test.json'
        trajectory = raw_solver(stage,job,track)
        if trajectory is None:
            raise RuntimeError(f'{job} missing SDK record; candidate retained at {stage.name}')
        limited = judge_limit(trajectory)
        if limited == 'rate limit':
            cooldown = min(65 * 2**min(attempt-1,3),300)
            log(f'{job} attempt {attempt} HTTP 429 rate limit; retry after {cooldown}s; preserved {stage.name}')
            time.sleep(cooldown)
            continue
        if limited:
            raise RuntimeError(f'{job} 429 outside recognized rate limits; candidate retained at {stage.name}')
        if proc.returncode or not track.is_file():
            raise RuntimeError(f'{job} runner or summary error; candidate retained at {stage.name}')
        reward, passed, total, ending, receipt = verify(stage,job,index,directory,track,trajectory)
        if ending.get('terminal_reason') == 'api_error':
            raise RuntimeError(f'{job} non-rate API error; candidate retained at {stage.name}')
        publish(stage,job,directory,track,reward)
        log(f'{job} official score {reward:.1f}; required tests {passed}/{total}; solver {receipt.get("solver_status")}; end {ending.get("terminal_reason") or ending.get("subtype") or receipt.get("solver_error")}; attempt {attempt}')
        shutil.rmtree(stage)
        return

if __name__ == '__main__':
    wait_flash()
    for index in (7,8,10):
        run_job(index)
    log('Serial queue complete')
