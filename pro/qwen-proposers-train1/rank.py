"""Reuse the original DS prompt generator and validator. One writer per proposer."""
import sys, os, json, fcntl, importlib.util, hashlib
from pathlib import Path

BASE = Path(__file__).resolve().parent
DS = BASE.parent / 'rq1-choice-realistic'
MODELS = {'flash': 'qwen3.5-flash', 'plus': 'qwen3.5-plus-2026-04-20'}
source = DS / 'run_verified_resume.py'
if not source.is_file():
    source = DS / 'run.py'
assert hashlib.sha256(source.read_bytes()).hexdigest() == '575d13e6a2185409c6df09d307d90258c44df86680990484d35575e59936dd5f'
spec = importlib.util.spec_from_file_location('dsrank', source)
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)

def main(worker, action):
    os.umask(0o077)
    r.MODEL = MODELS[worker]
    r.ROOT = BASE / worker
    r.ROOT.mkdir(exist_ok=True)
    lock = (r.ROOT / 'ranking.lock').open('a')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    texts, hashes = r.load_diagnoses()
    assert r.ENDPOINT == 'https://dashscope.aliyuncs.com/apps/anthropic/v1/messages'
    modes = ('shuffled_rank', 'fixed_rank')
    for mode in modes:
        ref = json.loads((DS / ('summary_' + mode + '.json')).read_text())['provenance']
        assert hashes == ref['diagnosis_sha256']
        for field in ('max_tokens', 'endpoint', 'request_timeout_sec'):
            assert r.request_config()[field] == ref[field]
        for role in 'SL':
            for i in range(1, 11):
                order = r.order_for(mode, i)
                assert order == ref['orders_used'][i-1]
                prompt = r.build_prompt(mode, order, texts[role])
                assert r.sha256_text(prompt) == ref['prompt_sha256_by_sample'][role][f'{i:02d}']
    print(worker, r.MODEL, '40/40 prompts match DS')
    if action == 'check':
        return
    if action not in ('pilot','run'):
        raise ValueError(action)
    original = r.run_one
    def guarded(*args, **kwargs):
        rec = original(*args, **kwargs)
        if rec['status'] == 'transport_failed':
            raise RuntimeError('Transport failure. Inspect the saved request before resuming.')
        return rec
    r.run_one = guarded
    for mode in modes:
        sys.argv = [str(source), '--mode', mode, '--workers', '1']
        if action == 'pilot':
            sys.argv.append('--pilot')
            return r.main()
        r.main()
    print('FINISHED',worker)

if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:]))
