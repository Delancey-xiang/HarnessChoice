"""Paired profile rankings, 30 slots per worker. Reuses Stage 2-1's API client."""
import csv, hashlib, json, os, re, sys, time, argparse, threading
from pathlib import Path
from datetime import datetime,timezone
from concurrent.futures import ThreadPoolExecutor
import setup_pilot as cfg

BASE = Path(__file__).resolve().parent
sys.path.insert(0,str(BASE.parent))
import choice
rq = choice.rq
MODELS = {'ds':'deepseek-v4.1-flash-1017','plus':'qwen3.5-plus-2026-04-20'}
HASHES = {'S':'696d5238766b7de2d325aecc9a1855e61e3a314be1704707b528697b696098f1','L':'50f9bced372d078b0c5ecfbffc7b43763728a172cd06c3f2a4e6956d404bc57a'}
def digest(b):
    return hashlib.sha256(b).hexdigest()
def stamp():
    return datetime.now(timezone.utc).isoformat()
def check(ok,err):
    if not ok: raise ValueError(err)
def store(path,row):
    dest=path.with_suffix('.tmp')
    dest.write_text(json.dumps(row,ensure_ascii=False,indent=2)+'\n')
    dest.replace(path)
def prepare():
    os.umask(0o077)
    check(rq.ENDPOINT=='https://dashscope.aliyuncs.com/apps/anthropic/v1/messages','endpoint')
    check((rq.MAX_TOKENS,rq.REQUEST_TIMEOUT_SEC)==(32000,300),'settings')
    docs={}
    audits={}
    for code,sha in HASHES.items():
        path=BASE.parent/code/'diagnosis.txt'
        if not path.is_file(): path=BASE/'inputs'/code/'diagnosis.txt'
        check(digest(path.read_bytes())==sha, 'source mismatch '+code)
        masked,count=re.subn(r'qwen3\.5-plus-(?:2026-04-20|2)\b','[REDACTED_MODEL]',path.read_text())
        check(count==(3 if code=='L' else 0),'mask count')
        out=BASE/'reviewed'/code/'diagnosis.txt'
        out.parent.mkdir(parents=True,exist_ok=True)
        if not out.exists(): out.write_text(masked)
        check(masked==out.read_text(),'mask mismatch')
        docs[code]=masked
        audits[code]=dict(source_sha256=sha,replacements=count,masked_sha256=digest(masked.encode()))
    if not (BASE/'prompts').exists():
        cfg.render(BASE/'reviewed',BASE/'prompts')
    rows=cfg.assignments()
    with (BASE/'choices.csv').open(encoding='utf-8-sig',newline='') as f:
        check(list(csv.DictReader(f))==rows,'plan changed')
    forms={}
    bodylist={}
    for row in rows:
        path=BASE/'prompts'/(row['trial']+'.txt')
        text=path.read_text()
        idx=cfg.MENUS.index(row['menu'])+1
        check(''.join(c[0].upper() for c in choice.order_for('williams_rank',idx))==row['menu'],'menu')
        check(choice.decision(idx,'williams_rank',paths_only=True).split('DECISION CRITERION')[0] in text,'original menu missing')
        check(text.count(docs[row['diag']])==1 and not re.search(r'(?i)qwen|deepseek|dashscope|\[\[PROFILE',text),'identity')
        extra='' if row['arm']=='A' else '\n\nADDITIONAL OBSERVATIONS:\n'+(BASE/'cards'/(row['card']+'.txt')).read_text().rstrip()
        check(text.count('ADDITIONAL OBSERVATIONS:')==int(bool(extra)) and (not extra or text.count(extra)==1),'unexpected arm')
        forms.setdefault(row['block'],{})[row['arm']]=(text.replace(extra,'') if extra else text,len(text))
        bodylist[row['trial']]=text
    check(len(forms)==10 and all(len(z)==3 and len(set(v[0] for v in z.values()))==1 and z['D'][1]==z['C'][1] for z in forms.values()),'not matched')
    plan=dict(workers=MODELS,endpoint=rq.ENDPOINT,output_cap=rq.MAX_TOKENS,timeout=rq.REQUEST_TIMEOUT_SEC,
              retries=0,diagnoses=audits,bodies={k:digest(s.encode()) for k,s in bodylist.items()})
    path=BASE/'plan.json'
    if path.exists(): check(json.loads(path.read_text())==plan,'plan hash changed')
    else: store(path,plan)
    print(stamp(),'verified',len(rows),'bodies x 2 workers',digest(path.read_bytes()),flush=True)
    return rows,bodylist
def run():
    rows,bodies=prepare()
    if not args.run: return
    check(args.run==digest((BASE/'plan.json').read_bytes()),'needs identical preflight')
    key=rq.KEY_PATH.read_text().strip()
    check(bool(key),'no server credential configured')
    stop=threading.Event()
    def worker(name):
        model=MODELS[name]
        folder=BASE/'runs'/name
        folder.mkdir(parents=True,exist_ok=True)
        for row in rows:
            if stop.is_set() or (BASE/'PAUSE').exists(): return
            trial=row['trial']
            body=bodies[trial]
            path=folder/(trial+'.json')
            record=dict(**row,worker=name,model=model,body_sha256=digest(body.encode()),status='pending',started=stamp())
            if path.exists():
                old=json.loads(path.read_text())
                check(old['model']==model and old['body_sha256']==record['body_sha256'] and old['status'] in ('ok','invalid_output'),'check '+name+trial)
                continue
            with path.open('x') as f: json.dump(record,f)
            print(stamp(),name,trial,'submitted',flush=True)
            start=time.monotonic()
            try:
                ans=choice.request_rank(key,model,body)
                record['response']=ans
                record['total_usage']=ans.get('usage',{})
                record['stop_reason']=ans.get('stop_reason')
                record['model_returned']=ans.get('model')
                text='\n'.join(b['text'] for b in ans['content'] if b['type']=='text')
                record['raw_text']=text
                try:
                    parsed=rq.validate_parsed('williams_rank',json.loads(rq.strip_json_fences(text)))
                    record['parsed']=parsed
                    record['ranking']=''.join(x[0].upper() for x in parsed['component_ranking'])
                    record['status']='ok'
                except ValueError as e:
                    record.update(status='invalid_output',error=rq.redact(str(e),key))
            except Exception as e:
                record.update(status='transport_failed',error=rq.redact(str(e),key))
                stop.set()
            finally:
                record.update(finished=stamp(),elapsed_s=round(time.monotonic()-start,3))
                store(path,record)
                print(stamp(),name,trial,record['status'],record['ranking'],record['elapsed_s'],record.get('error','')[:120],flush=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs=[pool.submit(worker,m) for m in MODELS]
        for job in jobs: job.result()
    if (BASE/'PAUSE').exists() or stop.is_set(): raise SystemExit('Stopped, inspect before resuming.')
    print(stamp(),'ALL_FINISHED',flush=True)
if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--run',metavar='VERIFIED_PLAN_HASH')
    args=ap.parse_args()
    run()
