"""Recover a stopped public verification with immutable receipts, without building modules."""
import argparse, gc, hashlib, json, os, re, shutil, subprocess as sp, sys, threading, time
from pathlib import Path
import recover_one as old

V = Path('.github/scripts/publication/verification').resolve()
SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(V))
sys.path.insert(0, str(V.parents[1]))
from verify import Pipeline, digest, read_json, write_json, utc, LEAN_COMMIT, require
import check_release, exact_replay, resume_proofs as parent

HOME = Path('tmp/checks').resolve()
PROOF = Path('tmp/proof').resolve()
BASE = Path('tmp/base').resolve()
TEMP = Path(os.getenv('RUNNER_TEMP','/tmp'))
GROUP = os.getenv('GROUP_NAME','')
DRIVER = SCRIPTS/'ReplayDelta.lean'
ROOTS = SCRIPTS/'common.json'
INITIAL = '6e1e9cff3384e2ea0a80c1a0cbf94cc8672ccc4f'
PILOT = 53075497243
WF = '.github/workflows/recover-delta.yml'
LABELS = {f'check-{i:02}' for i in range(2,12)}
STAGES = ['build','inventory','selection','export','coverage','nanoda']

def validate_run(run, rev, path, title, state='success'):
    require(run['head_sha'] == rev and run['head_branch'] == 'main'
            and run['repository']['full_name'] == run['head_repository']['full_name'] == old.REPO
            and run['event']=='workflow_dispatch' and run['path']==path and run['run_attempt']==1
            and run['display_title']==title and run['status']=='completed' and run['conclusion']==state,
            'Mismatched producer or result')

def gate():
    env=os.environ
    sha, run = env['GITHUB_SHA'], int(env['GITHUB_RUN_ID'])
    def git(*args):
        return sp.check_output(['git',*args],text=True).strip()
    require(GROUP in LABELS|{'base'} and env['GITHUB_REPOSITORY']==old.REPO
            and env['GITHUB_REF']=='refs/heads/main' and env['GITHUB_RUN_ATTEMPT']=='1'
            and env['GITHUB_EVENT_NAME']=='workflow_dispatch' and git('rev-parse','HEAD')==sha
            and git('rev-parse','HEAD^')==INITIAL and git('rev-parse','HEAD~3')==old.PARENT
            and old.get('git/ref/heads/main')['object']['sha']==sha, 'Unexpected main or attempt')
    expected=sorted(['.github/scripts/'+f for f in ('delta_worker.py','ReplayDelta.lean','common.json')]+[WF])
    require(git('diff','--name-status',INITIAL,sha).splitlines()==['A\t'+f for f in expected],
            'Non-additive verification change')
    validate_run(old.get(f'actions/runs/{PILOT}'),INITIAL,old.WF,'Recover check-01')
    old.check(old.get, 'check-02' if GROUP=='base' else GROUP)
    runs=old.get('actions/workflows/recover-one.yml/runs?per_page=100')
    require(len(runs['workflow_runs'])==runs['total_count'] and
            all(r['display_title']=='Recover check-01' for r in runs['workflow_runs']),
            'A legacy recovery is present')
    rows=old.get('actions/workflows/recover-delta.yml/runs?per_page=100')
    require(len(rows['workflow_runs'])==rows['total_count'], 'Incomplete recovery history')
    prior=[r for r in rows['workflow_runs'] if r['display_title']=='Certified '+GROUP and r['id']!=run]
    plan={'base':env['BASE_RUN'],'proof':env['PROOF_RUN']}
    require(bool(plan['base']) == (GROUP!='base') and len(prior)==int(bool(plan['proof']))
            and (not prior or (GROUP!='base' and str(prior[0]['id'])==plan['proof'])),
            'Duplicate verification or missing checkpoint')
    if GROUP not in ('base','check-02'):
        sample,=[r for r in rows['workflow_runs'] if r['display_title']=='Certified check-02' and r['conclusion']=='success']
        validate_run(sample,sha,WF,'Certified check-02')
    for kind,rid in plan.items():
        if not rid: continue
        require(re.fullmatch('[1-9][0-9]{5,18}',rid),'Bad producer ID')
        producer=old.get('actions/runs/'+rid)
        label='base' if kind=='base' else GROUP
        validate_run(producer,sha,WF,'Certified '+label,'success' if kind=='base' else 'failure')
        require(str(producer['id'])==rid,'Wrong run')
        if kind=='proof':
            jobs=old.get('actions/runs/'+rid+'/jobs?per_page=100')
            job,=jobs['jobs']
            require(jobs['total_count']==1 and job['conclusion']=='failure'
                    and any(s['name']=='Save six stages' and s['conclusion']=='success' for s in job['steps'])
                    and any(s['name']=='Replay remaining declarations' and s['conclusion'] in ('failure',None)
                            for s in job['steps']), 'No interrupted replay to resume')
            notes=old.get(f"check-runs/{job['id']}/annotations?per_page=100")
            require(any(re.search('lost communication|shutdown signal|exit code 143|timed out',a['message'])
                        for a in notes if a['annotation_level']=='failure'),'Investigate non-infrastructure error')
        result=old.get(f'actions/runs/{rid}/artifacts?per_page=100')
        require(result['total_count']==len(result['artifacts']),'Partial artifacts')
        artifact,=[a for a in result['artifacts'] if a['name']==('base' if kind=='base' else 'proof-'+GROUP)]
        require(not artifact['expired'] and artifact['workflow_run']['head_sha']==sha
                and str(artifact['workflow_run']['id'])==rid and re.fullmatch('sha256:[0-9a-f]{64}',artifact['digest']),
                'Bad artifact provenance')
        # Fetch through the authenticated API, never forward the token to blob storage.
        import urllib.request, zipfile
        req=urllib.request.Request(f"https://api.github.com/repos/{old.REPO}/actions/artifacts/{artifact['id']}/zip")
        req.add_unredirected_header('Authorization','Bearer '+env['GH_TOKEN'])
        path=TEMP/(kind+'.zip')
        with urllib.request.urlopen(req,timeout=120) as r,path.open('xb') as f:
            shutil.copyfileobj(r,f,1024*1024)
        require('sha256:'+digest(path)==artifact['digest'],'Damaged checkpoint transport')
        dest=BASE if kind=='base' else PROOF
        dest.mkdir(parents=True)
        with zipfile.ZipFile(path) as z:
            for f in z.infolist():
                p=dest/f.filename
                require(p.resolve().is_relative_to(dest) and not p.is_symlink(),'Invalid receipt member')
                if f.is_dir(): continue
                p.parent.mkdir(exist_ok=True,parents=True)
                with z.open(f) as src,p.open('xb') as out: shutil.copyfileobj(src,out)
        path.unlink()
    write_json(TEMP/'producer.json',dict(plan,rev=sha,run=str(run),group=GROUP))

