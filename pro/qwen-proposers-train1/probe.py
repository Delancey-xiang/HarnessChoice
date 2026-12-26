"""Test a single candidate with the unmodified Step 2A-2 offline probe."""
import json, os, shutil, subprocess, yaml
from pathlib import Path
from flashrsi.integrations._container_payload import _setup_script

BASE = Path(__file__).resolve().parent
SWE = BASE.parents[1]
OLD = BASE.parent/'step2a2-train42'
B = Path(os.environ['B'])
TASKS = (B/'train1.txt').read_text().splitlines()
assert len(TASKS)==len(set(TASKS))==10
FILES = ('snapshot.json','target-runtime.json','review.json')

def have_image(i):
    marker = BASE/'images'/f'{i}.ok'
    if not marker.exists():
        return False
    image='ghcr.io/scaleapi/swe-bench_pro-v2:'+TASKS[i-1]
    result=subprocess.run(['docker','image','inspect','-f','{{.Os}}/{{.Architecture}} {{.Size}} {{.Id}}',image],capture_output=True,text=True)
    return result.returncode==0 and marker.read_text().strip()==result.stdout.strip()

def offline(source, worker, role, index):
    root=BASE/'loads'/role/worker/f'{index:02d}'
    payload=root/'input'
    branch=payload/role/worker
    branch.mkdir(exist_ok=True,parents=True)
    for name in FILES:
        path=branch/name
        if not path.exists():
            shutil.copyfile(source/name,path)
        assert path.read_bytes()==(source/name).read_bytes()
    if (root/'load.json').exists():
        return json.loads((root/'load.json').read_text())
    for name in ['step2a2_load.py','test_components.py']:
        shutil.copyfile(OLD/'load-input'/name,payload/name)
    service=yaml.safe_load((B/'inputs'/TASKS[4]/'environment/docker-compose.yaml').read_text())['services']['main']
    image=(OLD/'load-image.txt').read_text().strip()
    assert image=='ghcr.io/scaleapi/swe-bench_pro-v2:'+TASKS[4] and have_image(5)
    options=['--rm','--pull=never','--network','none','--entrypoint','sh',
             '-v',f'{payload}:/probe:ro','-v',str(SWE/'src')+':/source:ro']
    for volume in service['volumes']:
        assert volume.endswith(':ro') and volume.startswith(str(SWE/'pro')+'/')
        options+=['-v',volume]
    for k,v in dict(UV_PYTHON_INSTALL_DIR='/opt/managed',UV_PYTHON_DOWNLOADS='never',
        UV_OFFLINE='1',UV_NO_INDEX='1',UV_FIND_LINKS='/opt/wheels',UV_LINK_MODE='copy',
        PYTHONPATH='/source:/probe',DISABLE_TELEMETRY='1',DISABLE_NONESSENTIAL_TRAFFIC='1').items():
        options+=['-e',f'{k}={v}']
    script='''set -eu
mkdir -p /opt/flashrsi-lite
echo PyYAML==6.0.3 >/opt/flashrsi-lite/requirements.txt
echo claude-agent-sdk==0.2.153 >>/opt/flashrsi-lite/requirements.txt
'''+_setup_script()+'''
if [ -d /app/.git ]; then cd /app; else cd /testbed; fi
exec /opt/flashrsi-lite/venv/bin/python -B /probe/step2a2_load.py
'''
    with (root/'stdout.log').open('w') as out,(root/'stderr.log').open('w') as err:
        subprocess.run(['docker','run',*options,image,'-ec',script],stdout=out,stderr=err,check=True,timeout=360)
    row,=[json.loads(line) for line in (root/'stdout.log').read_text().splitlines() if line.startswith('{')]
    assert (row['role'], row['branch'])==(role,worker)
    tmp=root/'load.tmp'
    tmp.write_text(json.dumps(row,ensure_ascii=False,indent=2)+chr(10))
    tmp.replace(root/'load.json')
    return row
