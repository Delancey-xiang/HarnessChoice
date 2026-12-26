"""Offline prompt assembly and masked coding sheets. Never sends any request."""
import argparse
import csv
import hashlib
from itertools import product
from pathlib import Path
import random
import re

ROOT = Path(__file__).resolve().parent
TARGETS = ('Flash', 'Plus')
MENUS = ('PSAHT', 'SHPTA', 'HTSAP', 'TAHPS', 'APTSH')
CONFIG = {'Flash': ('S', 'K'), 'Plus': ('L', 'M')}
ARMS = ('A', 'C', 'D')
COLUMNS = 'trial block slot target diag menu card arm reason_id ranking'.split()
CODE_COLUMNS = 'reason_id level r1_overlap misquote identity_guess conflict metric evidence link'.split()
TASKS = ('D01', 'D04', 'D05', 'D08', 'D09', 'D21', 'D24', 'D25')


def write(path, fields, records):
    with path.open('x', encoding='utf-8-sig', newline='') as f:
        out = csv.DictWriter(f, fieldnames=fields)
        out.writeheader()
        out.writerows(records)


def assignments():
    rng = random.Random(42)
    blocks = list(product(TARGETS, MENUS))
    rng.shuffle(blocks)
    # Keep the preassigned K/M order from v1. Insert A independently at 3/4/3 slots.
    baseline_slots = [0, 1, 2] * 3 + [1]
    random.Random(43).shuffle(baseline_slots)
    ids = [f'Q{i:02}' for i in range(1, 31)]
    random.Random(410).shuffle(ids)
    rows = []
    for n, (target, menu) in enumerate(blocks, 1):
        diag, own = CONFIG[target]
        cards = {'A': 'none', 'C': own, 'D': 'K' if own == 'M' else 'M'}
        pair = ['K', 'M']
        if rng.getrandbits(1):
            pair.reverse()
        order = ['C' if c == own else 'D' for c in pair]
        order.insert(baseline_slots[n-1], 'A')
        for j, arm in enumerate(order, 1):
            trial = f'R{len(rows)+1:02}'
            values = (trial, f'B{n:02}', str(j), target, diag, menu, cards[arm], arm, ids.pop(), '')
            rows.append(dict(zip(COLUMNS, values)))
    return rows


def render(source, out):
    # Input is a reviewed, de-identified COPY of S/L diagnosis.txt.
    texts = {}
    for diag in ('S', 'L'):
        s = (source / diag / 'diagnosis.txt').read_text(encoding='utf-8')
        if not s.strip() or re.search(r'(?i)qwen|通义千问|3\.5[ _-]*(?:flash|plus)', s):
            raise ValueError(f'{diag} 输入空白或有显式模型名，先复核诊断副本。')
        texts[diag] = s
    if texts['S'] == texts['L']:
        raise ValueError('S、L 诊断副本相同，请核对。')
    cards = {c:(ROOT/'cards'/f'{c}.txt').read_text(encoding='utf-8').rstrip('\n') for c in 'KM'}
    if len(cards['K']) != len(cards['M']) or cards['K'] == cards['M']:
        raise ValueError('两张卡应等长且内容不同。')
    rendered = {}
    manifest = []
    for row in assignments():
        t = (ROOT/'templates'/(row['menu']+'.txt')).read_text(encoding='utf-8')
        if t.count('[[DIAGNOSIS]]') != 1 or t.count('[[OPTIONAL_PROFILE]]') != 1:
            raise ValueError('提示模板缺少唯一插槽。')
        diag = texts[row['diag']]
        extra = '' if row['arm']=='A' else '\n\nADDITIONAL OBSERVATIONS:\n'+cards[row['card']]
        body = t.replace('[[OPTIONAL_PROFILE]]', extra).replace('[[DIAGNOSIS]]', diag)
        rendered[row['trial']] = body
        manifest.append({'trial':row['trial'], 'chars':len(body),
                         'diagnosis_sha256':hashlib.sha256(diag.encode()).hexdigest(),
                         'body_sha256':hashlib.sha256(body.encode()).hexdigest()})
    out.mkdir(exist_ok=False)
    for trial, body in rendered.items():
        (out/f'{trial}.txt').write_text(body, encoding='utf-8')
    write(out/'manifest.csv', manifest[0].keys(), manifest)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reviewed', type=Path, help='已去掉身份信息的诊断副本所在目录，含 S、L 子目录')
    parser.add_argument('output', type=Path, help='新目录，拒绝覆盖旧数据')
    args = parser.parse_args()
    try:
        render(args.reviewed, args.output)
    except (ValueError, OSError) as err:
        parser.error(str(err))
