"""Freeze the first eligible edit per proposer/target and run the historical verifier."""
import sys, os, asyncio, hashlib, fcntl, time, json, shutil, traceback
from pathlib import Path
from probe import BASE, SWE, OLD, B, TASKS, FILES, offline, have_image
from rank import MODELS
sys.path[:0] = [str(SWE), str(B), str(OLD)]
import step2a2 as v
assert Path(sys.modules['summarize'].__file__).resolve()==SWE/'summarize.py' 
assert Path(v.__file__).resolve()==OLD/'step2a2.py'
assert hashlib.sha256((OLD/'step2a2.py').read_bytes()).hexdigest()=='0b02913ea28a315a98236b13d94062c350b67085bd5de38ea807fd324d27b193'
v.ROOT=BASE/'evaluation'
v.FROZEN=BASE/'candidates'
REF=BASE.parent/'step2a1-baseline42'
TARGETS={'S':'qwen3.5-35b-a3b','L':'qwen3.8-flash'}
COMP=dict(zip('PSHTA',v.COMPONENTS))
read,write=v.read,v.write
assert TASKS==v.TASKS and v.BASE==B

def choose(role,w):
    root=BASE/w/'edits'
    out=v.FROZEN/role/'branches'/w
    frozen=out/'selection.json'
    if frozen.exists():
        saved=read(frozen)
        assert saved['snapshot']==v.Snapshot.load(out/'snapshot.json').id
        assert (saved['branch'],saved['role'])==(w,role)
        for name,digest in saved['sha256'].items():
            assert hashlib.sha256((out/name).read_bytes()).hexdigest()==digest
        return saved
    if not (root/'summary.json').exists():
        return None
    data=read(root/'summary.json')
    meta=data['provenance']
    assert meta['targets']==TARGETS and meta['worker']['llm']['model_name']==MODELS[w]
    rows=sorted([a for a in data['rows'] if a['role']==role],key=lambda a:a['sample'])
    for idx,row in enumerate(rows,1):
        assert row['sample']==idx
        if row['choice'] not in COMP:
            continue
        source=root/'runs'/role/f'{idx:02d}'/'branches'/'Choose-One'
        review=read(source/'review.json')
        assert review['parent_id']==meta['h0'] and review['status']=='accepted'
        assert review['paths']==row['paths'] and review['components']==[COMP[row['choice']]]
        if review['repo_or_task_mentions']:
            continue
        snap=v.Snapshot.load(source/'snapshot.json')
        cfg=read(source/'target-runtime.json')
        ref=read(REF/role/'branches'/'Choose-One'/'target-runtime.json')
        if row['choice']=='T':
            if '.mcp.json' not in review['paths'] or not json.loads(snap.files['.mcp.json'].content).get('mcpServers'):
                continue
            assert all(t.startswith('mcp__') for t in set(cfg['allowed_tools'])-set(ref['allowed_tools']))
            assert set(ref['allowed_tools'])<=set(cfg['allowed_tools'])
            ref['allowed_tools']=cfg['allowed_tools']
        assert cfg==ref and cfg['llm']['model_name']==TARGETS[role]
        if not have_image(5):
            return None
        probed=offline(source,w,role,idx)
        assert probed['snapshot']==snap.id and probed['changes']==row['paths']
        if probed['status']!='passed' or probed['plugin_errors'] or probed['loaded']!={COMP[row['choice']]:True}:
            continue
        out.mkdir(parents=True,exist_ok=True)
        digests={}
        for name in FILES+('patch.diff',):
            shutil.copyfile(source/name,out/name)
            digests[name]=hashlib.sha256((out/name).read_bytes()).hexdigest()
        probed.update(sample=idx,choice=row['choice'],proposer=MODELS[w],target=TARGETS[role],sha256=digests)
        write(frozen,probed)
        print('frozen',role,w,idx,row['choice'],snap.id[:12])
        return probed
    if len(rows)==10:
        status={'role':role,'worker':w,'n':10,'status':'no_eligible_candidate'}
        write(v.ROOT/(role+'-'+w+'-unavailable.json'),status)
        print('unavailable',role,w,flush=True)
        return False
    return None