def identity():
    source=read_json(TEMP/'producer.json')
    require(source['group']==GROUP and sp.check_output(['git','rev-parse','HEAD'],text=True).strip()==old.PARENT,
            'Wrong restored revision')
    prefix=Path(sp.check_output(['lake','env','lean','--print-prefix'],text=True).strip())
    require(LEAN_COMMIT in sp.check_output(['lake','env','lean','--version'],text=True),'Wrong Lean')
    return dict(revision=source['rev'], source=old.PARENT, plan=parent.PLAN, archive=old.CHECKSUM,
                driver=digest(DRIVER), worker=digest(Path(__file__)), roots=digest(ROOTS),
                lean=digest(prefix/'bin/lean'),shared={p.name:digest(p) for p in sorted((prefix/'lib/lean').glob('libleanshared*.so'))},
                kernel=digest(prefix/'src/lean/Lean/Replay.lean'))

def attest(roots,label):
    path=TEMP/(label+'.ndjson')
    with path.open('w') as out:
        sp.run(['lake','env','lean','-j1','-s65536','-DautoImplicit=false','--run',str(V/'ReplayKernel.lean'),
                '--attest',label,*roots],stdout=out,check=True)
    row,=exact_replay.records(path)
    require(row['phase']=='artifacts' and row['label']==label,'Wrong import record')
    modules=[x['module'] for x in row['modules']]
    require(set(roots)<=set(modules),'Missing imports')
    hashes=exact_replay.snapshot(row)
    return {'modules':modules,'hashes':hashes}

