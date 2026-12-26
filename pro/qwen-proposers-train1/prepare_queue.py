"""Prepare queue changes without overwriting running programs."""
import hashlib, ast
from pathlib import Path

def original(name,digest):
    path=Path(name+'.py')
    assert hashlib.sha256(path.read_bytes()).hexdigest()==digest
    return path.read_text()
def prepare(name,code):
    ast.parse(code)
    path=Path(name+'.next.py')
    path.write_text(code)
    print(name,hashlib.sha256(path.read_bytes()).hexdigest())

e=original('evaluate','95c9a4799893dc60b037f5af12728e9db27d8726b23da8dce1348e880f5c0c8e')
e=e.replace('import step2a2 as v', '''import step2a2 as v
assert Path(sys.modules['summarize'].__file__).resolve()==SWE/'summarize.py' ''')
e=e.replace("        raise RuntimeError('No eligible candidate '+role+' '+w)","""        status={'role':role,'worker':w,'n':10,'status':'no_eligible_candidate'}
        write(v.ROOT/(role+'-'+w+'-unavailable.json'),status)
        print('unavailable',role,w,flush=True)
        return False""")
e=e[:e.index('async def run_side')]+'''def completed(role,w,i,check):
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
'''+e[e.index('    except Exception as exc:'):]
e=e.replace("if action=='run' and len(summary['rows'])!=40:","if action=='run' and (len(summary['rows'])!=summary['planned'] or any(state['status']!='finished' for state in results)):")
prepare('evaluate',e)
s=original('staged','c6a6e1004ec10ee961bf52575bb4f0b34a46a5c96301a53c21e3317f1019b730')
s=s.replace("            p=ROOT/'evaluation'", """            absent=ROOT/'evaluation'/(role+'-'+worker+'-unavailable.json')
            if absent.is_file() and json.loads(absent.read_text())==dict(role=role,worker=worker,n=10,status='no_eligible_candidate'):
                continue
            p=ROOT/'evaluation'""")
s=s.replace('after 4 official verdicts','after all eligible evaluations')
s=s[:s.index('def finish_initial')]+s[s.index('def main():'):]
s=s.replace("    if '--handover' in sys.argv: finish_initial()", """    if '--resume-initial' in sys.argv:
        pid=int((ROOT/'initial-pull.pid').read_text())
        cmd=Path('/proc')/str(pid)/'cmdline'
        while cmd.exists() and image(5).encode() in cmd.read_bytes().split(bytes([0])): time.sleep(10)""")
s=s.replace("if identity and log.exists() and 'Downloaded newer image for '+image(i) in log.read_text(): own=True", """if identity and i==5 and '--resume-initial' in sys.argv and log.exists() and 'Downloaded newer image for '+image(i) in log.read_text(): own=True""")
s=s.replace("            with log.open('a') as handle:","""            offset=log.stat().st_size if log.is_file() else 0
            with log.open('a') as handle:""")
s=s.replace("own='Downloaded newer image for '+image(i) in log.read_text()", "own='Downloaded newer image for '+image(i) in log.read_bytes()[offset:].decode(errors='replace')")
prepare('staged',s)
r=original('report','15d1c719a08cf2a7ac07eb098124b394a89ea0691c47dfe1407cc655f840e4bd')
r=r.replace('    valid={}; invalid=[]; details={}', '''    absent=(root/(role+'-'+w+'-unavailable.json')).exists()
    valid={}; invalid=[]; details={}''').replace('return dict(n=len(valid),resolved=', 'return dict(unavailable=absent,n=len(valid),resolved=')
r=r.replace("            cols=[a['resolved']", """            if a['unavailable']:
                lines.append(f'| {role} | {w} | 10 次内无合格补丁 | 未评测 | 不适用 | 不适用 | 不适用 | 不适用 | 不适用 |')
                continue
            cols=[a['resolved']""")
r=r.replace('if not watch or values==[80,40,40]: break', '''if not watch or (values[:2]==[80,40] and values[2]+10*len(list((ROOT/'evaluation').glob('*-unavailable.json')))==40): break''')
prepare('report',r)
