"""Recovery preflight for a single interrupted verification from the sealed build."""
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys
import json
import time
import urllib.request
import urllib.error

PARENT='8d6c3d7feb7cb435db749cdaaf90313c42632b8d'
REPO='n-yamaguchi-0729/GeneralizedJacobianVarieties'
RUN=52897370250
FIRST='405c9c4ebb25061d02de9052b5a7ef9cb3415b3e'
PREVIOUS_RUN=53073509621
OBJECT=18326543171
CHECKSUM='27983a3cab3e4a3f80c0be6d65c4f9c3b7e51b04c17bc9b76efad1901b5b3ff0'
SHARDS={f'check-{i:02d}' for i in range(1,62)}
SHARD=os.getenv('GROUP_NAME','')
TEMP=Path(os.getenv('RUNNER_TEMP','/tmp'))
SCRIPT='.github/scripts/recover_one.py'
WF='.github/workflows/recover-one.yml'
TITLE='Recover a stopped proof check'
FILES=[SCRIPT,WF]

def require(ok,msg):
    if not ok:
        raise ValueError(msg)

def check(get,label):
    require(label in SHARDS, 'Unknown group')
    path=f'actions/runs/{RUN}'
    run=get(path)
    require(run['id']==RUN and run['run_attempt']==2 and run['head_sha']==PARENT
            and run['repository']['full_name']==run['head_repository']['full_name']==REPO
            and run['head_branch']=='main' and run['path']=='.github/workflows/resume-proofs.yml'
            and run['name']=='Continue from checkpoint', 'Mismatched build')
    result=get(path+'/jobs?per_page=100')
    jobs={j['name']:j for j in result['jobs']}
    require(len(jobs)==result['total_count']<=100,'Incomplete or duplicate job records')
    for name,ident in [('verify / audit',163883591389),('verify / build',163883590006)]:
        j=jobs[name]
        require(j['id']==ident and j['conclusion']=='success' and j['head_sha']==PARENT
                and j['run_id']==RUN,'Original audit or build changed')
    failed=jobs['verify / Full verification '+label]
    require(failed['status']=='completed' and failed['conclusion']=='failure'
            and failed['head_sha']==PARENT and failed['run_id']==RUN and failed['run_attempt']==2,
            'No failed original verification to recover')
    require(label!='check-01' or failed['id']==163967622544,'Unexpected check-01')
    notes=get('check-runs/'+str(failed['id'])+'/annotations?per_page=100')
    require(any(a['annotation_level']=='failure' and re.search(
        'lost communication|shutdown signal|exit code 143|No space left on device',a['message']) for a in notes),
        'Investigate the new failure first')
    artifact=get(f'actions/artifacts/{OBJECT}')
    require(artifact['id']==OBJECT and artifact['name']=='lean-objects' and not artifact['expired']
            and artifact['workflow_run']['id']==RUN and artifact['workflow_run']['head_sha']==PARENT
            and artifact['size_in_bytes']==6673765212 and artifact['digest']=='sha256:'+CHECKSUM,
            'Unexpected or expired build archive')
    return failed['id']

def get(path):
    request=urllib.request.Request('https://api.github.com/repos/'+REPO+'/'+path)
    request.add_unredirected_header('Authorization','Bearer '+os.environ['GH_TOKEN'])
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=45) as data:
                return json.load(data)
        except OSError:
            if attempt==3:
                raise
            time.sleep(3*(attempt+1))

def preflight():
    def git(*args):
        return sp.check_output(['git',*args],text=True).strip()
    require(os.environ['GITHUB_REPOSITORY']==REPO and os.environ['GITHUB_REF']=='refs/heads/main'
            and os.environ['GITHUB_RUN_ATTEMPT']=='1' and os.environ['GITHUB_EVENT_NAME']=='workflow_dispatch'
            and git('rev-parse','HEAD')==os.environ['GITHUB_SHA'] and git('rev-parse','HEAD^')==FIRST and git('rev-parse','HEAD^^')==PARENT
            and git('diff','--name-status',PARENT,'HEAD').splitlines()==['A\t'+p for p in FILES],
            'Unexpected verification revision')
    job=check(get,SHARD)
    runs=get('actions/workflows/recover-one.yml/runs?per_page=100')
    require(runs['total_count']==len(runs['workflow_runs'])<=100,'Review prior recoveries')
    same=[r for r in runs['workflow_runs'] if r['display_title']=='Recover '+SHARD]
    if SHARD=='check-01':
        prior=[r for r in same if r['id']==PREVIOUS_RUN and r['head_sha']==FIRST
               and r['status']=='completed' and r['conclusion']=='failure' and r['run_attempt']==1]
        require(len(prior)==1,'Unexpected preflight history')
        same.remove(prior[0])
    require(len(same)==1 and str(same[0]['id'])==os.environ['GITHUB_RUN_ID'],'Duplicate check')
    print('Recovering',SHARD,'from job',job,'using build',OBJECT,flush=True)