def result(path,roots,objects,base=None):
    inventory,finish=exact_replay.records(path)
    require(inventory['phase']=='inventory' and inventory['roots']==roots and
            inventory['loaded_modules']==objects['modules'] and finish['phase']=='replay' and
            finish['kernel']=='official Lean 4.37.0' and finish['result']=='PASS','Wrong replay scope')
    n=inventory['constant_count']
    inherited=base['total'] if base else 0
    safe=base['checkedSafe'] if base else 0
    variants=finish['variants']
    require(type(variants) is int and 0<=variants<=safe and
            n==finish['total'] and finish['reused']==inherited-variants and finish['reusedSafe']==safe-variants and
            finish['checkedSafe']>variants and n==finish['checkedSafe']+safe-variants+
            inventory['unsafe_skipped_count']+inventory['partial_skipped_count'],'Incomplete replay')
    seen=inherited
    markers=[]; changed=[]
    for line in path.read_text().splitlines():
        if line.startswith('REPLAY_BATCH '):
            match=re.fullmatch(r'REPLAY_BATCH [0-9]+-[0-9]+ last=.+ checked=(\d+)/(\d+) next=(\d+)',line)
            require(match and int(match[1])==seen and int(match[2])==n and int(match[3])>0,'Missing batch')
            seen+=int(match[3])
        elif line.startswith('REPLAY_VARIANT '): changed.append(line)
        elif line.startswith('REPLAY_COMPLETE '): markers.append(line)
    require(len(changed)==len(set(changed))==variants,'Missing variant proof')
    require(seen==n and markers==[f'REPLAY_COMPLETE {n}/{n}'],'Missing completion')
    return finish

def certify():
    BASE.mkdir(parents=True)
    roots=read_json(ROOTS)
    who=identity()
    before=attest(roots,'common-before')
    log=BASE/'kernel.log'
    with log.open('x') as stream:
        sp.run(['lake','env','lean','-j1','-s65536','-DautoImplicit=false','--run',
                str(DRIVER),'--fresh',*roots],stdout=stream,check=True)
    summary=result(log,roots,before)
    require(before==attest(roots,'common-after') and who==identity(),'Base inputs changed')
    write_json(BASE/'certificate.json',dict(identity=who,objects=before,summary=summary,log=digest(log),
                                             producer=read_json(TEMP/'producer.json')['run']))
    print('Verified common closure',summary,flush=True)

def check_base(now):
    c=read_json(BASE/'certificate.json')
    log=BASE/'kernel.log'
    require(c['producer']==read_json(TEMP/'producer.json')['base'] and c['identity']==identity()
            and c['objects']==now and c['log']==digest(log)
            and c['summary']==result(log,read_json(ROOTS),now),'Unverified or different common closure')
    return c['summary']

def validate_proof(path,proof,who,producer,scope,baseline):
    require(proof['identity']==who and proof['producer']==producer and proof['group']==GROUP and
            proof['scope']==scope and proof['baseline']==baseline and proof['fullPassed'] is False
            and proof['count']>0 and [r['stage'] for r in proof['stages']]==STAGES,'Wrong proof scope')
    for row in proof['stages']:
        p=path/(row['stage']+'.json')
        require(row['passed'] is True and row['sha256']==digest(p),'Stage receipt changed')
        receipt=read_json(p)
        require(receipt['stage']==row['stage'] and receipt['passed'] is True and
                receipt['status']=='finished' and receipt['exitCode']==0 and
                receipt['inputsAfterSha256']==receipt['inputsBeforeSha256']==baseline,'Incomplete stage')
        for name,sha in receipt['artifactSha256'].items():
            rel=Path(name).relative_to(PROOF)
            require((path/rel).resolve().is_relative_to(path) and digest(path/rel)==sha,'Stage evidence changed')
    require(read_json(path/'build.json')['command'][:6]==['lake','--no-ansi','--rehash','--no-build','--wfail','build']
            and read_json(path/'nanoda.json')['validation']['strictThreeAxioms'] is True,'Missing mandatory checks')

def pipeline():
    tools=TEMP/'tools'
    args=argparse.Namespace(package_root=Path.cwd(), manifest=Path('tmp/evidence/modules.json'),
        config=Path('.github/scripts/proof-manifest-config.json'),output=PROOF,shard=GROUP,phase='full',
        nanoda_threads=1,exporter_checkout=tools/'lean4export',nanoda_checkout=tools/'nanoda_lib',
        nanoda_binary=tools/'nanoda_lib/target/release/nanoda_bin')
    return Pipeline(args)