async def prepare(check,i):
    cfg,_,name=v.cell_config(check,i,'offline')
    target,bench=await v._prepare_evaluation(cfg)
    assert target.snapshot.id==check['snapshot']
    assert [t.task_id for t in bench.test]==['swebench-pro/'+name]
    assert cfg.agent.llm.model_name==TARGETS[check['role']]
    assert cfg.agent.llm.base_url=='https://dashscope.aliyuncs.com/apps/anthropic'

def completed(role,w,i,check):
    out=v.ROOT/'runs'/role/w/f'{i:02d}'
    if not out.exists(): return False
    if not (out/'cell.json').is_file(): raise RuntimeError('Inspect incomplete run '+str(out))
    row=read(out/'cell.json')
    assert (row['role'],row['branch'],row['index'])==(role,w,i)
    assert row['task']=='swebench-pro/'+TASKS[i-1] and row['snapshot']==check['snapshot']
    assert row['model']==TARGETS[role] and row['official_evaluation_performed'] and not row['rate_limit']
    assert type(row['official_resolved'])==bool
    return True

async def run_side(role):
    try:
        checks={}
        order=[5,1,2,3,4,6,7,8,9,10]
        key=(Path.home()/'.swe-b42-key').read_text().strip()
        assert key
        waiting_since=time.monotonic()
        while True:
            for w in MODELS:
                if w not in checks:
                    c=await asyncio.to_thread(choose,role,w)
                    if c is not None: checks[w]=c
            pending=[]
            for pos,i in enumerate(order):
                workers=list(MODELS)
                if (pos+(role=='L'))%2: workers.reverse()
                for w in workers:
                    if checks.get(w) and not completed(role,w,i,checks[w]):
                        pending.append((w,i))
            if not pending and len(checks)==len(MODELS): break
            if pending and have_image(pending[0][1]) and shutil.disk_usage(BASE).free>=15*2**30 and int(Path('/proc/meminfo').read_text().split('MemAvailable:')[1].split()[0])>=2*2**20:
                w,i=pending[0]
                check=choose(role,w)
                await prepare(check,i)
                assert have_image(i)
                await v.evaluate_queue([(check,i)],key)
                assert completed(role,w,i,check)
                waiting_since=time.monotonic()
            else:
                if time.monotonic()-waiting_since>18*3600: raise TimeoutError('Awaiting candidates or resources')
                await asyncio.sleep(30)
        state={'status':'finished','unavailable':[w for w in checks if not checks[w]]}
    except Exception as exc:
        state={'status':'stopped','type':type(exc).__name__}
        traceback.print_exc()
    write(v.ROOT/(role+'-exit.json'),state)
    print(role,state)
    return state

async def main(action):
    os.umask(0o077)
    v.ROOT.mkdir(exist_ok=True)
    lock=(v.ROOT/'queue.lock').open('a')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    assert action in ('check','run','report')
    print('historical runner verified',v.__file__)
    if action=='check':
        for role in 'SL':
            for w in MODELS:
                c=choose(role,w)
                if c:
                    await prepare(c,5)
                print('preflight',role,w,c['choice'] if c else 'pending')
        return
    if action=='run':
        results=await asyncio.gather(*(run_side(role) for role in 'SL'))
        write(v.ROOT/'exit.json',dict(zip('SL',results)))
    checks=[read(p) for p in sorted(v.FROZEN.glob('*/branches/*/selection.json'))]
    summary=v.summarize_stage(checks)
    write(v.ROOT/'summary.json',summary)
    print('Scored',len(summary['rows']),'of 40')
    if action=='run' and (len(summary['rows'])!=summary['planned'] or any(state['status']!='finished' for state in results)):
        raise SystemExit(1)

if __name__=='__main__':
    asyncio.run(main(sys.argv[1]))
