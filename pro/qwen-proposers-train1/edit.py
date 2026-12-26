"""Train 1 Choose-One, change only the proposer in the frozen DS configuration."""
import sys, json, os, asyncio, fcntl, hashlib, importlib.util, importlib.metadata
from collections import Counter
from pathlib import Path
from rank import BASE, MODELS, r

OLD = BASE.parent / 'rq1-choose-one-repeats'
source = OLD / 'run.py'
def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
assert sha(source) == '2ae7e060cf6222aa331b3845eb5e62d68cd4c1fe9e1d99b3f19d92a578d931c3'
spec = importlib.util.spec_from_file_location('dsedit', source)
e = importlib.util.module_from_spec(spec)
spec.loader.exec_module(e)

def read(p):
    return json.loads(p.read_text())
def save(p, data):
    tmp=p.with_suffix('.tmp')
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2)+chr(10))
    tmp.replace(p)
def prompt_hash(p):
    return hashlib.sha256(read(p)['prompt'].encode()).hexdigest()

async def main(worker, action):
    os.umask(0o077)
    e.ROOT = root = BASE/worker/'edits'
    root.mkdir(exist_ok=True)
    lock = (root/'edit.lock').open('a')
    fcntl.flock(lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
    cfg,h0,train,terms,dx,meta = e.load_inputs()
    assert meta == read(OLD/'inputs.json')
    assert dx == r.load_diagnoses()[0]
    assert cfg['target_models'] == {'S':'qwen3.5-35b-a3b','L':'qwen3.8-flash'}
    assert meta['config_sha256']=='f81286e3c60f9c8eee847f0f0a47e349a435b8d97cbe905ef6c11dc387c868f3'
    cfg['worker']['llm']['model_name'] = MODELS[worker]
    prompts={}
    for role in 'SL':
        hashes={prompt_hash(p) for p in (OLD/'runs'/role).glob('*/trajectories/*-worker.json')}
        prompts[role], = hashes
    meta.update(worker=cfg['worker'],targets=cfg['target_models'],prompt_sha256=prompts,
        sdk=importlib.metadata.version('claude-agent-sdk'),runner_sha256=sha(source),
        adapter_sha256=sha(BASE.parents[1]/'src/flashrsi/agents/claude_code/__init__.py'),
        selection='First accepted single-component sample per role, in numerical order, with no task mentions and passing offline load. No access to scores for selection.')
    print(worker, MODELS[worker],meta['sdk'], 'DS inputs verified',prompts)
    if action=='check':
        return
    assert action in ('pilot','run')
    if (root/'inputs.json').exists():
        assert meta == read(root/'inputs.json')
    else:
        save(root/'inputs.json',meta)
    key=(Path.home()/'.swe-b42-key').read_text().strip()
    assert key
    rows=[]
    for i in range(1, 2 if action=='pilot' else 11):
        for role in 'SL':
            path=root/'runs'/role/f'{i:02d}'
            if (path/'result.json').exists():
                row=read(path/'result.json')
            else:
                if path.exists():
                    raise RuntimeError('Inspect incomplete Worker '+str(path))
                print('start',worker,role,i,flush=True)
                row=await e.sample(cfg,key,h0,train[role],role,i,terms,dx[role])
            assert (row['role'],row['sample'])==(role,i)
            if row['trace']:
                assert prompt_hash(root/row['trace'])==prompts[role], 'edit prompt changed'
            if row['choice'] in e.CODE.values():
                assert row['trace']
            if row['reason'] and e.re.search('429|401|403|rate_limit|invalid.*model|unauthorized',row['reason'],e.re.I):
                raise RuntimeError('API failure, inspect sample')
            rows.append(row)
            save(root/'summary.json',dict(provenance=meta,rows=rows,counts={side:dict(Counter(a['choice'] for a in rows if a['role']==side)) for side in 'SL'}))
    print('FINISHED',worker,action,len(rows))

if __name__=='__main__':
    asyncio.run(main(*sys.argv[1:]))