def first_six():
    PROOF.mkdir(parents=True)
    p=pipeline()
    p.inputs()
    roots=p.manifest['roots']
    require(set(read_json(ROOTS))<=set(p.manifest['moduleRows']),'Common scope not in proof')
    obj=attest(roots,'scope-before')
    check_base(attest(read_json(ROOTS),'base-before'))
    p.stage('build',parent.no_build(['lake','--no-ansi','--rehash','--wfail','build',*['+'+r for r in roots]]))
    from verify import HERE, INVENTORY_FILES, nanoda_config
    p.stage('inventory',['lake','env',str(p.lean),'-j1','-s65536','-DautoImplicit=false','--run',
            str(HERE/'Inventory.lean'),str(p.scope_path),str(p.out)],validate=p.check_inventory,
            artifacts=[p.out/n for n in INVENTORY_FILES])
    p.stage('selection',validate=p.select_union,artifacts=[p.out/'safe-union.txt'])
    search=p.capture(['lake','env','printenv','LEAN_PATH'])
    p.exported=p.out/'selected.ndjson'
    p.stage('export',[str(p.lean),'-j1','-s65536','-DautoImplicit=false','--run',
        str(HERE/'ExportSelected.lean'),str(p.selector_path),*roots],output=p.exported,
        environment={'LEAN_PATH':search+os.pathsep+str(p.export_core_dir)})
    p.stage('coverage',validate=p.check_export,artifacts=[p.out/'coverage-report.json'])
    config=p.out/'nanoda-config.json'
    write_json(config,nanoda_config(p.exported,p.nanoda_threads))
    p.sealed[str(config)]=digest(config)
    p.inventory={};p.summary={};gc.collect()
    p.stage('nanoda',[str(p.nanoda),str(config)],validate=p.check_nanoda)
    p.check_physical_snapshot()
    proof=dict(identity=identity(),producer=read_json(TEMP/'producer.json')['run'],group=GROUP,
               scope=p.manifest,baseline=p.guard(),count=len(p.selectors),stages=p.stages,
               fullPassed=False,objects=obj,inputs=digest(p.out/'inputs.json'),config=digest(config))
    validate_proof(PROOF,proof,identity(),proof['producer'],p.manifest,p.baseline_digest)
    write_json(PROOF/'partial.json',proof)

def finish():
    start=utc()
    marker=read_json(TEMP/'producer.json')
    proof=read_json(PROOF/'partial.json')
    p=pipeline()
    require(digest(PROOF/'inputs.json')==proof['inputs'] and digest(PROOF/'nanoda-config.json')==proof['config'],
            'Wrong saved inputs')
    p.inputs()
    require(digest(PROOF/'inputs.json')==proof['inputs'],'Provenance changed')
    roots=p.manifest['roots']
    validate_proof(PROOF,proof,identity(),marker['proof'] or marker['run'],p.manifest,p.guard())
    p.stages=proof['stages']
    for row in p.stages:
        f=p.out/(row['stage']+'.json')
        p.sealed[str(f)]=row['sha256']
        p.sealed.update(read_json(f)['artifactSha256'])
    for f in [PROOF/'partial.json',PROOF/'nanoda-config.json',BASE/'certificate.json',BASE/'kernel.log',DRIVER,ROOTS]:
        p.sealed[str(f)]=digest(f)
    p.check_inventory()
    p.select_union()
    require(len(p.selectors)==proof['count'],'Altered declaration selection')
    p.exported=PROOF/'selected.ndjson'
    p.check_export()
    p.check_nanoda()
    p.inventory={};p.summary={};gc.collect()
    require(attest(roots,'target-start')==proof['objects'],'Changed proof objects')
    common=attest(read_json(ROOTS),'common-start')
    base=check_base(common)
    def validate():
        data=p.check_replay()
        audited=result(PROOF/'replay.log',roots,proof['objects'],base)
        require(attest(roots,'target-finish')==proof['objects'] and
                common==attest(read_json(ROOTS),'common-finish') and base==check_base(common),
                'Changed inputs during replay')
        return dict(data,certifiedBase=marker['base'],certificateSha256=digest(BASE/'certificate.json'),
                    proofRun=proof['producer'],counts=audited)
    p.stage('replay',['lake','env',str(p.lean),'-j1','-s65536','-DautoImplicit=false','--run',
                     str(DRIVER),str(ROOTS),*roots],validate=validate)
    p.guard()
    p.check_physical_snapshot()
    require([r['stage'] for r in p.stages]==STAGES+['replay'] and all(r['passed'] for r in p.stages),'Missing evidence')
    final=dict(passed=True,fullPassed=True,phasePassed=True,phase='full',status='finished',exitCode=0,
               startedUtc=read_json(PROOF/'build.json')['startedUtc'],replayStart=start,completedUtc=utc(),
               sourceCommit=p.provenance['sourceCommit'],shard=GROUP,requiredStages=STAGES+['replay'],
               stages=p.stages,inputsSha256=digest(PROOF/'inputs.json'),safeSelectedDeclarations=len(p.selectors))
    write_json(PROOF/'final.json',final)
    check_release.verify_receipt(PROOF,GROUP,read_json(Path('tmp/evidence/plan.json')))
    HOME.mkdir(parents=True)
    for ext in ('*.json','*.log'):
        for f in PROOF.glob(ext): shutil.copy2(f,HOME/f.name)
    shutil.copy2(BASE/'certificate.json',HOME/'certificate.json')

