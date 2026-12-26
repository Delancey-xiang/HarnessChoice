"""Offline v3 ablation. Run with --check to verify without writing any file."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile

HERE = Path(__file__).resolve().parent
OLD = HERE.parent / 'profile-v2-dual'
sys.dont_write_bytecode = True
sys.path.insert(0, str(OLD))
import setup_pilot as cfg

OLD_PLAN_SHA = 'd8382d995690631854b1126ec5c63310042774cfea67a805972552345ff15207'
RENDER_SHA = 'bbb6eaf632051bc13886d24521c1cd776634b2009191b69da28d237185998db7'
RANKED = {
    'S': ('## 5. Ranked harness interventions', '## 6. Explicit non-findings and open questions', 110268),
    'L': ('## 8. Ranked general interventions', '## 9. Evidence limits and unresolved questions', 105810),
}
FIX = re.compile(r'^(?:#{1,2} )?GENERAL HARNESS FIX\n.*?(?=^(?:#{1,2} )?RISKS$)', re.M | re.S)
TASK = re.compile(r'^swebench-pro/.+ resolved=.+$', re.M)
HEADINGS = re.compile(r'^(?:#{1,2} )?(ROOT CAUSE|CRITICAL TRACE EVIDENCE|PASS/FAIL MECHANISM|RISKS)$', re.M)
# Only substrings of the frozen masked source may be removed. Keep surrounding
# evidence, uncertainty statements and punctuation. Line numbers are one-based.
REFS = {
    'S': {
        163: "R1 is supported by the termination distribution, not by a replayed counterfactual; ",
        167: ''' Every intervention above is at the harness behavior layer; R2's "sealed grader set" and R3's "exact trace binding" are explicitly framed as *separation*, not exposure.''',
        194: ", so the fix below applies either way",
        371: "; the fixes above are behavior-level and task-agnostic",
        918: "; improve the error payload (see fix #2)",
    },
    'L': {
        96: " Rank #1 (instrumentation) must precede accepting #3 as the fix.",
        817: "; the fix above targets the most likely cause but should be validated against those logs before being treated as final",
        932: "; if teardown stalls elsewhere (network/MCP), fix #2 won't resolve it. Add teardown-phase telemetry before concluding",
    },
}
RESIDUE = re.compile(r'GENERAL HARNESS FIX|Ranked (?:general |harness )interventions|\bR\d+\b|\b(?:fix|rank) #\d|fix(?:es)? (?:above|below)|intervention above', re.I)

def sha(data):
    return hashlib.sha256(data).hexdigest()

def require(ok, msg):
    if not ok:
        raise ValueError(msg)

def subtract(text, spans):
    pos, parts = 0, []
    for i, j, _ in sorted(spans):
        require(pos <= i < j <= len(text), 'invalid / overlapping span')
        parts.append(text[pos:i])
        pos = j
    return ''.join(parts) + text[pos:]

def clean(code, text):
    start, stop, n = RANKED[code]
    require(text.count(start) == text.count(stop) == 1, 'rank boundaries')
    spans = [(text.index(start), text.index(stop), 'ranked')]
    tasks = list(TASK.finditer(text))
    fixes = list(FIX.finditer(text))
    require(len(tasks) == len(fixes) == 20, 'missing tasks or fixes')
    require(spans[0][1] < tasks[0].start(), 'ranked list is not in overview')
    for k, (task, fix) in enumerate(zip(tasks, fixes)):
        end = tasks[k+1].start() if k < 19 else len(text)
        require(task.end() < fix.start() < fix.end() < end, 'fix crossed task boundary')
        spans.append((*fix.span(), 'task_fix'))
    strict = subtract(text, spans)
    require(len(strict) == n, 'unexpected deletion length')
    lines = text.splitlines(keepends=True)
    for line, fragment in REFS[code].items():
        require(lines[line-1].count(fragment) == 1, 'missing reference at '+str(line))
        pos = sum(map(len, lines[:line-1])) + lines[line-1].index(fragment)
        spans.append((pos, pos+len(fragment), 'reference'))
    cleaned = subtract(text, spans)
    require(TASK.findall(text) == TASK.findall(cleaned), 'task order / outcome changed')
    require(HEADINGS.findall(cleaned) == ['ROOT CAUSE', 'CRITICAL TRACE EVIDENCE', 'PASS/FAIL MECHANISM', 'RISKS'] * 20, 'section lost')
    require(not RESIDUE.search(cleaned), 'residual reference')
    audit = []
    for i, j, kind in sorted(spans):
        audit.append(dict(diag=code, kind=kind, first_line=text.count('\n', 0, i)+1,
                          last_line=text.count('\n', 0, j-1)+1, start=i, end=j,
                          chars=j-i, sha256=sha(text[i:j].encode())))
    return strict, cleaned, audit

def build(out):
    plan = (OLD/'plan.json').read_bytes()
    require(sha(plan) == OLD_PLAN_SHA and sha(Path(cfg.__file__).read_bytes()) == RENDER_SHA, 'v2 lock changed')
    old = json.loads(plan)
    records = {}
    src, dst, edits = {}, {}, []
    for code in 'SL':
        raw = (OLD/'reviewed'/code/'diagnosis.txt').read_bytes()
        require(sha(raw) == old['diagnoses'][code]['masked_sha256'], 'masked source changed')
        src[code] = raw.decode()
        strict, dst[code], audit = clean(code, src[code])
        edits.extend(audit)
        for folder, data in [('reviewed', dst[code]), ('audit/sections_only', strict)]:
            d = out/folder/code
            d.mkdir(parents=True)
            (d/'diagnosis.txt').write_bytes(data.encode())
        records[code] = dict(masked_source_sha256=sha(raw), input_chars=len(src[code]),
                             sections_only_chars=len(strict), cleaned_chars=len(dst[code]),
                             cleaned_sha256=sha(dst[code].encode()), tasks=20, task_fixes=20,
                             ranked_blocks=1, orphan_references=len(REFS[code]))
    cfg.write(out/'audit/deletions.csv', list(edits[0]), edits)
    with (OLD/'choices.csv').open(encoding='utf-8-sig', newline='') as f:
        rows = list(csv.DictReader(f))
    require(rows == cfg.assignments() and len(rows) == 30, 'trial allocation changed')
    (out/'choices.csv').write_bytes((OLD/'choices.csv').read_bytes())
    cfg.render(out/'reviewed', out/'prompts')
    bodies = {}
    for row in rows:
        trial, code = row['trial'], row['diag']
        path = Path('prompts')/(trial+'.txt')
        base = (OLD/path).read_bytes()
        require(sha(base) == old['bodies'][trial] and base.count(src[code].encode()) == 1, 'v2 body '+trial)
        body = (out/path).read_bytes()
        require(body == base.replace(src[code].encode(), dst[code].encode()), 'changed outside diagnosis '+trial)
        require(not RESIDUE.search(body.decode()), 'residual in '+trial)
        bodies[trial] = sha(body)
    output = dict(condition='drop_ranked_and_per_task_fixes_plus_orphan_references',
                  parent_plan_sha256=OLD_PLAN_SHA, diagnoses=records, bodies=bodies,
                  **{k:old[k] for k in ['workers','endpoint','output_cap','timeout','retries']})
    (out/'plan.json').write_bytes((json.dumps(output, ensure_ascii=False, indent=2)+'\n').encode())
    return output

def main(check):
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        output = build(folder)
        files = {p.relative_to(folder):p.read_bytes() for p in folder.rglob('*') if p.is_file()}
        for rel, content in files.items():
            dest = HERE/rel
            if dest.exists() or check:
                require(dest.is_file() and dest.read_bytes() == content, 'missing or changed '+str(rel))
        for root in ('prompts', 'reviewed', 'audit/sections_only'):
            require(all(p.relative_to(HERE) in files for p in (HERE/root).rglob('*') if p.is_file()), 'unexpected file in '+root)
        if not check:
            for rel, content in files.items():
                dest = HERE/rel
                if not dest.exists():
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with dest.open('xb') as f:
                        f.write(content)
        print('verified',len(output['bodies']),'prompts, sha256(plan.json)',sha(files[Path('plan.json')]))
        for code, rec in output['diagnoses'].items():
            print(code,rec['input_chars'],rec['sections_only_chars'],rec['cleaned_chars'])

if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--check', action='store_true', help='only compare against the existing version')
    main(ap.parse_args().check)