def snapshot():
    print('Available disk GiB',shutil.disk_usage(TEMP).free//1024**3,flush=True)

def reserve():
    require(os.environ['RUNNER_ENVIRONMENT']=='github-hosted' and SHARD in SHARDS,'Expected hosted verifier')
    def swap():
        return int(next(s.split()[1] for s in Path('/proc/meminfo').read_text().splitlines()
                        if s.startswith('SwapTotal:')))//1024
    before=swap()
    size=min(24576-before,shutil.disk_usage(TEMP).free//1024**2-10240)
    if size>=1024:
        path=TEMP/'proof.swap'
        require(not path.exists() and not path.is_symlink(),'Unexpected swap file')
        for cmd in (['install','-m','600','/dev/null'],['fallocate','-l',f'{size}M'],['mkswap'],['swapon']):
            sp.run(['sudo',*cmd,str(path)],check=True)
    print('Swap MiB before and after:',before,swap(),flush=True)
    require(swap()>=8192,'Too little swap for NanoDa on this runner')
    snapshot()

def isolation_available():
    controllers = Path('/sys/fs/cgroup/cgroup.controllers')
    return (Path('/run/systemd/system').is_dir() and controllers.is_file()
            and 'memory' in controllers.read_text().split())


def run_isolated():
    """Reserve memory for the hosted runner and keep diagnostics outside the verifier."""
    require(os.getenv('RUNNER_ENVIRONMENT') == 'github-hosted' and SHARD in SHARDS,
            'Expected a hosted runner and a valid group')
    total = int(Path('/proc/meminfo').read_text().splitlines()[0].split()[1]) * 1024
    cmd = [sys.executable, '.github/scripts/resume_proofs.py', 'verify']
    snapshot()
    # Limit the unprivileged verifier separately so the runner can report failures.
    if isolation_available():
        high = total * 78 // 100
        hard = total - 2 * 1024**3
        require(hard > high, 'Insufficient runner memory')
        unit = 'proof-' + SHARD
        options = ['sudo', 'systemd-run', '--quiet', '--wait', '--pipe', '--collect',
                   '--uid=' + str(os.getuid()), '--gid=' + str(os.getgid()),
                   '--working-directory=' + str(Path.cwd()), '-p', 'MemoryAccounting=yes',
                   '-p', 'LimitSTACK=67108864', '-p', 'Nice=5']
        env = {k: os.environ[k] for k in ('PATH', 'HOME', 'USER', 'RUNNER_TEMP', 'GROUP_NAME',
               'LANG', 'ELAN_HOME', 'MATHLIB_CACHE_DIR', 'PYTHONDONTWRITEBYTECODE',
               'RUST_BACKTRACE', 'LEAN_NUM_THREADS', 'GITHUB_WORKSPACE') if k in os.environ}
        options += ['--setenv=' + key + '=' + value for key, value in env.items()]
        probe = ('cg=/sys/fs/cgroup$(cut -d: -f3 /proc/self/cgroup); '
                     'test "$(cat "$cg/memory.high")" = "$1" && test "$(cat "$cg/memory.max")" = "$2"')
        page = os.sysconf('SC_PAGE_SIZE')
        high -= high % page
        hard -= hard % page
        options.extend(['-p', 'MemoryHigh=' + str(high), '-p', 'MemoryMax=' + str(hard)])
        if sp.run([*options, '/bin/sh', '-ec', probe, 'probe', str(high), str(hard)]).returncode == 0:
            print('Isolated verifier; memory.high', high, 'memory.max', hard, flush=True)
            rc = sp.run([*options, '--unit=' + unit, *cmd]).returncode
            sp.run(['sudo', 'journalctl', '--no-pager', '-u', unit + '.service', '-n', '15'])
            return rc
    raise RuntimeError('Hosted verifier memory isolation unavailable')

if __name__ == '__main__':
    if sys.argv[1:]==['preflight']:
        preflight()
    elif sys.argv[1:]==['isolate']:
        reserve()
        sys.exit(run_isolated())
    else:
        raise SystemExit('Expected preflight or isolate')
