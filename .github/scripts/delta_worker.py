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
INITIAL = '6e1e9cff3384e2ea0a80c1a0cbf94cc8672ccc4f'
PILOT = 53075497243
WF = '.github/workflows/recover-delta.yml'
STAGES = ['build','inventory','selection','export','coverage','nanoda']

def validate_run(run, rev, path, title, state='success'):
    require(run['head_sha'] == rev and run['head_branch'] == 'main'
            and run['repository']['full_name'] == run['head_repository']['full_name'] == old.REPO
            and run['event']=='workflow_dispatch' and run['path']==path and run['run_attempt']==1
            and run['display_title']==title and run['status']=='completed' and run['conclusion']==state,
            'Mismatched producer or result')

PREVIOUS = 'b35fb6968c800e256f8a36554b1eb13276cc79f6'
CHAIN = '4f1b45d63ecafdb6bbc6602dcd50eabb6756de7d'
CHAIN_WORKER = 'fcdfd7f63d8e415d288ae938f31fecbe95b3e4d7afbd0982d6dcd8975b2cb650'
ORIGINAL_BASES = {'base-seed': 53106784350, 'base-c': 53109365645}
TABLE = read_json(SCRIPTS/'common.json')
LABELS = set(TABLE['jobs'])
FAMILIES = TABLE['families']
PILOTS = {'base-a':'check-02','base-b':'check-17','base-c':'check-43'}
UPSTREAM = {'base-seed':None,'base-c':'base-seed','base-a':'base-c','base-b':'base-c'}
REQUEST = GROUP
FAMILY = next((k for k,f in FAMILIES.items() if REQUEST==k or REQUEST in f['labels']), None)
if REQUEST in FAMILIES:
    GROUP = 'base'
ROOTS = TEMP/'selected-common.json'
ANCESTOR = TEMP/'upstream'
SEED = TEMP/'source-common.json'
NEED = UPSTREAM.get(FAMILY) if GROUP=='base' else FAMILY

def original(get):
    path=f'actions/runs/{old.RUN}'
    run=get(path)
    require(run['id']==old.RUN and run['run_attempt']==2 and run['head_sha']==old.PARENT
        and run['repository']['full_name']==run['head_repository']['full_name']==old.REPO
        and run['head_branch']=='main' and run['path']=='.github/workflows/resume-proofs.yml'
        and run['name']=='Continue from checkpoint' and run['status']=='completed'
        and run['conclusion']=='cancelled','Expected the retired matrix')
    response=get(path+'/jobs?per_page=100')
    jobs={j['name']:j for j in response['jobs']}
    require(len(jobs)==response['total_count']<=100,'Incomplete original records')
    required={'verify / build':(163883590006,'success'),'verify / audit':(163883591389,'success')}
    required.update({'verify / Full verification '+k:tuple(v) for k,v in TABLE['jobs'].items()})
    for name,(ident,conclusion) in required.items():
        j=jobs[name]
        require(j['id']==ident and j['status']=='completed' and j['conclusion']==conclusion and
            j['run_id']==old.RUN and j['head_sha']==old.PARENT and
            (name=='verify / audit' or j['run_attempt']==2),'Changed original job: '+name)
    require(LABELS==old.SHARDS and all(v[1] in ('failure','cancelled') for v in TABLE['jobs'].values()),
            'Original proof is not eligible')
    artifact=get(f'actions/artifacts/{old.OBJECT}')
    require(artifact['id']==old.OBJECT and artifact['name']=='lean-objects' and not artifact['expired']
        and artifact['workflow_run']['id']==old.RUN and artifact['workflow_run']['head_sha']==old.PARENT
        and artifact['size_in_bytes']==6673765212 and artifact['digest']=='sha256:'+old.CHECKSUM,
        'Original build archive changed')

INTERRUPTED='5e14f67cfc0afe7d54fc1e1f326ba93b379abbd1'
FAILED={'base-b': 53129434726, 'base-a': 53129450429}
INVENTORIES={'base-a': 'cba15657093479e7358ea9b277c08bd929fe399ec28ad769d3ba677c8e095942', 'base-b': '2c80d3b7336a650329db68eee5c6a895058eb9470c669326bf9688df6197f6ae'}

