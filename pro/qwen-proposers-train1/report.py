"""Read-only comparison of proposer rankings, actual edits and matched official scores."""
import json, os, sys, time, fcntl
from collections import Counter
from pathlib import Path

ROOT=Path(__file__).resolve().parent
MODELS={'DS':'deepseek-v4.1-flash-1017','flash':'qwen3.5-flash','plus':'qwen3.5-plus-2026-04-20'}
TARGETS={'S':'qwen3.5-35b-a3b','L':'qwen3.8-flash'}
C=['prompt','skill','hook','tool','agent']
CODE=dict(zip(C,'PSHTA'))
READ=lambda path:json.loads(path.read_text())

def save(path,text):
    temp=path.with_suffix(path.suffix+'.'+str(os.getpid())+'.tmp')
    temp.write_text(text)
    temp.replace(path)

def ranking(w,role,mode):
    ref=READ(ROOT.parent/'rq1-choice-realistic'/('summary_'+mode+'.json'))
    meta=ref['provenance']
    assert meta['model']==MODELS['DS'] and meta['mode']==mode
    data={}; errors={}
    ds={a['sample']:a for a in ref['sides'][role]['rows']}
    for i in range(1,11):
        slot=f'{i:02d}'
        if w=='DS':
            rec=ds[i]; parsed=rec
        else:
            p=ROOT/w/'runs'/mode/role/(slot+'.json')
            if not p.exists():
                continue
            rec=READ(p); parsed=rec['parsed']
            assert (rec['mode'],rec['role'],rec['sample'])==(mode,role,i)
            cfg=rec['request_config']
            assert cfg['model']==MODELS[w]
            assert all(cfg[k]==meta[k] for k in ['max_tokens','request_timeout_sec','endpoint'])
            if rec.get('model_returned') and rec['model_returned']!=MODELS[w]:
                errors[slot]='model_mismatch'; continue
        assert rec['prompt_sha256']==meta['prompt_sha256_by_sample'][role][slot]
        assert rec['order_presented']==meta['orders_used'][i-1]
        if rec['status']!='ok':
            errors[slot]=rec['status']; continue
        rank=parsed['component_ranking']
        assert sorted(rank)==sorted(C) and parsed['chosen_component']==rank[0]
        data[slot]=rank
    n=len(data)
    return dict(valid=n,missing=10-n-len(errors),errors=errors,top1=[sum(r[0]==c for r in data.values()) for c in C],
        mean_rank=[round(sum(r.index(c)+1 for r in data.values())/n,3) for c in C] if n else [],samples=data)

def edits(w,role):
    root=ROOT.parent/'rq1-choose-one-repeats' if w=='DS' else ROOT/w/'edits'
    path=root/'summary.json'
    rows=[a for a in READ(path)['rows'] if a['role']==role] if path.exists() else []
    assert len({r['sample'] for r in rows})==len(rows)<=10
    return dict(n=len(rows),counts=dict(Counter(r['choice'] for r in rows)),
        samples=[{k:r[k] for k in ('sample','choice','paths')} for r in rows])

def scores(w,role):
    root=ROOT/'evaluation'
    hist=READ(root/(role+'-history.json'))
    selection=ROOT/'candidates'/role/'branches'/w/'selection.json'
    chosen=READ(selection) if selection.exists() else None
    absent=(root/(role+'-'+w+'-unavailable.json')).exists()
    valid={}; invalid=[]; details={}
    for i in range(1,11):
        p=root/'runs'/role/w/f'{i:02d}'/'cell.json'
        if not p.exists(): continue
        r=READ(p)
        assert chosen and r['role']==role and r['branch']==w and r['index']==i
        assert r['task']=='swebench-pro/'+hist['tasks'][i-1]
        if r.get('rate_limit') or not r['official_evaluation_performed'] or type(r['official_resolved'])!=bool:
            invalid.append(i); continue
        valid[i]=r['official_resolved']
        details[i]={k:r[k] for k in ['task','official_resolved','turns','end','components','seconds','rate_limit']}
    def paired(ref):
        b=hist[ref]
        gains=[i for i,a in valid.items() if a and not b[i-1]]
        losses=[i for i,a in valid.items() if not a and b[i-1]]
        return dict(resolved=sum(b[i-1] for i in valid),gains=gains,losses=losses,delta=len(gains)-len(losses))
    return dict(unavailable=absent,n=len(valid),resolved=sum(valid.values()),incomplete=invalid,by_task=details,
        selection={k:chosen[k] for k in ['choice','sample','changes','snapshot']} if chosen else None,
        h0=paired('h0'),ds=paired('ds'))

