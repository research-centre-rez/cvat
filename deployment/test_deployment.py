#!/usr/bin/env python3
"""Run with Python 3 + Docker Compose CLI. No daemon, containers or private values needed."""
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
REAL_DOCKER = shutil.which('docker')
BACKEND = 'cvat/server@sha256:e4ff37f1b598b35e65d399230443c4dd4a60fe6131c8952239c7089ea3b518fb'
UI = 'cvat/ui@sha256:d317c320fbcd60f1e07e9529706bd5d3af6ae9e40d659ac9449d655f3d71b47e'
FAKE_DOCKER = r'''#!/usr/bin/env python3
import json,os,sys
from pathlib import Path
root=Path(os.environ['FIXTURE']); args=sys.argv[1:]
with (root/'calls.jsonl').open('a') as f: f.write(json.dumps(['docker']+args)+'\n')
state=json.loads((root/'state.json').read_text())
if args[0]=='compose':
 if args[1]=='version': print('2.31.0'); sys.exit()
 if 'config' in args:
  m=json.loads((root/('model.json' if any(a.endswith('docker-compose.cvr.yml') for a in args) else 'base.json')).read_text())
  print('\n'.join(m['services']) if '--services' in args else json.dumps(m)); sys.exit()
 if 'up' in args or 'exec' in args: sys.exit()
elif args[0]=='info':
 if '--format' in args:
  print(json.dumps({'nvidia':{}}) if 'Runtimes' in args[-1] and os.environ.get('GPU')=='yes' else ('{}' if 'Runtimes' in args[-1] else 'x86_64'))
 sys.exit()
elif args[0]=='ps':
 print('sam-id' if state.get('sam') else ''); sys.exit()
elif len(args)>2 and args[1]=='inspect':
 kind=args[0]; names=args[2:]; output=[]
 for name in names:
  value=state.get(kind,{}).get(name)
  if value is None:
   print('Error: No such '+kind+': '+name,file=sys.stderr); sys.exit(1)
  output.append(value)
 print(json.dumps(output)); sys.exit()
print('Unexpected mock command: '+repr(args),file=sys.stderr); sys.exit(99)
'''
FAKE_NUCTL = r'''#!/usr/bin/env python3
import json,os,sys
from pathlib import Path
root=Path(os.environ['FIXTURE']); a=sys.argv[1:]
with (root/'calls.jsonl').open('a') as f: f.write(json.dumps(['nuctl']+a)+'\n')
state=json.loads((root/'state.json').read_text())
if os.environ.get('NUCTL_FAIL')=='yes': sys.exit(2)
name='pth-facebookresearch-sam-vit-h'
function={'metadata':{'name':name,'namespace':'nuclio','labels':{'nuclio.io/project-name':'cvat'}},'status':{'state':'ready'}}
if a[:2]==['get','functions']:
 print(json.dumps(function) if state.get('registered') else 'No functions found')
elif a[:2]==['get','projects']:
 print(json.dumps({'metadata':{'name':'cvat'}}) if state.get('project') else 'No projects found')
elif a[:2]==['create','project']: state['project']=True
elif a[0]=='deploy': state['registered']=True
else: sys.exit(99)
(root/'state.json').write_text(json.dumps(state))
'''


def clean_env():
    return {k:v for k,v in os.environ.items() if not k.startswith(('COMPOSE_', 'CVR_STINGER_', 'CVAT_', 'CVR_PROFILE'))}


def synthetic():
    values = {}
    raw = (ROOT/'docker-compose.stinger.yml').read_text()
    for key in set(re.findall(r'\$\{(CVR_STINGER_[A-Z0-9_]+)\?', raw)):
        value = 'synthetic-value'
        if '_LABELS_' in key: value = 'test.'+key+'=synthetic'
        elif '_EXTRA_HOSTS_' in key: value = 'synthetic.invalid=192.0.2.1'
        elif re.search(r'_VOLUMES_\d+_SOURCE$', key): value = '/tmp/synthetic/'+key
        elif key.startswith('CVR_STINGER_VOLUMES_'): value = 'synthetic_'+key.lower()
        elif key == 'CVR_STINGER_NETWORKS_EXISTING_NETWORK_1_NAME': value = 'synthetic_cvat'
        elif '_ALIASES_' in key: value = 'synthetic-'+key.lower()
        values[key] = value
    return values


def resolve(files, env, env_file='/dev/null'):
    command = [REAL_DOCKER, 'compose', '--project-name', 'cvat', '--project-directory', str(ROOT), '--env-file', env_file]
    for name in files: command += ['-f', str(ROOT/name)]
    result = subprocess.run(command+['config','--format','json'], capture_output=True,text=True,env=env)
    if result.returncode: raise RuntimeError(result.stderr)
    return json.loads(result.stdout)


class DeploymentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.values = synthetic()
        cls.stinger_base = resolve(['docker-compose.stinger.yml'], dict(clean_env(), **cls.values))
        cls.stinger = resolve(['docker-compose.stinger.yml','docker-compose.cvr.yml'], dict(clean_env(), **cls.values))
        cls.portable = resolve(['docker-compose.yml','components/serverless/docker-compose.serverless.yml','deployment/docker-compose.portable.yml','docker-compose.cvr.yml'], dict(clean_env(),CVAT_HOST='test.example.invalid',CVAT_BASE_URL='http://test.example.invalid:8080'))

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='cvr-deployment-test-', dir=ROOT.parent)
        self.dir = Path(self.tmp.name)
        for name in ('deploy_stinger.sh','deploy_sam.sh','docker-compose.yml','docker-compose.stinger.yml','docker-compose.cvr.yml','.env.example','components/serverless/docker-compose.serverless.yml','deployment/common.sh','deployment/verify.py','deployment/sam_state.py','deployment/docker-compose.portable.yml'):
            dest=self.dir/name; dest.parent.mkdir(parents=True,exist_ok=True); shutil.copy2(ROOT/name,dest)
        (self.dir/'.env').write_text('CVAT_HOST=test.example.invalid\nCVAT_BASE_URL=http://test.example.invalid:8080\n')
        self.bin=self.dir/'bin'; self.bin.mkdir()
        self.exe('docker',FAKE_DOCKER)
        for name,output in [('hostname','test-server'),('uname','Linux'),('id','0'),('flock','')]: self.exe(name,'#!/bin/sh\nprintf "%s\\n" '+shlex.quote(output)+'\n')
        self.state={'container':{},'image':{},'volume':{},'network':{}}
        self.env=dict(clean_env(),PATH=str(self.bin)+os.pathsep+os.environ['PATH'],FIXTURE=str(self.dir),TMPDIR=str(self.dir))
        self.model=copy.deepcopy(self.portable)
        (self.dir/'base.json').write_text(json.dumps(self.stinger_base))
        (self.dir/'model.json').write_text(json.dumps(self.model))
        self.save()
        # Test-only CLI executable; adapt its checksum ONLY in this disposable copy.
        self.exe('nuctl',FAKE_NUCTL)
        tool=self.dir/'deployment/.tools/nuctl-1.16.3-linux-amd64'; tool.parent.mkdir(); tool.write_text(FAKE_NUCTL); tool.chmod(0o700)
        sam=self.dir/'deploy_sam.sh'; sam.write_text(sam.read_text().replace('519df095e6e6f400093814bd45695242cebb3fa62e3dc96b3ec3929f4313ed9f',hashlib.sha256(FAKE_NUCTL.encode()).hexdigest()))

    def tearDown(self): self.tmp.cleanup()
    def exe(self,name,text): p=self.bin/name; p.write_text(text); p.chmod(0o755)
    def save(self): (self.dir/'state.json').write_text(json.dumps(self.state))
    def calls(self):
        p=self.dir/'calls.jsonl'
        return [json.loads(line) for line in p.read_text().splitlines()] if p.exists() else []
    def run_script(self,name='deploy_stinger.sh',args=(),success=True):
        self.save(); p=subprocess.run(['bash',str(self.dir/name),*args],capture_output=True,text=True,env=self.env,timeout=20)
        if success: self.assertEqual(p.returncode,0,p.stdout+p.stderr)
        else: self.assertNotEqual(p.returncode,0,p.stdout+p.stderr)
        return p
    def add_container(self,name,profile='portable',namespace='nuclio'):
        service=self.model['services'][name]; labels={'com.docker.compose.project':'cvat','com.docker.compose.service':name,'org.cvr.cvat.profile':profile}
        mounts=[{'Destination':m['target'],'Name':self.model['volumes'][m['source']]['name']} for m in service.get('volumes',[]) if m['type']=='volume']
        self.state['container'][service.get('container_name',name)]={'Config':{'Labels':labels},'Image':'image-'+name,'Mounts':mounts,'State':{'Running':True},'NetworkSettings':{'Networks':{next(iter(self.model['networks'].values()))['name']:{}}}}
        self.state['image'][service['image']]={'Id':'image-'+name}
        # Shared backend image ID must be equal for server and all workers.
        if name=='cvat_server' or name.startswith('cvat_worker_'):
            self.state['container'][service.get('container_name',name)]['Image']='backend-image'; self.state['image'][service['image']]={'Id':'backend-image'}
    def dependencies(self):
        for name in ('cvat_server','nuclio','cvat_redis_ondisk'): self.add_container(name)
    def sam(self,running=True,project='cvat',namespace='nuclio'):
        network=next(iter(self.model['networks'].values()))['name']
        self.state['sam']=True
        self.state['container']['sam-id']={'Config':{'Labels':{'nuclio.io/project-name':project,'nuclio.io/platform':'local','nuclio.io/namespace':namespace}},'NetworkSettings':{'Networks':{network:{}}},'State':{'Running':running,'Health':{'Status':'healthy'}}}
    def stinger_mode(self):
        self.model=copy.deepcopy(self.stinger); (self.dir/'model.json').write_text(json.dumps(self.model))
        private=self.dir/'private'; private.mkdir(mode=0o700)
        values=dict(self.values,CVR_STINGER_APPROVED_BACKEND_IMAGE=BACKEND,CVR_STINGER_APPROVED_UI_IMAGE=UI,CVR_STINGER_APPLICATION_SERVICES='cvat_server cvat_ui',CVR_STINGER_SAM_RUNTIME_CAPTURED='yes',CVR_STINGER_SAM_PROJECT='cvat',CVR_STINGER_SAM_NETWORK='synthetic_cvat',CVR_STINGER_SAM_REDIS_HOST='cvat_redis_ondisk',CVR_STINGER_SAM_REDIS_PORT='6666')
        profile=private/'stinger.env.sh'; profile.write_text(''.join('export '+k+'='+shlex.quote(v)+'\n' for k,v in values.items())); profile.chmod(0o600)
        common=self.dir/'deployment/common.sh'; common.write_text(common.read_text().replace('cvr_private=/etc/cvr-cvat','cvr_private='+shlex.quote(str(private))))
        # Disposable fixture ownership differs from real root-owned production profile.
        check=self.dir/'deployment/verify.py'; check.write_text(check.read_text().replace('s.st_uid == 0','s.st_uid == os.getuid()'))
        self.exe('hostname','#!/bin/sh\necho stinger\n')
        for key,v in self.model['volumes'].items(): self.state['volume'][v['name']]={'Labels':{}}
        for key,v in self.model['networks'].items(): self.state['network'][v['name']]={'Labels':{}}

    def test_real_compose_stinger_is_unchanged(self):
        a={k:v for k,v in self.stinger_base.items() if not k.startswith('x-')}; b={k:v for k,v in self.stinger.items() if not k.startswith('x-')}
        self.assertEqual(a,b); self.assertEqual(len(b['volumes']),8); self.assertTrue(all(v['external'] for v in b['volumes'].values()))
    def test_real_portable_complete_stack(self):
        self.assertEqual(len(self.portable['services']),19)
        self.assertTrue(all(not v.get('external') for v in self.portable['volumes'].values()))
        self.assertEqual(self.portable['services']['cvat_ui']['labels']['traefik.http.services.cvat-ui.loadbalancer.server.port'],'8000')
        self.assertEqual(self.portable['services']['nuclio']['ports'][0]['host_ip'],'127.0.0.1')
        self.assertEqual(self.portable['services']['traefik']['environment']['TRAEFIK_PROVIDERS_DOCKER_NETWORK'],'cvat_cvat')
        self.assertEqual(self.portable['services']['cvat_server']['environment']['CVAT_SERVERLESS'],'1')
    def test_check_never_calls_engine_or_up(self):
        self.run_script(args=['--check']); self.assertFalse(any(c[1]=='info' or 'up' in c for c in self.calls()))
    def test_empty_server_starts_full_stack(self):
        self.run_script(); calls=self.calls(); up=[c for c in calls if 'up' in c][0]
        self.assertIn('missing',up); self.assertNotIn('--no-deps',up); self.assertIn('cvat_db',up); self.assertIn('nuclio',up)
    def test_repeat_uses_existing_portable_resources(self):
        self.add_container('cvat_server'); self.add_container('cvat_db'); self.run_script()
    def test_foreign_container_rejected(self):
        self.add_container('cvat_db'); self.state['container']['cvat_db']['Config']['Labels']['com.docker.compose.project']='other'
        self.run_script(success=False); self.assertFalse(any('up' in c for c in self.calls()))
    def test_unlabelled_adoption_is_explicit(self):
        self.add_container('cvat_server',profile='')
        self.run_script(success=False); self.run_script(args=['--adopt-existing'])
    def test_old_version_is_not_silently_migrated(self):
        self.add_container('cvat_server'); self.state['container']['cvat_server']['Image']='old-version'
        self.run_script(success=False)
    def test_orphan_data_needs_explicit_reuse(self):
        v=self.model['volumes']['cvat_db']; self.state['volume'][v['name']]={'Labels':{'com.docker.compose.project':'cvat','com.docker.compose.volume':'cvat_db'}}
        self.run_script(success=False); self.run_script(args=['--reuse-data'])
    def test_foreign_network_rejected(self):
        self.state['network']['cvat_cvat']={'Labels':{'com.docker.compose.project':'other'}}; self.run_script(success=False)
    def test_stinger_default_is_app_only_no_pull(self):
        self.stinger_mode(); self.run_script(); up=[c for c in self.calls() if 'up' in c][0]
        self.assertIn('--no-deps',up); self.assertIn('never',up); self.assertEqual(up[-2:],['cvat_server','cvat_ui']); self.assertNotIn('cvat_db',up)
    def test_stinger_storage_not_an_application_shortcut(self):
        self.stinger_mode(); self.run_script(args=['--apply','cvat_db'],success=False)
    def test_stinger_explicit_proxy_only(self):
        self.stinger_mode(); self.run_script(args=['--apply','traefik']); self.assertEqual([c for c in self.calls() if 'up' in c][0][-1],'traefik')
    def test_sam_noop_does_not_call_nuctl_or_compose_up(self):
        self.dependencies(); self.sam(); self.run_script('deploy_sam.sh'); self.assertFalse(any(c[0]=='nuctl' or 'up' in c for c in self.calls()))
    def test_sam_stopped_requires_redeploy(self):
        self.dependencies(); self.sam(False); self.run_script('deploy_sam.sh',success=False)
    def test_sam_foreign_project_rejected(self):
        self.dependencies(); self.sam(project='other'); self.run_script('deploy_sam.sh',args=['--redeploy'],success=False)
    def test_sam_fresh_cpu_creates_project_and_only_sam(self):
        self.dependencies(); self.run_script('deploy_sam.sh',args=['--cpu']); calls=self.calls()
        self.assertTrue(any(c[:3]==['nuctl','create','project'] for c in calls)); deploy=[c for c in calls if c[:2]==['nuctl','deploy']][0]
        self.assertTrue(any(a.endswith('/function.yaml') for a in deploy)); self.assertFalse(any('up' in c or 'build' in c for c in calls))
    def test_sam_inventory_failure_does_not_create_project(self):
        self.dependencies(); self.env['NUCTL_FAIL']='yes'; self.run_script('deploy_sam.sh',args=['--cpu'],success=False)
        self.assertFalse(any(c[:2]==['nuctl','create'] or c[:2]==['nuctl','deploy'] for c in self.calls()))
    def test_sam_gpu_missing_driver_no_deploy(self):
        self.dependencies(); self.run_script('deploy_sam.sh',args=['--gpu'],success=False)
        self.assertFalse(any(c[:2]==['nuctl','deploy'] for c in self.calls()))
    def test_stinger_sam_keeps_actual_namespace(self):
        self.stinger_mode(); self.dependencies(); self.sam(namespace='existing-namespace'); self.run_script('deploy_sam.sh')
        self.assertFalse(any(c[0]=='nuctl' for c in self.calls()))
    def test_stinger_sam_redeploy_keeps_namespace(self):
        self.stinger_mode(); self.dependencies(); self.sam(namespace='existing-namespace'); self.state.update(project=True,registered=True)
        self.run_script('deploy_sam.sh',args=['--redeploy','--cpu']); deploy=[c for c in self.calls() if c[:2]==['nuctl','deploy']][0]
        self.assertEqual(deploy[deploy.index('--namespace')+1],'existing-namespace')
    def test_wrong_script_option_does_not_apply_cvat(self):
        self.run_script(args=['--gpu'],success=False); self.assertFalse(any('up' in c for c in self.calls()))
    def test_unhealthy_sam_needs_explicit_redeploy(self):
        self.dependencies(); self.sam(); self.state['container']['sam-id']['State']['Health']['Status']='unhealthy'
        self.run_script('deploy_sam.sh',success=False); self.assertFalse(any(c[0]=='nuctl' for c in self.calls()))
    def test_gpu_redeploy_does_not_silently_fall_back_to_cpu(self):
        self.dependencies(); self.sam(); self.state['container']['sam-id']['HostConfig']={'DeviceRequests':[{'Count':-1,'Capabilities':[['gpu']]}]}
        self.run_script('deploy_sam.sh',args=['--redeploy'],success=False); self.assertFalse(any(c[:2]==['nuctl','deploy'] for c in self.calls()))
    def test_no_destructive_commands_in_helpers(self):
        text='\n'.join((ROOT/p).read_text() for p in ('deploy_stinger.sh','deploy_sam.sh','deployment/common.sh'))
        for term in ('--remove-orphans','--force-recreate','--renew-anon-volumes','docker system prune','compose down'): self.assertNotIn(term,text)


if __name__=='__main__': unittest.main(verbosity=2)