PRE_SWAP='3297ab3a1e69d34cc1e3ec78255f6dbc68b4883e'
SWAPPED={'base-b':(53132186315,164531037081),'base-a':(53132205259,164531102361)}

SHARED='513598331a4ff1f41b523217bb1f1be61b4cdf15'
BADGE='0452849df159d92a58b820787f0e29771708d3fc'

def gate():
    env=os.environ
    sha, run = env['GITHUB_SHA'], int(env['GITHUB_RUN_ID'])
    def git(*args):
        return sp.check_output(['git',*args],text=True).strip()
    require(FAMILY in FAMILIES and GROUP in LABELS|{'base'} and env['GITHUB_REPOSITORY']==old.REPO
            and env['GITHUB_REF']=='refs/heads/main' and env['GITHUB_RUN_ATTEMPT']=='1'
            and env['GITHUB_EVENT_NAME']=='workflow_dispatch' and git('rev-parse','HEAD')==sha
            and git('rev-parse','HEAD^')=='0452849df159d92a58b820787f0e29771708d3fc'
            and git('rev-parse','HEAD~2')=='513598331a4ff1f41b523217bb1f1be61b4cdf15'
            and git('rev-parse','HEAD~3')==PRE_SWAP and git('rev-parse','HEAD~4')==INTERRUPTED and git('rev-parse','HEAD~5')==CHAIN and git('rev-parse','HEAD~6')==PREVIOUS
            and git('rev-parse','HEAD~7')==INITIAL
            and git('rev-parse','HEAD~9')==old.PARENT
            and old.get('git/ref/heads/main')['object']['sha']==sha,'Unexpected main or attempt')
    require(git('diff','--name-status',SHARED,BADGE).splitlines()==
            ['M\t.github/workflows/lean.yml','M\tREADME.md'],'Changed build-only transition')
    expected=sorted(['.github/scripts/'+f for f in ('delta_worker.py','ReplayDelta.lean','common.json')]+[WF])
    require(git('diff','--name-status',INITIAL,SHARED).splitlines()==['A\t'+f for f in expected],
            'Non-additive verification change')
    require(git('diff','--name-status',INTERRUPTED,SHARED).splitlines()==
        ['M\t'+f for f in expected if not f.endswith('/common.json')],'Unexpected verifier edits')
    for a,b in [(INTERRUPTED,PRE_SWAP),(PRE_SWAP,SHARED),(BADGE,sha)]:
        require(git('diff','--name-status',a,b).splitlines()==
            ['M\t'+f for f in expected if not f.endswith('/common.json')],'Unexpected replay changes')
    original(old.get)
    legacy=old.get('actions/workflows/recover-one.yml/runs?per_page=100')
    require(len(legacy['workflow_runs'])==legacy['total_count']==2 and
        {r['id'] for r in legacy['workflow_runs']}=={PILOT,old.PREVIOUS_RUN},'Unexpected original recovery')
    first=old.get(f'actions/runs/{PILOT}')
    require(first['id']==PILOT and first['head_sha']==INITIAL and first['run_attempt']==1
            and first['display_title']=='Recover check-01','Unknown original pilot')
    validate_run(first,INITIAL,old.WF,'Recover check-01','cancelled')
    first_jobs=old.get(f'actions/runs/{PILOT}/jobs?per_page=100')
    job,=first_jobs['jobs']
    require(job['id']==164352778686 and job['conclusion']=='cancelled' and
        any(s['name'].startswith('Require strict inventory') and s['conclusion']=='cancelled'
            for s in job['steps']),'Unexpected pilot interruption')
    if GROUP=='check-01':
        prior_record=old.get('actions/artifacts/18389539744')
        require(prior_record['workflow_run']['id']==PILOT and prior_record['workflow_run']['head_sha']==INITIAL
            and prior_record['name']==GROUP and prior_record['digest']=='sha256:f6824398360ad5f429f149a5fa661a14b04284fb603acdedd23e69a74ef97f62','Wrong pilot evidence')
    rows=old.get('actions/workflows/recover-delta.yml/runs?per_page=100')
    attempts=[r for r in rows['workflow_runs'] if r['head_sha']==INTERRUPTED]
    require(len(attempts)==2 and {r['id'] for r in attempts}==set(FAILED.values()),'Wrong interrupted jobs')
    for label,rid in FAILED.items():
        r,=[r for r in attempts if r['id']==rid]
        validate_run(r,INTERRUPTED,WF,'Certified '+label,'failure')
    blocked=[r for r in rows['workflow_runs'] if r['head_sha']==PRE_SWAP]
    require(len(blocked)==2 and {r['id'] for r in blocked}=={v[0] for v in SWAPPED.values()},
            'Unknown previous extension')
    for label,(rid,jid) in SWAPPED.items():
        r,=[r for r in blocked if r['id']==rid]
        validate_run(r,PRE_SWAP,WF,'Certified '+label,'cancelled')
        job,=old.get(f'actions/runs/{rid}/jobs?per_page=100')['jobs']
        require(job['id']==jid and job['run_id']==rid and job['run_attempt']==1 and job['head_sha']==PRE_SWAP
                and job['conclusion']=='cancelled' and any(s['name']=='Check common declarations in an empty kernel'
                and s['conclusion']=='cancelled' for s in job['steps']),'Wrong interrupted stage')
    previous,=[r for r in rows['workflow_runs'] if r['head_sha']==SHARED]
    validate_run(previous,SHARED,WF,'Certified base-b','cancelled')
    require(previous['id']==53199816941,'Unexpected prior kernel run')
    job,=old.get('actions/runs/53199816941/jobs?per_page=10')['jobs']
    require(job['id']==164744142919 and job['conclusion']=='cancelled' and any(
        s['name']=='Check common declarations in an empty kernel' and s['conclusion']=='cancelled'
        for s in job['steps']),'Wrong interrupted kernel job')
    history=[r for r in rows['workflow_runs'] if r['head_sha'] not in (INTERRUPTED,PRE_SWAP,SHARED)]
    require({r['display_title']: r['id'] for r in history if r['head_sha']==CHAIN}==
            {'Certified '+k:v for k,v in ORIGINAL_BASES.items()},'Unexpected previous verification')
    require(len(history)+len(attempts)+len(blocked)+1==rows['total_count'] and all((r['head_sha']==sha or
            (r['head_sha']==CHAIN and r['id'] in ORIGINAL_BASES.values())) and
            r['head_branch']=='main' and r['run_attempt']==1 for r in history),'Unexpected recovery history')
    prior=[r for r in history if r['display_title']=='Certified '+REQUEST and r['id']!=run]
    plan={'base':env['BASE_RUN'],'proof':env['PROOF_RUN']}
    require(bool(plan['base'])==bool(NEED) and len(prior)==int(bool(plan['proof'])) and
        (not prior or (GROUP!='base' and str(prior[0]['id'])==plan['proof'])),
        'Duplicate verification or missing checkpoint')
    if GROUP not in ('base',PILOTS.get(FAMILY),'check-01'):
        title='Certified '+PILOTS[FAMILY]
        sample,=[r for r in history if r['display_title']==title and r['conclusion']=='success']
        validate_run(sample,sha,WF,title)
    write_json(ROOTS,FAMILIES[FAMILY]['roots'])
    if NEED:write_json(SEED,FAMILIES[NEED]['roots'])
    for kind,rid in plan.items():
        if not rid: continue
        require(re.fullmatch('[1-9][0-9]{5,18}',rid),'Bad producer ID')
        producer=old.get('actions/runs/'+rid)
        label=NEED if kind=='base' else GROUP
        origin=CHAIN if label in ORIGINAL_BASES else sha
        if origin==CHAIN:require(str(ORIGINAL_BASES[label])==rid,'Different initial producer')
        validate_run(producer,origin,WF,'Certified '+label,'success' if kind=='base' else 'failure')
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
        require(not artifact['expired'] and artifact['workflow_run']['head_sha']==origin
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
        dest=(ANCESTOR if GROUP=='base' else BASE) if kind=='base' else PROOF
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
    require(read_json(ROOTS)==FAMILIES[FAMILY]['roots'],'Unexpected common roots')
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
    safe=base['checkedSafe']+base['reusedSafe'] if base else 0
    variants=finish['variants']
    require(type(variants) is int and 0<=variants<=safe and
            n==finish['total'] and finish['reused']==inherited-variants and finish['reusedSafe']==safe-variants and
            finish['checkedSafe']>variants and n==finish['checkedSafe']+safe-variants+
            inventory['unsafe_skipped_count']+inventory['partial_skipped_count'],'Incomplete replay')
    seen=inherited
    markers=[]; changed=[]; alpha=[]
    for line in path.read_text().splitlines():
        if line.startswith('REPLAY_BATCH '):
            match=re.fullmatch(r'REPLAY_BATCH [0-9]+-[0-9]+ last=.+ checked=(\d+)/(\d+) next=(\d+)',line)
            require(match and int(match[1])==seen and int(match[2])==n and int(match[3])>0,'Missing batch')
            seen+=int(match[3])
        elif line.startswith('REPLAY_ALPHA '): alpha.append(line.replace('REPLAY_ALPHA ','REPLAY_VARIANT ',1))
        elif line.startswith('REPLAY_VARIANT '): changed.append(line)
        elif line.startswith('REPLAY_COMPLETE '): markers.append(line)
    require(len(alpha)==len(set(alpha)) and set(alpha)<=set(changed),'Missing proof variant')
    for label,pin in INVENTORIES.items():
        if roots==FAMILIES[label]['roots']:
            require(hashlib.sha256(json.dumps(inventory,sort_keys=True).encode()).hexdigest()==pin,
                    'Common input inventory changed')
    require(len(changed)==len(set(changed))==variants,'Missing variant proof')
    require(seen==n and markers==[f'REPLAY_COMPLETE {n}/{n}'],'Missing completion')
    return finish

def bound_parent(child,parent_objects):
    require(set(parent_objects['modules'])<=set(child['modules']) and
            all(child['hashes'].get(k)==v for k,v in parent_objects['hashes'].items()),
            'Parent objects differ from this scope')

def lineage(path,label,who,producer):
    cert=read_json(path/'certificate.json')
    roots=FAMILIES[label]['roots']
    key=hashlib.sha256((json.dumps(roots,ensure_ascii=False,indent=2)+'\n').encode()).hexdigest()
    expected=dict(who,roots=key)
    if label in ORIGINAL_BASES:
        require(producer==str(ORIGINAL_BASES[label]),'Changed initial producer')
        require(who['driver']==digest(DRIVER) and who['worker']==digest(Path(__file__)),'Unrecognized verifier')
        expected.update(revision=CHAIN,worker=CHAIN_WORKER,
            driver='e9192604cfecd208ec569a351b14d2bfefe4fa24451ba0f9e2e50e0fc4567acc')
    require(cert['family']==label and cert['identity']==expected and
            cert['producer']==producer and cert['log']==digest(path/'kernel.log') and
            len(cert['objects']['modules'])==len(cert['objects']['hashes'])>0,
            'Invalid common kernel checkpoint')
    lower=UPSTREAM[label]
    prior=None
    if lower:
        nested=path/'previous'
        require(cert['previousHash']==digest(nested/'certificate.json') and cert['previousRun'],
                'Missing previous common proof')
        prior=lineage(nested,lower,who,cert['previousRun'])
        bound_parent(cert['objects'],prior['objects'])
    else:
        require(not cert['previousHash'] and not cert['previousRun'],'Unexpected initial checkpoint')
    require(cert['summary']==result(path/'kernel.log',roots,cert['objects'],prior['summary'] if prior else None),
            'Common replay coverage changed')
    return cert

def thrashing(samples):
    if len(samples)<21:return False
    rows=samples[-21:]
    marker=rows[-1]['progress']
    if not marker.startswith('REPLAY_BATCH '):return False
    for row in rows:
        pressure=re.search(r'full avg10=([0-9.]+)',row['pressure'])
        if row['phase']!='base' or row['progress']!=marker or row['swap'] < 22*1024**3 or not pressure:
            return False
        if float(pressure[1])<20:return False
    from datetime import datetime
    delta=[(datetime.fromisoformat(b['utc'])-datetime.fromisoformat(a['utc'])).total_seconds()
           for a,b in zip(rows,rows[1:])]
    return min(delta)>=44 and max(delta)<90 and sum(delta)>=900

def checked_base_process(command,stream):
    import json, signal, os
    with sp.Popen(command,stdout=stream,start_new_session=True) as proc:
        try:
            while True:
                try:
                    rc=proc.wait(timeout=45)
                    if rc:raise sp.CalledProcessError(rc,command)
                    return
                except sp.TimeoutExpired:pass
                records=Path('tmp/measurements.log').read_text().splitlines()
                if len(records)<21:continue
                try:samples=[json.loads(s) for s in records[-21:]]
                except json.JSONDecodeError:continue
                marker=samples[-1]['progress']
                if (marker.startswith('REPLAY_BATCH ') and all(r['progress']==marker for r in samples)
                        and proc.poll() is None):
                    raise RuntimeError('Kernel has remained on this batch for 15 minutes: '+marker)
                if thrashing(samples) and proc.poll() is None:
                    raise RuntimeError('No completed replay batch for 15 minutes under sustained swap pressure: '+str(samples[-1]))
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid,signal.SIGTERM)
                try:proc.wait(timeout=15)
                except sp.TimeoutExpired:
                    os.killpg(proc.pid,signal.SIGKILL)
                    proc.wait()


