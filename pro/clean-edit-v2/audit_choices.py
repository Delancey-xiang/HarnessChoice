"""Summarize only the two existing batches. No imports from the experiment runner."""
import json,hashlib,csv,re,io,collections,sys
from pathlib import Path
from datetime import datetime,timezone
D=Path(__file__).resolve().parent
P=D.parent
def obj(p):
    return json.loads(p.read_bytes()) if p.is_file() else {}
def one(it):
    entry,=it
    return entry
def digest(data):
    return hashlib.sha256(data).hexdigest()
def text_sha(data):
    return digest(data.encode())
def comp(path):
    if path.endswith("CLAUDE.md"):return "prompt"
    if path.endswith(".mcp.json") or "servers/" in path:return "tool"
    for j in ["hooks","agents","skills"]:
        if j+"/" in path:return j[:-1]
    return "other"
def safe(s):
    return re.sub(r"(?i)sk-[a-z0-9_-]{10,}", "[redacted]", str(s or ""))
def snapshot(root,j,stage='first'):
    p=root/stage
    traces=list((p/"trajectories").glob("*-worker.json"))
    if not traces:return None
    tr=one(traces); record=obj(tr); t=record["trajectory"]; ms=t["messages"]
    cfg=one(x for x in ms if x['type']=='RunConfig')
    req=one(x for x in ms if x['type']=='RunInput')
    cfg_public={k:v for k,v in cfg['config'].items() if k!='llm'}
    cfg_public['llm']={k:v for k,v in cfg['config']['llm'].items() if k!='api_key'}
    assert req["prompt"]==record["prompt"]
    init=next((m["data"] for m in ms if m.get("subtype")=="init"),{})
    review=obj(p/'review.json');load=obj(p/'load.json')
    writes=[]
    for i,m in enumerate(ms):
        if m.get('type')!='AssistantMessage' or not isinstance(m.get('content'),list):continue
        for b in m['content']:
            if b.get('type')=='ToolUseBlock' and b.get('name') in ['Write','Edit']:
                path=b.get('input',{}).get('file_path','')
                writes.append(dict(at=i,kind=comp(path),filename=Path(path).name))
    usage=t.get('usage') or {}
    manifest=review.get('manifest') or {}
    first=next(iter(writes),{})
    return dict(record=str(tr.relative_to(P)),trace_sha256=digest(tr.read_bytes()),hash=text_sha(req['prompt']),
       system_sha256=text_sha(json.dumps(req['system_prompt'],sort_keys=True)),snapshot=req['snapshot_id'],
       config_sha256=text_sha(json.dumps(cfg_public,sort_keys=True)),
       agent=init.get('model'),cli=init.get('claude_code_version'),tools=sorted(init.get('tools',[])),
       status=t.get('status'), error=safe(t.get('error_message'))[:240],num_turns=usage.get('num_turns'),
       input_tokens=usage.get('input_tokens'),cache_read=usage.get('cache_read_input_tokens'),output_tokens=usage.get('output_tokens'),
       duration_ms=usage.get('duration_ms'),first_write=first,
       review=review.get('status'),scope=review.get("order_presented",[]),
       components=review.get("attempted_components",[]),paths=review.get("paths",[]),
       review_problem=safe(review.get("problem"))[:350],reason=safe(manifest.get("targeted_fix")),
       load=load.get('status'),load_problem=safe(load.get('error'))[:350],
       patch_sha256=digest((p/'patch.diff').read_bytes()) if (p/'patch.diff').exists() else None)
def summarize():
    entries=[]
    for j in obj(D/'preflight.json'):
        pt=Path('runs')/j['worker']/j['side']/j['branch']
        ref=P/'clean-edit-v1'/pt;current=D/pt
        before=snapshot(ref,j)
        after=snapshot(current,j)
        repaired=snapshot(current,j,'repaired')
        chk={}
        if after:
            chk={key:before[key]==after[key] for key in ('system_sha256','config_sha256','snapshot','agent','cli','tools')}
            chk.update(v1_prompt=before['hash']==j['prior_prompt'],v2_prompt=after['hash']==j['expected_prompt'],
                       menu=before['scope']==after['scope']==j['order'])
        entries.append(dict(worker=j['worker'],side=j['side'],branch=j['branch'],menu=''.join(t[0].upper() for t in j['order']),
                            before=before,prior_repair=snapshot(ref,j,'repaired'),after=after,repaired=repaired,verified=chk))
    return entries
def report():
    table=summarize()
    expected=obj(D/'source-files-before.json')
    unchanged=all((P/n).is_file() and (P/n).stat().st_mtime_ns==mtime and digest((P/n).read_bytes())==h for n,(h,mtime) in expected.items())
    paths={str(p.relative_to(P)) for base in ('clean-edit-v1','clean-facts-v1','clean-facts-v2') for p in (P/base).rglob('*') if p.is_file()}
    restricted=all(p.name.startswith('Choose-One-') and p.parent.parent.name in ['ds','plus'] for p in (D/'runs').glob('*/*/*') if p.is_dir())
    out=dict(checked_utc=datetime.now(timezone.utc).isoformat(),root=str(D),source_count=len(expected),content_mtime_unchanged=unchanged,
             source_list_unchanged=paths==set(expected),only_planned=restricted,schedule=len(table),
             worker_traces=len(list((D/'runs').glob('**/*-worker.json'))),rows=table)
    return out
def save(result):
    (D/'verified-choices.json').write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n')
    headers=['worker','side','branch','menu','v1_component','v2_component','v2_review','v2_load','v2_repaired_load','first_write','inputs_match','v2_turns','v2_trace']
    with (D/'paired-choices.csv').open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.writer(f);w.writerow(headers)
        for e in result['rows']:
            v=e['after'] or {}
            w.writerow([*[e[k] for k in headers[:4]],','.join(e['before']['components']),','.join(v.get('components',[])),v.get('review'),v.get('load'),
                        (e['repaired'] or {}).get('load'),v.get('first_write',{}).get('kind'),bool(e['verified']) and all(e['verified'].values()),v.get('num_turns'),v.get('record')])
if __name__=='__main__':
    result=report()
    if '--save' in sys.argv:save(result)
    if '--json' in sys.argv: print(json.dumps(result,ensure_ascii=False))
    else:
        print({k:v for k,v in result.items() if k!='rows'})
        for row in result['rows']:
            if not row['after']:continue
            z=row['after']
            print(row['worker'],row['side'],row['menu'],row['before']['components'],z['components'],z['review'],z['load'],(row['repaired'] or {}).get('load'),[k for k,v in row['verified'].items() if not v])
