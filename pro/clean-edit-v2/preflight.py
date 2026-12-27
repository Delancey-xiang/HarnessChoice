"""Check only the schedule, worker settings, archived requests and frozen observations."""
import json, re, hashlib, itertools
from pathlib import Path
from flashrsi._worker_prompt import instructions
import run
out=Path(__file__).resolve().parent
base=out.parent
def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()
def one(paths):
    x,=paths
    return x
def subset(w,side,branch):
    root=base/"clean-edit-v1"/"runs"/w/side/branch/"first"
    rec=json.loads(one((root/"trajectories").glob("*-worker.json")).read_bytes())
    msgs=rec["trajectory"]["messages"]
    req=one(m for m in msgs if m["type"]=="RunInput")
    cfg=one(m for m in msgs if m["type"]=="RunConfig")
    assert cfg['snapshot_id']==req['snapshot_id']==snapshot.id
    src=run.SIDES[side]+"_train20_facts.txt"
    old=(base/"clean-facts-v1"/src).read_text()
    new=run.facts(side)
    assert new==(base/"clean-facts-v2"/src).read_text()
    assert sha(new)==verified[run.SIDES[side]]["sha256"]
    assert len(re.findall(r"^=== T\d\d ",new,re.M))==20
    order=run.BRANCHES[branch]
    body=run.prompt(branch,side,order)
    assert req['prompt']==rec['prompt'] and rec['prompt'].count(old)==1
    assert rec['prompt'].replace(old,new)==body and body.count(new)==1
    assert req['system_prompt']=={"type":"preset","preset":"claude_code","append":"\n\n"+instructions(editing=True)}
    cfg1=cfg['config']
    cfg2=run.worker_config(w,order,"")
    for name,value in cfg2.items():
        if name!="llm":assert cfg1[name]==value, name
    for name,value in cfg2["llm"].items():
        if name!="api_key":assert cfg1["llm"][name]==value, name
    return dict(worker=w,side=side,branch=branch,order=order,model=cfg2["llm"]["model_name"],
                h0=snapshot.id,prior_prompt=sha(rec['prompt']),expected_prompt=sha(body),
                system_append=sha(req['system_prompt']['append']),v2_facts=sha(new),chars=len(body))
assert run.PRO==base
jobs=list(itertools.product(("ds","plus"),("S","L"),("Choose-One-1","Choose-One-2","Choose-One-3")))
assert jobs==run.JOBS
verified=json.loads((base/"clean-facts-v2/verified.json").read_bytes())["bundles"]
snapshot=run.Snapshot.load(run.H0)
run.check(snapshot)
result=[subset(*j) for j in jobs]
assert len(result)==12 and len({r["expected_prompt"] for r in result})==6
(out/"preflight.json").write_text(json.dumps(result,indent=2)+"\n")
print("Preflight OK: 12 v1 pairs, 6 full prompt variants, only evidence changed.")
