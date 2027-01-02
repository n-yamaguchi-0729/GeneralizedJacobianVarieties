"""Accept only the exact, audited public main build. Retain original provenance on reuse."""
import sys, os, re
import publish_cache as pc
from publish_cache import api, check, cmd, repo, rev, run

def inspect():
    check(repo == 'n-yamaguchi-0729/GeneralizedJacobianVarieties' and re.fullmatch(r'[0-9a-f]{40}',rev) and run.isdigit(),'Incorrect target')
    check(os.environ['GITHUB_EVENT_NAME']=='workflow_run' and os.environ['GITHUB_REF']=='refs/heads/main','Not main')
    r=api('/actions/runs/'+run)
    check(r['id']==int(run) and r['path']=='.github/workflows/lean.yml' and r['name']=='Lean build'
          and r['head_branch']=='main' and r['event'] in ('push','workflow_dispatch')
          and r['head_repository']['full_name']==r['repository']['full_name']==repo
          and not r['repository']['private'] and r['status']=='completed' and r['conclusion']=='success',
          'Invalid upstream build')
    check(cmd('git','rev-parse','HEAD')==rev,'Checkout mismatch')
    if r['head_sha']!=rev or api('/git/ref/heads/main')['object']['sha']!=rev:
        print('Superseded by a newer main revision')
        return 'obsolete'
    jobs=api('/actions/runs/'+run+'/jobs?filter=latest&per_page=100')
    check(jobs['total_count']==len(jobs['jobs'])==1,'Unexpected job count')
    job=jobs['jobs'][0]
    check(job['name']=='Lean build' and job['conclusion']=='success' and job['head_sha']==rev
          and job['run_id']==int(run),'Unverified build')
    def get(name):
        a=[s['conclusion'] for s in job['steps'] if s['name']==name]
        check(len(a)==1,'Missing or ambiguous step '+name)
        return a[0]
    compiled=get('Build Nyll')
    extras=[get(s) for s in ('Recheck traces and package objects','Upload checked Lean objects')]
    if compiled=='success':
        check(extras==['success','success'],'Build outputs not published to Actions')
        return 'fresh'
    check(compiled=='skipped' and extras==['skipped','skipped']
          and get('Reuse the successful build only for identical Lean inputs')=='success','No valid reuse')
    raw=cmd('git','ls-tree','HEAD','--','Nyll','Nyll.lean','lakefile.toml','lakefile.lean','lake-manifest.json','lean-toolchain','.gitattributes')
    check(pc.hashlib.sha256((raw+'\n').encode()).hexdigest()=='ac741f08ca4416012f2fa32d53a0fde2b0e908af7c638fcf84e969d354d41033','Reused inputs have changed')
    old=api('/actions/jobs/163883590006')
    check(old['id']==163883590006 and old['run_id']==52897370250 and old['head_sha']=='8d6c3d7feb7cb435db749cdaaf90313c42632b8d' and
          old['conclusion']=='success' and old['name'] in ('verify / build','build') and
          any(s['name']=='Build all sources and recheck their traces' and s['conclusion']=='success'
              for s in old['steps']),'Invalid original build')
    rel=api('/releases/tags/cache-8d6c3d7feb7cb435db749cdaaf90313c42632b8d-linux-x86_64')
    check(not rel['draft'] and not rel['prerelease'] and rel['tag_name']=='cache-8d6c3d7feb7cb435db749cdaaf90313c42632b8d-linux-x86_64','Invalid release')
    actual={a['name']:(a['size'],a['digest']) for a in rel['assets'] if a['state']=='uploaded'}
    expected={'objects.tar.zst.part-001': (1992294400, 'sha256:c364af13e927cce57150d102d65415890d3fd8a29d12985b0546a2b4c3ac845f'), 'objects.tar.zst.part-002': (1992294400, 'sha256:9c9f36c0fa443d8facbfa29b0d3b140b4599c2ac932158ea85ed0bb02d198c80'), 'objects.tar.zst.part-003': (1992294400, 'sha256:c82cf8084236f0f5e4416d736326f263a3df892c6e0a04c1ad4643495f55975f'), 'objects.tar.zst.part-004': (696881526, 'sha256:b11e5b40cef838ab9e6af03753fc8078da6e2e2e46fa595ce41a10a534aecc33')}
    check(all(actual.get(k)==v for k,v in expected.items()),'Existing release does not match published digests')
    with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as out:
        print('Identical inputs. Verified [published objects]('+rel['html_url']+') against their recorded SHA-256 digests.',file=out)
    return 'reused'

def release():
    check(inspect()=='fresh','Only a new checked build can be published')
    audit=api('/actions/runs/'+os.environ['GITHUB_RUN_ID']+'/jobs?filter=latest&per_page=100')
    check(audit['total_count']==len(audit['jobs']),'Incomplete audit lookup')
    jobs=[j for j in audit['jobs'] if j['name']=='Audit cache inputs']
    check(len(jobs)==1 and jobs[0]['head_sha']==rev and jobs[0]['conclusion']=='success'
          and any(s['name']=='Validate the pinned exporter and both kernels before the full build'
                  and s['conclusion']=='success' for s in jobs[0]['steps']),'Required audit missing')
    existing=pc.release()
    if existing and not existing['draft']:
        check(existing['target_commitish']==rev and any(a['name']=='cache-manifest.json' for a in existing['assets']),
              'Unexpected release')
        print('Already published',existing['html_url'])
        return
    pc.publish_checked(rev)

if __name__=='__main__':
    if sys.argv[1:]==['inspect']:
        mode=inspect()
        with open(os.environ['GITHUB_OUTPUT'],'a') as f:print('mode='+mode,file=f)
    elif sys.argv[1:]==['release']:release()
    else:raise ValueError('Unknown operation')
