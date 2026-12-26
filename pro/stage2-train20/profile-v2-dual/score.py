"""Three-condition pilot. Local CSVs only, Python 3.9+, no model calls."""
import argparse
import csv
from collections import Counter
from itertools import product
from pathlib import Path
import random
from setup_pilot import (ROOT, TARGETS, ARMS, TASKS, CODE_COLUMNS, COLUMNS,
                         assignments, write)

COMP = dict(zip('PSHTA', ('Prompt', 'Skill', 'Hook', 'Tool', 'Agent')))
EVAL = ('target', 'component', 'task', 'resolved')
COMPARISONS = (('C','D','M 匹配相对错配'), ('C','A','G 正确画像增益'), ('A','D','L 错配损失'))


def require(test, msg):
    if not test:
        raise ValueError(msg)


def read(path, columns):
    with path.open(encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f)
        require(reader.fieldnames == list(columns), f'{path.name} 列名或顺序错误')
        out = []
        for row in reader:
            require(None not in row and None not in row.values(), f'{path.name} 第 {reader.line_num} 行列数不符')
            out.append({k:v.strip() for k,v in row.items()})
        return out


def rankings(path):
    data = read(path, COLUMNS)
    plan = assignments()
    require(len(data)==len(plan), '请保留全部 30 行。')
    data = {row['trial']:row for row in data}
    blocks, missing = {}, []
    for ref in plan:
        row = data.get(ref['trial'])
        require(row and all(row[k]==ref[k] for k in COLUMNS if k!='ranking'),
                f"缺行或分配有变化，请核查 {ref['trial']}")
        rank = row['ranking'].upper()
        if not rank:
            missing.append(row['trial'])
            continue
        require(sorted(rank)==sorted(COMP), f"{row['trial']} 应填写 PSHTA 的一个排列。")
        blocks.setdefault((row['target'],row['block']), {})[row['arm']] = rank
    require(not missing, f'缺 {len(missing)}/30 份有效排序，暂停判分。' + ', '.join(missing))
    return blocks


def top_votes(blocks):
    return Counter((t, arm, rank[0]) for (t,_),group in blocks.items() for arm,rank in group.items())


def difference(votes, left, right):
    return {(t,c):votes[t,left,c]-votes[t,right,c] for t in TARGETS for c in COMP}


def exact_p(blocks):
    # Hold A slots fixed. Under the sharp C/D null each C/D pair is exchangeable.
    pairs = [(t,group['C'][0],group['D'][0]) for (t,_),group in blocks.items()]
    def stat(signs):
        counts = Counter()
        for (t,x,y),s in zip(pairs,signs):
            counts[t,x] += s
            counts[t,y] -= s
        return sum(abs(v) for v in counts.values())
    obs = stat([1]*len(pairs))
    n = sum(stat(signs)>=obs for signs in product((1,-1),repeat=len(pairs)))
    return n, 2**len(pairs)


def summary(blocks, votes):
    for t in TARGETS:
        local = [x for (target,_),x in blocks.items() if target==t]
        print(t,' 每列 5 个菜单，顺序为 A / C / D。')
        for c,name in COMP.items():
            count = [votes[t,a,c] for a in ARMS]
            avg = [sum(x[a].index(c)+1 for x in local)/len(local) for a in ARMS]
            print(f'  {name:7} 首选票数 {count}  平均名次 {avg}')
        for x,y,_ in COMPARISONS:
            flips = sum(r[x][0]!=r[y][0] for r in local)
            dist = sum(abs(votes[t,x,c]-votes[t,y,c]) for c in COMP)/10
            print(f'  {x}/{y} 改选 {flips}/5，TV {dist:.0%}')
    n,total = exact_p(blocks)
    tv = sum(abs(x) for x in difference(votes,'C','D').values())/20
    print(f'主比较 C/D 两端等权平均 TV {tv:.1%}，配对随机化 p = {n}/{total} = {n/total:.4f}')


def evaluation_plan(votes):
    active = [(t,c) for t in TARGETS for c in COMP if len({votes[t,a,c] for a in ARMS})>1]
    rng = random.Random(44)
    tasks = list(TASKS)
    rng.shuffle(tasks)
    plan = []
    for task in tasks:
        cells = [(t,c,task) for t,c in active]
        rng.shuffle(cells)
        plan.extend(cells)
    return plan