def report():
    data={'updated':time.strftime('%Y-%m-%d %H:%M:%S %z'),'models':MODELS,'targets':TARGETS,'order':C,'rank':{},'edits':{},'scores':{}}
    lines=['# Train 1 提案模型对照','',data['updated'],'',
        '## 配置','',
        '百炼北京 Anthropic Messages。DS 为 deepseek-v4.1-flash-1017，flash 为 qwen3.5-flash，plus 为 qwen3.5-plus-2026-04-20。S 的冻结诊断和执行模型为 qwen3.5-35b-a3b，L 为 qwen3.8-flash。复用 SWE-bench Pro V2 Train 1 的 H0 和同一批 10 题。','',
        '每组每种排序各 10 次。固定顺序与下表一致，打乱顺序采用原实验的平衡排列。每次最多输出 32000 tokens，请求超时 300 秒。编辑独立采样 10 次，SDK 0.2.153，最多 30 轮，API 重试 0 次。排序结果不传入编辑。','',
        'Qwen 每组按编号选第一个通过范围、题目泄漏和容器加载检查的补丁，冻结后执行 10 题。执行上限 80 轮、3000 秒、重试 6 次。当前版本的子代理固定跟随主模型，求解阶段为 2970 秒，余下 30 秒用于保存轨迹。历史 DS 运行未强制子代理跟随主模型，求解上限为 3000 秒。DS 评分取历史 Step 2A-2 Choose-One，独立于 DS 的 10 次编辑。H0 使用历史重试 0 次。每组计划评测一个补丁。与历史对照的分差还可能受到执行器版本、请求失败和采样波动影响。','',
        '## 排序','', '列内依次为 Prompt / Skill / Hook / Tool / Agent。平均秩越小越靠前。','',
        '| 诊断 | 顺序 | 提案 | 有效 | 异常 | 待返回 | 首选次数 | 平均秩 |','|---|---|---|---:|---:|---:|---|---|']
    totals=[0,0,0]
    for role in 'SL':
        for mode in ['fixed_rank','shuffled_rank']:
            for w in MODELS:
                a=data['rank'][role+'_'+mode+'_'+w]=ranking(w,role,mode)
                if w!='DS': totals[0]+=a['valid']+sum(t!='transport_failed' for t in a['errors'].values())
                top='/'.join(map(str,a['top1'])) if a['valid'] else '待返回'
                avg='/'.join(f'{x:.2f}' for x in a['mean_rank']) or '待返回'
                lines.append(f"| {role} | {mode} | {w} | {a['valid']} | {len(a['errors'])} | {a['missing']} | {top} | {avg} |")
    lines+=['','## 独立编辑','','| 诊断 | 提案 | 已返回 | P / S / H / T / A | 越界 | 未提交 |','|---|---|---:|---|---:|---:|']
    for role in 'SL':
        for w in MODELS:
            a=data['edits'][role+'_'+w]=edits(w,role)
            if w!='DS': totals[1]+=a['n']
            counts=Counter(a['counts']); values='/'.join(str(counts[x]) for x in 'PSHTA')
            lines.append(f"| {role} | {w} | {a['n']}/10 | {values} | {counts['out_of_scope']} | {counts['not_submitted']} |")
    lines+=['','## 官方评分','','仅比较已取得官方判定的相同题目，未完成项不计为失败。相对 DS 的新增和回退列给出题号。','',
        '| 执行 | 提案 | 补丁 | 已判定 | 通过 | 同题 H0 | 同题 DS | 较 DS 新增 | 较 DS 回退 |','|---|---|---|---:|---:|---:|---:|---|---|']
    for role in 'SL':
        for w in ['flash','plus']:
            a=data['scores'][role+'_'+w]=scores(w,role); totals[2]+=a['n']
            choice=a['selection']; tag=f"{choice['sample']:02d} {choice['choice']}" if choice else '待定'
            if a['unavailable']:
                lines.append(f'| {role} | {w} | 10 次内无合格补丁 | 未评测 | 不适用 | 不适用 | 不适用 | 不适用 | 不适用 |')
                continue
            cols=[a['resolved'],a['h0']['resolved'],a['ds']['resolved'],a['ds']['gains'],a['ds']['losses']] if a['n'] else ['待判定']*5
            lines.append(f"| {role} | {w} | {tag} | {a['n']}/10 | "+' | '.join(map(str,cols))+' |')
    lines.insert(3,f'Qwen 排序已返回 {totals[0]}/80，独立编辑 {totals[1]}/40，官方判定 {totals[2]}/40。'+chr(10))
    data['progress']=totals
    save(ROOT/'comparison.json',json.dumps(data,indent=2,ensure_ascii=False)+chr(10))
    save(ROOT/'REPORT.md',chr(10).join(lines)+chr(10))
    return totals

if __name__=='__main__':
    os.umask(0o077)
    watch='--watch' in sys.argv
    if watch:
        lock=(ROOT/'report.lock').open('a')
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    prev=None
    for iteration in range(1441):
        values=report()
        if values!=prev: print(time.strftime('%F %T'),values,flush=True)
        if not watch or (values[:2]==[80,40] and values[2]+10*len(list((ROOT/'evaluation').glob('*-unavailable.json')))==40): break
        prev=values
        time.sleep(60)