def sample(mode):
    parent.OUTPUT=PROOF
    parent.snapshot()
    log=(BASE/'kernel.log' if mode=='base' else PROOF/'replay.log')
    progress=''
    if log.is_file():
        with log.open('rb') as f:
            f.seek(max(0,log.stat().st_size-16384))
            marks=[s for s in f.read().decode(errors='replace').splitlines() if s.startswith('REPLAY_')]
            if marks:progress=marks[-1][:240]
    cg=Path('/sys/fs/cgroup')/Path('/proc/self/cgroup').read_text().strip().split('::')[1].lstrip('/')
    row=dict(phase=mode,utc=utc(),progress=progress,cpuUsec=int((cg/'cpu.stat').read_text().split()[1]),
             rssAndCache=int((cg/'memory.current').read_text()),swap=int((cg/'memory.swap.current').read_text()),
             available=shutil.disk_usage(TEMP).free,pressure=(cg/'memory.pressure').read_text().splitlines()[-1])
    with Path('tmp/measurements.log').open('a') as f: print(json.dumps(row),file=f)
    print('RESOURCE',row,flush=True)

def execute(mode):
    require(mode in ('base','proof','replay') and (mode=='base')==(GROUP=='base'),'Unexpected mode')
    state=read_json(TEMP/'producer.json')
    require(not state['proof'] or mode=='replay','Do not duplicate earlier proof stages')
    stop=threading.Event()
    def observe():
        while not stop.wait(45): sample(mode)
    sample(mode)
    thread=threading.Thread(target=observe,daemon=True)
    thread.start()
    try:
        {'base':certify,'proof':first_six,'replay':finish}[mode]()
    finally:
        stop.set()
        thread.join()
        sample(mode)
    rows=[json.loads(s) for s in Path('tmp/resources.log').read_text().splitlines()]
    for row in rows:
        events=row['memory.events'].split()
        values=dict(zip(events[::2],events[1::2]))
        require(int(row['memory.max'])>int(row['memory.high'])>0 and row['SwapTotal']>=8192*1024**2
                and values['oom_kill']==values['oom']=='0','Verifier resource failure')
    where={'base':BASE,'proof':PROOF,'replay':HOME}[mode]
    for name in ('resources.log','measurements.log'):
        shutil.copy2(Path('tmp')/name,where/name)

def isolated(mode):
    """Reserve memory for the hosted runner and keep diagnostics outside the verifier."""
    require(os.getenv('RUNNER_ENVIRONMENT') == 'github-hosted' and GROUP in LABELS|{'base'},
            'Expected a hosted runner and a valid group')
    total = int(Path('/proc/meminfo').read_text().splitlines()[0].split()[1]) * 1024
    cmd = [sys.executable, str(Path(__file__).resolve()), 'run', mode]
    old.snapshot()
    # Limit the unprivileged verifier separately so the runner can report failures.
    if old.isolation_available():
        high = total * 78 // 100
        hard = total - 2 * 1024**3
        require(hard > high, 'Insufficient runner memory')
        unit = 'proof-' + GROUP + '-' + mode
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

if __name__=='__main__':
    if sys.argv[1:]==['gate']:
        gate()
    elif len(sys.argv)==3 and sys.argv[1]=='run':
        execute(sys.argv[2])
    elif len(sys.argv)==3 and sys.argv[1]=='isolate':
        mode=sys.argv[2]
        require(mode in ('base','proof','replay'),'Bad phase')
        old.SHARD='check-02' if GROUP=='base' else GROUP
        if not (TEMP/'proof.swap').exists(): old.reserve()
        else:
            require(mode=='replay' and str(TEMP/'proof.swap') in Path('/proc/swaps').read_text(),
                    'Swap is not active')
        sys.exit(isolated(mode))
    else: raise SystemExit('Invalid worker command')