def scores(path, plan):
    cells = {}
    for row in read(path, EVAL):
        key = tuple(row[k] for k in EVAL[:-1])
        require(key in plan and key not in cells, f'未知或重复的评测格 {key}')
        require(row['resolved'] in ('0','1'), f'{key} 缺官方 0 或 1。')
        cells[key] = int(row['resolved'])
    require(set(cells)==set(plan), f'缺 {len(plan)-len(cells)} 格官方结果。')
    return cells


def benefits(votes, cells):
    # All quantities are integer sums until reported. Each menu vote has weight 1/5.
    results = {}
    for left,right,name in COMPARISONS:
        w = difference(votes,left,right)
        results[name[0]] = {(t,i):sum(w[t,c]*cells[t,c,i] for c in COMP if w[t,c])
                            for t in TARGETS for i in TASKS}
    for k in results['M']:
        require(results['M'][k]==results['G'][k]+results['L'][k], '三项收益核对失败')
    return results


def report(votes, cells):
    results = benefits(votes, cells)
    print('以下均为探索性样本差值，单位为百分点。')
    for t in TARGETS:
        for c in COMP:
            if (t,c,TASKS[0]) in cells:
                print(t, COMP[c], sum(cells[t,c,i] for i in TASKS), '/', len(TASKS))
    for left,right,label in COMPARISONS:
        values = results[label[0]]
        per_target = [20*sum(values[t,i] for i in TASKS)/len(TASKS) for t in TARGETS]
        per_task = [10*sum(values[t,i] for t in TARGETS) for i in TASKS]
        loo = [(sum(per_task)-x)/(len(TASKS)-1) for x in per_task]
        print(f'{label} ({left}−{right})  Flash {per_target[0]:+.2f}  Plus {per_target[1]:+.2f}  等权 {sum(per_task)/len(TASKS):+.2f}')
        print('  逐题', '  '.join(f'{i} {v:+d}' for i,v in zip(TASKS,per_task)))
        print(f'  去掉同一题的等权范围 [{min(loo):+.2f}, {max(loo):+.2f}]')


def codes(path):
    rows = read(path,CODE_COLUMNS)
    key = {r['reason_id']:r['arm'] for r in assignments()}
    require(len(rows)==len(key) and {r['reason_id'] for r in rows}==set(key), '理由需 30 个不同的 Q 编号。')
    stats = Counter()
    for row in rows:
        q = row['reason_id']
        arm = key[q]
        level = row['level']
        require(level in ('0','1','2') and row['r1_overlap'] in ('0','1','U'), f'{q} 的 level 或 r1_overlap 缺失或有误。')
        for field in ('misquote','identity_guess','conflict'):
            require(row[field] in ('0','1'), f'{q} 的 {field} 需 0 或 1。')
            stats[arm,field] += int(row[field])
        if arm=='A':
            require(level=='0', f'{q} 无附加画像，复核引用归因。')
        if level!='0':
            require(row['metric'] and row['evidence'], f'{q} 需附指标和原句。')
        if level=='2':
            require(row['link'], f'{q} 需记录与组件选择的联系。')
        stats[arm,level] += 1
        stats[arm,'unique'] += int(level=='2' and row['r1_overlap']=='0' and row['misquote']=='0')
    for a in ARMS:
        print(a,'理由 0/1/2 级', [stats[a,k] for k in '012'],
              '严格口径',stats[a,'unique'],'/10  错引/猜身份/冲突',
              [stats[a,k] for k in ('misquote','identity_guess','conflict')])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('choices', type=Path, nargs='?', default=ROOT/'choices.csv')
    action = p.add_mutually_exclusive_group()
    action.add_argument('--plan', type=Path, help='输出新评分表')
    action.add_argument('--scores', type=Path, help='读取官方评分')
    p.add_argument('--codes', type=Path, help='读取已复核的理由编码')
    args = p.parse_args()
    try:
        blocks = rankings(args.choices)
        votes = top_votes(blocks)
        summary(blocks,votes)
        if args.codes:
            codes(args.codes)
        plan = evaluation_plan(votes)
        print(f'三组所需评测并集共 {len(plan)} 格。')
        if not plan:
            print('两端的三组首选分布均相同，本批冻结补丁的 M、G、L 等于 0。')
        elif args.plan:
            write(args.plan,EVAL,[dict(zip(EVAL,(*cell,''))) for cell in plan])
        elif args.scores:
            report(votes,scores(args.scores,plan))
    except (ValueError,OSError,csv.Error) as err:
        p.error(str(err))


if __name__=='__main__':
    main()