def certify():
    BASE.mkdir(parents=True)
    roots=read_json(ROOTS)
    who=identity()
    state=read_json(TEMP/'producer.json')
    prior=None
    arg='--fresh'
    if NEED:
        require(read_json(SEED)==FAMILIES[NEED]['roots'],'Different imported scope')
        prior=lineage(ANCESTOR,NEED,who,state['base'])
        require(prior['objects']==attest(read_json(SEED),'seed-before'),'Different common objects')
        arg=str(SEED)
    before=attest(roots,'common-before')
    if prior:bound_parent(before,prior['objects'])
    log=BASE/'kernel.log'
    with log.open('x') as stream:
        checked_base_process(['lake','env','lean','-j1','-s65536','-DautoImplicit=false','--run',
                str(DRIVER),arg,*roots],stream)
    summary=result(log,roots,before,prior['summary'] if prior else None)
    require(before==attest(roots,'common-after') and who==identity(),'Base inputs changed')
    if prior:
        require(prior==lineage(ANCESTOR,NEED,who,state['base']) and
                prior['objects']==attest(read_json(SEED),'seed-after'),'Parent proof changed')
        shutil.copytree(ANCESTOR,BASE/'previous')
    write_json(BASE/'certificate.json',dict(identity=who,objects=before,summary=summary,log=digest(log),
             producer=state['run'],family=FAMILY,previousRun=state['base'],
             previousHash=digest(ANCESTOR/'certificate.json') if prior else ''))
    lineage(BASE,FAMILY,who,state['run'])
    print('Verified common closure',FAMILY,summary,flush=True)

def check_base(now):
    cert=lineage(BASE,FAMILY,identity(),read_json(TEMP/'producer.json')['base'])
    require(cert['objects']==now,'Unverified or different common closure')
    return cert['summary']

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
    bound_parent(proof['objects'],common)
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
        old.SHARD=PILOTS.get(FAMILY,'check-17') if GROUP=='base' else GROUP
        if not (TEMP/'proof.swap').exists(): old.reserve()
        else:
            require(mode=='replay' and str(TEMP/'proof.swap') in Path('/proc/swaps').read_text(),
                    'Swap is not active')
        sys.exit(isolated(mode))
    else: raise SystemExit('Invalid worker command')
