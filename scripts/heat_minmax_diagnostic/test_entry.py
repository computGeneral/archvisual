"""Only new deadline/path integration fixtures; no services or real window."""
import ast
import copy
import importlib.util
import json
import os
from pathlib import Path
import sys
import hashlib
import socket
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

CODE = Path(__file__).resolve().parent
sys.path.insert(0, str(CODE))
from launch_budget import inherited_budget


class EntryBudgetTests(unittest.TestCase):
    def env(self, **values):
        return dict(HEAT_WINDOW_LAUNCH_WALL='1000.25', HEAT_WINDOW_END_EPOCH='1299',
                    HEAT_WINDOW_TERM_EPOCH='1292', **values)

    def test_startup_consumes_existing_budget(self):
        started, wall, deadline = inherited_budget(self.env(), 5050, 1050.25)
        self.assertEqual((started, wall, deadline), (5000, 1000.25, 5291.75))
        self.assertLess(deadline, started+299)

    def test_startup_cannot_reset_window(self):
        with self.assertRaisesRegex(RuntimeError, 'Insufficient'):
            inherited_budget(self.env(), 5110, 1110.25)

    def test_expired_refused(self):
        with self.assertRaises(RuntimeError):
            inherited_budget(self.env(), 5400, 1400.25)

    def test_future_start_refused(self):
        with self.assertRaises(RuntimeError):
            inherited_budget(self.env(), 5000, 999)

    def test_extension_refused(self):
        env = self.env(); env['HEAT_WINDOW_END_EPOCH'] = '1300'
        env['HEAT_WINDOW_TERM_EPOCH'] = '1293'
        with self.assertRaises(RuntimeError):
            inherited_budget(env, 5000, 1000.25)

    def test_kill_margin_cannot_be_added_after_deadline(self):
        env = self.env(); env['HEAT_WINDOW_TERM_EPOCH'] = '1299'
        with self.assertRaises(RuntimeError):
            inherited_budget(env, 5000, 1000.25)

    def test_nonfinite_refused(self):
        for key in ('HEAT_WINDOW_LAUNCH_WALL', 'HEAT_WINDOW_END_EPOCH', 'HEAT_WINDOW_TERM_EPOCH'):
            with self.subTest(key=key), self.assertRaises((RuntimeError, ValueError)):
                env = self.env(); env[key] = 'nan'
                inherited_budget(env, 5000, 1000.25)

    def test_no_entry_context_refused(self):
        with self.assertRaises(KeyError):
            inherited_budget({}, 5000, 1000.25)


class MaintainedPathsTests(unittest.TestCase):
    def test_repo_is_independent_code_root(self):
        from diagnostic_paths import REPO
        self.assertEqual(REPO, CODE.parents[1])

    def test_no_preparation_default(self):
        from diagnostic_paths import preparation
        with patch.dict(os.environ, {}, clear=True), self.assertRaises(RuntimeError):
            preparation()

    def test_explicit_preparation(self):
        from diagnostic_paths import preparation
        with patch.dict(os.environ, HEAT_MINMAX_PREPARATION=str(CODE)):
            self.assertEqual(preparation(), CODE)

    def test_relative_preparation_refused(self):
        from diagnostic_paths import preparation
        with patch.dict(os.environ, HEAT_MINMAX_PREPARATION='.'), self.assertRaises(RuntimeError):
            preparation()

    def test_code_paths_not_preparation_executables(self):
        source = (CODE/'run_pointer.py').read_text()
        self.assertIn("CODE / 'minmax_controller.cjs'", source)
        self.assertIn("CODE / 'remote_supervisor.py'", source)
        self.assertNotIn("HERE / 'remote_supervisor.py'", source)
        self.assertIn("NODE_OPTIONS='--require ' + str(CODE / 'remote_cdp.cjs')", source)

    def test_outer_launch_has_no_environment_selection(self):
        launch = (CODE/'launch.sh').read_text()
        inner = (CODE/'launch_inner.sh').read_text()
        self.assertIn('exec /usr/bin/timeout --signal=TERM --kill-after=5s', launch)
        self.assertIn('"$((left-7))s"', launch)
        self.assertIn('exec python3 -B', inner)
        for text in (launch, inner):
            self.assertNotIn('export PATH=', text)
            self.assertNotIn('shared_env.sh', text)
            self.assertNotIn('.venv', text)
        self.assertNotIn('--foreground', launch)

    def test_python_sources_parse_without_import(self):
        for file in CODE.glob('*.py'):
            with self.subTest(file=file.name):
                ast.parse(file.read_text(), filename=str(file))

    def test_shell_uses_single_saved_clock_for_duration(self):
        source = (CODE/'launch.sh').read_text()
        self.assertIn('left=$(( $1 - ${HEAT_WINDOW_LAUNCH_WALL%.*} ))', source)
        self.assertNotIn('EPOCHSECONDS', source)


class TimeoutIdentityTests(unittest.TestCase):
    def check(self, **changes):
        from launch_identity import validate_identity
        parent = dict(pid=400, parent=300, group=400, start=100)
        data = dict(before=parent, after=parent.copy(), child=dict(pid=401,parent=400,group=400,start=101),
                    executable=Path('/usr/bin/timeout').resolve(),
                    argv=['/usr/bin/timeout','--signal=TERM','--kill-after=5s','292s','/bin/bash',
                          str(CODE/'launch_inner.sh'), '/tmp/exact-grant.json'],
                    parent_uid=1000,uid=1000,env={'HEAT_WINDOW_END_EPOCH':'1299','HEAT_WINDOW_LAUNCH_WALL':'1000.25'},
                    grant='/tmp/exact-grant.json')
        data.update(changes)
        return validate_identity(**data)

    def test_exact_direct_parent(self):
        self.assertEqual(self.check()['duration_seconds'], 292)

    def test_reused_parent_refused(self):
        with self.assertRaises(RuntimeError):
            self.check(after=dict(pid=400,parent=300,group=400,start=102))

    def test_plain_shell_parent_refused(self):
        with self.assertRaises(RuntimeError):
            self.check(executable=Path('/bin/bash').resolve())

    def test_foreign_uid_refused(self):
        with self.assertRaises(RuntimeError):
            self.check(parent_uid=1001)

    def test_other_grant_refused(self):
        with self.assertRaises(RuntimeError):
            self.check(grant='/tmp/other.json')

    def test_other_group_refused(self):
        with self.assertRaises(RuntimeError):
            self.check(child=dict(pid=401,parent=400,group=401,start=101))

    def test_permission_failure_propagated(self):
        from launch_identity import verify_timeout_parent
        with patch.object(Path, 'read_text', side_effect=PermissionError(13,'denied')):
            with self.assertRaises(PermissionError):
                verify_timeout_parent('/tmp/grant', {})


class PreparationIsolationTests(unittest.TestCase):
    def test_no_source_output(self):
        from prepare import protect_output
        with self.assertRaises(ValueError):
            protect_output(CODE/'new-output', Path('/tmp/old'), [])

    def test_no_old_package_output(self):
        from prepare import protect_output
        with self.assertRaises(RuntimeError):
            protect_output(Path('/tmp/old/new-output'), Path('/tmp/old'), [])

    def test_no_preserved_input_output(self):
        from prepare import protect_output
        with self.assertRaises(RuntimeError):
            protect_output(Path('/tmp/originals/new-output'), Path('/tmp/old'), ['/tmp/originals/input.csv'])

    def test_separate_output(self):
        from prepare import protect_output
        self.assertIsNone(protect_output(Path('/tmp/separate-new-output'), Path('/tmp/old'), ['/tmp/originals/input.csv']))

    def test_run_cannot_write_into_old_evidence(self):
        from prepare import protect_run_root
        for root in ('/tmp/old', '/tmp/old/child', '/tmp/originals'):
            with self.subTest(root=root), self.assertRaises(RuntimeError):
                protect_run_root(Path(root), Path('/tmp/old'), ['/tmp/originals/input.csv'])

    def test_run_may_use_shared_output_parent(self):
        from prepare import protect_run_root
        self.assertIsNone(protect_run_root(Path('/tmp'), Path('/tmp/old'), ['/tmp/originals/input.csv']))


class CentralResourcesTests(unittest.TestCase):
    def check(self, change=None, policy=None):
        from resource_admission import POLICY, validate_resources
        grant = dict(local_host='linux-host',target='mac-target',window_id='fresh-window',owner='central-owner',
                     not_before_utc='2026-11-13T01:00:00Z',not_after_utc='2026-11-13T01:04:59Z')
        resources = dict(linux_host='linux-host',mac_target='mac-target',tcp_ports=[18180,19229],
                         window_id='fresh-window',owner='central-owner',exclusive=True,
                         user_chrome_protected=True,conflicting_release_excluded=True,
                         valid_from_utc=grant['not_before_utc'],valid_until_utc=grant['not_after_utc'])
        resources.update(change or {})
        return validate_resources({'policy': POLICY if policy is None else policy},
                                  {'exclusive_resources':resources},grant)

    def test_exact_exclusive_declaration(self):
        self.assertTrue(self.check()['exclusive'])

    def test_undeclared_resources_refused(self):
        for field in ('exclusive','user_chrome_protected','conflicting_release_excluded'):
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                self.check({field:False})

    def test_foreign_window_host_owner_port_refused(self):
        for field, value in (('window_id','old-window'),('linux_host','other-host'),('mac_target','other-mac'),
                             ('owner','other-owner'),('tcp_ports',[18180])):
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                self.check({field:value})

    def test_incomplete_interval_refused(self):
        with self.assertRaises(RuntimeError):
            self.check({'valid_until_utc':'2026-11-13T01:04:58Z'})

    def test_no_parent_lease_policy(self):
        from resource_admission import POLICY
        with self.assertRaises(RuntimeError):
            self.check(policy=dict(POLICY,parent_python_lease=True))


class ReentryIntegrationTests(unittest.TestCase):
    """New wiring only: no subprocess, socket binding, server, SSH or browser."""
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ['HEAT_REENTRY_FIXTURE_ROOT'])
        root.mkdir(parents=True, exist_ok=True)
        cls.root = Path(tempfile.mkdtemp(prefix='pure-integration-', dir=root))
        (cls.root/'EXECUTION.json').write_text(json.dumps({'output_root':str(cls.root)}))
        cls.env = patch.dict(os.environ, HEAT_MINMAX_PREPARATION=str(cls.root))
        cls.env.start(); cls.addClassCleanup(cls.env.stop)
        import window_support, run_window, run_pointer, remote_supervisor
        cls.support, cls.outer, cls.runner, cls.remote = window_support, run_window, run_pointer, remote_supervisor
        cls.contract = window_support.reentry_contract()
        spec = importlib.util.spec_from_file_location('_reentry_static_fixture', CODE.parent/'heat_reentry_diagnostic/static_server.py')
        cls.server = importlib.util.module_from_spec(spec); spec.loader.exec_module(cls.server)

    def save(self, name, value):
        path = self.root/name
        path.write_text(json.dumps(value, sort_keys=True))
        return {'path':str(path), 'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}

    def grant(self):
        c = self.contract
        resource = dict(c.BUDGET, mac_cpu_hard_quota=None, mac_cpu_scheduling_capacity_requested=2)
        rh = self.save('RESOURCE_BUDGET.json', resource)['sha256']
        scenario = dict(mode=c.MODE, viewport_approved=True, viewport={'width':1500,'height':900},
            original_chart_size=[1316,848],width=1316,height=848,device_scale_factor=1,cell_pixels=16,
            max_canvas_pixels=1115968,pixel_tolerance=0,approved_continuation_classes=c.CONTINUABLE,
            bundle_sha256=c.BUNDLE_SHA256,total_output_budget_bytes=128*1024**2,
            sampler_budget_bytes=80*1024**2,controller_failure_reserve_bytes=32*1024**2,
            supervisor_reserve_bytes=16*1024**2,max_raw_bytes=24*1024**2,
            resource_budget=resource,resource_budget_sha256=rh)
        sh = self.save('SCENARIO.json', scenario)['sha256']
        bh = self.save('BUNDLE.json', {'fixture':'NOT_A_REAL_GRANT'})['sha256']
        ih = self.save('inputs.json', {'fixture':True})['sha256']
        begin,end='1970-01-01T00:16:40Z','1970-01-01T00:21:39Z'
        grant = dict(schema=c.SCHEMA, authorized=True,mode=c.MODE,target='gene@192.168.31.239',
            local_host=socket.gethostname(),attempts=1,pixel_tolerance=0,probe_order='before-backend-then-before-chrome',
            bundle_sha256=bh,window_id='OFFLINE-EXPIRED-FIXTURE',owner='OFFLINE-NOT-CENTRAL',scenario_sha256=sh,
            resource_budget_sha256=rh,linux_cpu_ids=[min(os.sched_getaffinity(0))],
            approved_diagnostic_continuation_failure_classes=c.CONTINUABLE,
            approved_diagnostic_continuation_after_neutral_fail=True,
            approved_continuation_classes=c.CONTINUABLE,continuation_authorized=True,
            evidence_budget_bytes=128*1024**2,not_before_utc=begin,not_after_utc=end,
            preflight_not_before_utc=begin,resource_admission_confirmed=True,
            output=str(self.root/'heat_reentry_run_unused_fixture'))
        grant['central_check']=self.save('check.json',dict(blocking=[],production_adopted=True,not_a_grant=True,
            eligible_to_preregister=True,domain_head={'sha256':'1'*64},registry_state_digest='2'*64,checked_utc=begin))
        grant['central_check_final']=self.save('final.json',dict(raw_exit=0,timed_out=False,release_verified=True,
            remaining_group=[],scan_errors=[],outer_errors=[],identity_error=None,
            output_hashes={'stdout.raw':grant['central_check']['sha256']}))
        grant['input_stability']=self.save('stability.json',dict(schema='archvisual.heat-input-stability.v1',stable=True,
            window_id=grant['window_id'],bundle_sha256=bh,inputs_sha256=ih,valid_from_utc=begin,valid_until_utc=end))
        from resource_admission import POLICY
        self.save('EXECUTION.json',dict(output_root=str(self.root),policy=POLICY))
        grant['central_admission']=self.save('admission.json',dict(schema='archvisual.heat-admission.v1',authorized=True,
            scope='heat-diagnostic-non-native',local_host=grant['local_host'],target=grant['target'],output=grant['output'],
            window_id=grant['window_id'],bundle_sha256=bh,central_check=grant['central_check'],
            central_check_final=grant['central_check_final'],input_stability=grant['input_stability'],
            exclusive_resources=dict(linux_host=grant['local_host'],mac_target=grant['target'],tcp_ports=[18180,19229],
                window_id=grant['window_id'],owner=grant['owner'],exclusive=True,user_chrome_protected=True,
                conflicting_release_excluded=True,valid_from_utc=begin,valid_until_utc=end)))
        return grant

    def validate(self, grant):
        return self.support.validate_grant(grant,self.root/'BUNDLE.json',100,1000,clock=lambda:100)

    def test_new_grant_exact_offline_contract(self):
        w, out = self.validate(self.grant())
        self.assertEqual(w.mode, self.contract.MODE)
        self.assertEqual(w.deadline,399)
        self.assertEqual(w.reentry_cpu_ids,[min(os.sched_getaffinity(0))])
        self.assertFalse(out.exists())

    def test_old_schema_cannot_authorize_new_mode(self):
        g=self.grant();g['schema']='archvisual.heat-minmax-grant.v1'
        with self.assertRaisesRegex(RuntimeError,'fresh execution'):self.validate(g)

    def test_missing_or_extra_continuation_rejected(self):
        for values in ([],self.contract.CONTINUABLE+['UNKNOWN']):
            g=self.grant();g['approved_diagnostic_continuation_failure_classes']=values;g['approved_continuation_classes']=values
            with self.subTest(values=values),self.assertRaises(RuntimeError):self.validate(g)

    def test_no_continuation_approval_rejected(self):
        g=self.grant();g['approved_diagnostic_continuation_after_neutral_fail']=False;g['continuation_authorized']=False
        with self.assertRaises(RuntimeError):self.validate(g)

    def test_unknown_mode_rejected(self):
        g=self.grant();g['mode']='arbitrary-command'
        with self.assertRaises(RuntimeError):self.validate(g)

    def test_cpu_quota_cannot_expand(self):
        g=self.grant();g['linux_cpu_ids']=[0,1]
        with self.assertRaises(RuntimeError):self.validate(g)

    def test_budget_pin_cannot_drift(self):
        g=self.grant();g['resource_budget_sha256']='0'*64
        with self.assertRaises(RuntimeError):self.validate(g)

    def test_true_check_without_custody_rejected(self):
        g=self.grant();f=json.loads((self.root/'final.json').read_text());f['release_verified']=False
        g['central_check_final']=self.save('final.json',f)
        with self.assertRaisesRegex(RuntimeError,'capture failed'):self.validate(g)

    def test_full_failure_never_becomes_raw_zero(self):
        end=dict(mode=self.contract.MODE,acquisition_complete=True,fatal_error=None,
                 diagnostic_failures=[{'class':self.contract.CONTINUABLE[0]}],status='REENTRY_DIAGNOSTIC_FAILED')
        self.assertEqual(self.outer.runner_verdict(self.contract.MODE,1,end),
                         'REENTRY_DIAGNOSTIC_FAILED_AND_CLEANUP_VERIFIED_NOT_FULL_GATE')
        with self.assertRaises(RuntimeError):self.outer.runner_verdict(self.contract.MODE,0,end)

    def test_partial_capture_not_complete_diagnostic(self):
        with self.assertRaises(RuntimeError):
            self.outer.runner_verdict(self.contract.MODE,1,dict(mode=self.contract.MODE,acquisition_complete=False))

    def test_old_minmax_outcome_unchanged(self):
        self.assertEqual(self.outer.runner_verdict('statistic-minmax-pointer',0,
            {'status':'MINMAX_ZERO_DIFFERENCE_NOT_FULL_GATE'}),'MINMAX_ZERO_DIFFERENCE_AND_CLEANUP_VERIFIED_NOT_FULL_GATE')
        with self.assertRaises(RuntimeError):
            self.outer.runner_verdict('statistic-minmax-pointer',1,{'status':'MINMAX_ZERO_DIFFERENCE_NOT_FULL_GATE'})

    def test_server_routes_only_fixed_get_mapping(self):
        for path in ('/../../etc/passwd','/static/js/metric_heat.js','/blank?override=1','/upload'):
            self.assertEqual(self.server.response_for(path,b'fixed',123)[0],404)
        self.assertEqual(json.loads(self.server.response_for('/__metric_benchmark_health',b'fixed',123)[2])['pid'],123)
        self.assertEqual(self.server.response_for('/static/js/echarts.min.js',b'fixed',123)[2],b'fixed')

    def test_new_controller_environment_needs_no_old_sampler_root(self):
        manifest={'playwright':{'node_path':'/synthetic/existing-node'}}
        with patch.dict(os.environ,HEAT_MINMAX_SAMPLER_EVIDENCE='/old/forbidden'):
            env=self.runner.controller_environment(manifest,self.root,{'mode':self.contract.MODE},True)
        self.assertNotIn('HEAT_MINMAX_SAMPLER_EVIDENCE',env)
        self.assertEqual(env['NODE_PATH'],'/synthetic/existing-node')
        self.assertEqual(env['HEAT_POINTER_RUN'],str(self.root))

    def test_old_controller_environment_keeps_sampler_binding(self):
        env=self.runner.controller_environment({'playwright':{'node_path':'/synthetic/existing-node'}},
            self.root,{'sampler_root':'/old/approved'},False)
        self.assertEqual(env['HEAT_MINMAX_SAMPLER_EVIDENCE'],'/old/approved')

    def proc_fixture(self, pages=1):
        root=Path(tempfile.mkdtemp(prefix='mock-proc-',dir=self.root))
        def put(pid,ppid,start,rss):
            d=root/str(pid);d.mkdir(exist_ok=True)
            fields=['0']*22;fields[0]='S';fields[1]=str(ppid);fields[2]=str(pid);fields[19]=str(start);fields[21]=str(rss)
            (d/'stat').write_text(str(pid)+' (fixture) '+' '.join(fields))
            task=d/'task'/str(pid);task.mkdir(parents=True,exist_ok=True);(task/'children').write_text('')
        put(987654,os.getpid(),100,pages);put(os.getpid(),1,99,1)
        child=SimpleNamespace(pid=987654,poll=lambda:None)
        return root, child, {'987654':dict(pid=987654,ppid=os.getpid(),pgid=987654,startticks=100)}, put

    def test_local_rss_counts_own_roots_and_supervisor(self):
        root,child,ids,_=self.proc_fixture()
        sample=self.runner.sample_owned_resources([child],ids,[],proc_root=root,page_size=4096)
        self.assertEqual(sample['owned_rss_bytes'],8192)

    def test_local_pid_reuse_refuses_without_signal(self):
        root,child,ids,put=self.proc_fixture();put(child.pid,os.getpid(),101,1)
        with self.assertRaisesRegex(RuntimeError,'identity changed'):
            self.runner.sample_owned_resources([child],ids,[],proc_root=root,page_size=4096)

    def test_local_permission_failure_not_absence(self):
        root,child,ids,_=self.proc_fixture()
        with patch.object(Path,'read_text',side_effect=PermissionError(13,'fixture denied')):
            with self.assertRaises(PermissionError):self.runner.sample_owned_resources([child],ids,[],proc_root=root)

    def test_local_over_limit_refuses(self):
        root,child,ids,_=self.proc_fixture(768*1024**2//4096+1)
        with self.assertRaisesRegex(RuntimeError,'RSS exceeds'):
            self.runner.sample_owned_resources([child],ids,[],proc_root=root,page_size=4096)

    def test_local_unknown_child_parent_refuses(self):
        root,child,ids,put=self.proc_fixture();put(987655,4321,101,1)
        (root/str(child.pid)/'task'/str(child.pid)/'children').write_text('987655')
        with self.assertRaisesRegex(RuntimeError,'Unknown child ancestry'):
            self.runner.sample_owned_resources([child],ids,[],proc_root=root,page_size=4096)

    def mac_fixture(self,rss=100):
        row=dict(pid=123,uid=42,lstart='fixture',command='owned-chrome',rss_kib=rss)
        return {123:row},{123},{123:dict(identity=self.remote.identity(row),root='browser')}

    def test_mac_rss_limit_only_owned_and_no_hard_claim(self):
        rows,active,owned=self.mac_fixture()
        rows[999]=dict(pid=999,uid=42,lstart='other',command='ordinary-user-chrome',rss_kib=999999999)
        self.assertEqual(self.remote.reentry_resource_sample(rows,active,owned,self.root)['owned_chrome_rss_bytes'],102400)

    def test_mac_over_limit_requests_owned_stop(self):
        with self.assertRaises(self.remote.StopRequested):
            self.remote.reentry_resource_sample(*self.mac_fixture(2*1024**3//1024+1),self.root)

    def test_mac_unknown_identity_refuses(self):
        rows,active,owned=self.mac_fixture();rows[123]['lstart']='reused'
        with self.assertRaisesRegex(RuntimeError,'identity changed'):
            self.remote.reentry_resource_sample(rows,active,owned,self.root)

    def test_mac_log_symlink_refuses_without_reading_target(self):
        root=Path(tempfile.mkdtemp(prefix='mock-mac-',dir=self.root));(root/'chrome.log').symlink_to('/does-not-exist-sensitive')
        with self.assertRaisesRegex(RuntimeError,'symlink'):
            self.remote.reentry_resource_sample(*self.mac_fixture(),root)

    def empty_inputs(self):
        return dict(maintained_source_sha256={},project_source_sha256={},tool_sha256={},
                    package_metadata_sha256={},external_input_sha256={},project_directory_members={},
                    maintained_directory_members=sorted(str(p.relative_to(CODE)) for p in CODE.rglob('*')
                        if p.is_file() and '__pycache__' not in p.parts),path_entries={},package_versions={})

    def verify_fixture_inputs(self, inputs):
        return self.support.verify_inputs(inputs,{'files_sha256':{}},SimpleNamespace(remaining=lambda **kw:1))

    def test_absent_startup_search_directory_and_new_customization(self):
        root=Path(tempfile.mkdtemp(prefix='startup-',dir=self.root));missing=root/'not-created'
        inputs=self.empty_inputs();inputs['startup_site_members']=[dict(directory=str(missing),exists=False,names=[])]
        self.assertEqual(self.verify_fixture_inputs(inputs)['status'],'MATCH')
        missing.mkdir();(missing/'sitecustomize.py').write_text('# fixture only')
        with self.assertRaisesRegex(RuntimeError,'existence drift'):self.verify_fixture_inputs(inputs)

    def test_startup_package_name_is_also_observed(self):
        root=Path(tempfile.mkdtemp(prefix='startup-package-',dir=self.root));(root/'sitecustomize').mkdir()
        inputs=self.empty_inputs();inputs['startup_site_members']=[dict(directory=str(root),exists=True,names=['sitecustomize'])]
        self.assertEqual(self.verify_fixture_inputs(inputs)['status'],'MATCH')
        (root/'usercustomize').mkdir()
        with self.assertRaisesRegex(RuntimeError,'membership drift'):self.verify_fixture_inputs(inputs)

    def test_startup_archive_appearance_and_byte_drift_rejected(self):
        root=Path(tempfile.mkdtemp(prefix='startup-archive-',dir=self.root));archive=root/'python.zip'
        inputs=self.empty_inputs();inputs['startup_site_members']=[dict(directory=str(archive),exists=False,path_kind='absent',names=[])]
        self.verify_fixture_inputs(inputs)
        archive.write_bytes(b'not-imported')
        with self.assertRaisesRegex(RuntimeError,'existence/type drift'):self.verify_fixture_inputs(inputs)
        inputs['startup_site_members']=[dict(directory=str(archive),exists=True,path_kind='file',names=[],sha256=hashlib.sha256(archive.read_bytes()).hexdigest())]
        self.verify_fixture_inputs(inputs)
        archive.write_bytes(b'changed-not-imported')
        with self.assertRaisesRegex(RuntimeError,'archive drift'):self.verify_fixture_inputs(inputs)

    def test_node_same_name_shadow_appearance_rejected(self):
        root=Path(tempfile.mkdtemp(prefix='node-shadow-',dir=self.root));candidate=root/'playwright.js'
        inputs=self.empty_inputs();inputs['node_resolution']={'checks':[{'candidates':{str(candidate):self.support.node_candidate_identity(candidate)}}]}
        self.verify_fixture_inputs(inputs)
        candidate.write_text('// never executed')
        with self.assertRaisesRegex(RuntimeError,'Node resolution candidate drift'):self.verify_fixture_inputs(inputs)

    def test_node_installed_directory_symlink_replacement_rejected(self):
        root=Path(tempfile.mkdtemp(prefix='node-alias-',dir=self.root));candidate=root/'playwright';candidate.mkdir()
        inputs=self.empty_inputs();inputs['node_resolution']={'checks':[{'candidates':{str(candidate):self.support.node_candidate_identity(candidate)}}]}
        self.verify_fixture_inputs(inputs)
        candidate.rmdir();(root/'other').mkdir();candidate.symlink_to(root/'other')
        with self.assertRaisesRegex(RuntimeError,'Node resolution candidate drift'):self.verify_fixture_inputs(inputs)

    def test_bytecode_new_directory_is_not_hidden_by_dash_B(self):
        root=Path(tempfile.mkdtemp(prefix='bytecode-',dir=self.root))
        inputs=self.empty_inputs();inputs['bytecode_directory_members']={str(root):self.support.bytecode_members(root,[])}
        self.assertEqual(self.verify_fixture_inputs(inputs)['status'],'MATCH')
        (root/'__pycache__').mkdir();(root/'__pycache__/fixture.pyc').write_bytes(b'not-imported')
        with self.assertRaisesRegex(RuntimeError,'bytecode membership drift'):self.verify_fixture_inputs(inputs)

    def test_environment_change_refused_without_selecting_environment(self):
        inputs=self.empty_inputs();inputs['environment_values']={'HEAT_TEST_ONLY_VALUE':'same'}
        with patch.dict(os.environ,HEAT_TEST_ONLY_VALUE='changed'),self.assertRaisesRegex(RuntimeError,'environment drift'):
            self.verify_fixture_inputs(inputs)

    def test_symlink_same_bytes_new_target_is_drift(self):
        root=Path(tempfile.mkdtemp(prefix='symlink-',dir=self.root))
        (root/'a').write_text('same');(root/'b').write_text('same');(root/'link').symlink_to(root/'a')
        inputs=self.empty_inputs();inputs['path_identities']={str(root/'link'):{'resolved':str(root/'a'),'symlink_target':str(root/'a')}}
        self.assertEqual(self.verify_fixture_inputs(inputs)['status'],'MATCH')
        (root/'link').unlink();(root/'link').symlink_to(root/'b')
        with self.assertRaisesRegex(RuntimeError,'path identity drift'):self.verify_fixture_inputs(inputs)

    def test_reentry_metadata_uses_controller_partition(self):
        self.grant()
        root=Path(tempfile.mkdtemp(prefix='partition-',dir=self.root));case=root/'case';browser=case/'browser'
        (browser/'evidence').mkdir(parents=True)
        (browser/'initial-left.json').write_bytes(b'123')
        (browser/'action-left-down.json').write_bytes(b'1234')
        (browser/'evidence/left-leave.json').write_bytes(b'12')
        (case/'server.log').write_bytes(b'1')
        self.assertEqual(self.support.evidence_usage(root,case),dict(sampler=2,controller=7,supervisor=1))

    def test_old_metadata_partition_stays_unchanged(self):
        self.save('SCENARIO.json', {'mode':'statistic-minmax-pointer'})
        root=Path(tempfile.mkdtemp(prefix='old-partition-',dir=self.root));case=root/'case';browser=case/'browser';browser.mkdir(parents=True)
        (browser/'initial-left.json').write_bytes(b'123')
        self.assertEqual(self.support.evidence_usage(root,case),dict(sampler=0,controller=0,supervisor=3))

    def test_run_root_cannot_be_inside_preserved_evidence(self):
        spec=importlib.util.spec_from_file_location('_reentry_prepare_fixture',CODE.parent/'heat_reentry_diagnostic/prepare.py')
        module=importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules,contract=self.contract):spec.loader.exec_module(module)
        base=self.root/'history'
        with self.assertRaises(RuntimeError):module.protect_history(self.root/'new-prep',base/'newrun',[base])
        module.protect_history(self.root/'new-prep',self.root,[base])


class ReentryWriterReaderTests(unittest.TestCase):
    """Real writer/reader wiring, with synthetic transport; no real DOM/pixels.

    Refusal cases alter an in-memory parsed metadata view after original file
    hashes have been checked. They never rewrite the retained writer originals.
    """
    @classmethod
    def setUpClass(cls):
        cls.writer = Path(os.environ['ARCHVISUAL_REENTRY_WRITER_FIXTURE']).resolve(strict=True)
        cls.case = cls.writer/'case'
        cls.env = patch.dict(os.environ, HEAT_MINMAX_PREPARATION=str(cls.writer/'preparation'))
        cls.env.start(); cls.addClassCleanup(cls.env.stop)
        import window_support, run_window
        cls.contract, cls.outer = window_support.reentry_contract(), run_window
        cls.manifest = json.loads((cls.writer/'preparation/manifest.json').read_text())
        cls.baseline = cls.contract.inspect_candidate(cls.manifest, cls.case, 1)
        cls.originals = {name: json.loads((cls.case/'browser'/name).read_text()) for name in
            ('result.json','side-left.json','action-left-down.json','action-left-up-browser-generates-click.json')}

    def reject_view(self, mutate, message):
        view = copy.deepcopy(self.originals)
        mutate(view)
        original_read = self.contract.read
        def read(path):
            path=Path(path)
            if path.parent == self.case/'browser' and path.name in view:
                return copy.deepcopy(view[path.name])
            return original_read(path)
        with patch.object(self.contract,'read',side_effect=read), self.assertRaisesRegex(RuntimeError,message):
            self.contract.inspect_candidate(self.manifest,self.case,1)

    def test_real_writer_reader_retains_raw_one_and_four_failures(self):
        self.assertEqual(self.baseline['rawrefs_verified'],20)
        self.assertTrue(self.baseline['acquisition_complete'])
        self.assertEqual(len(self.baseline['diagnostic_failures']),4)
        self.assertEqual(self.outer.runner_verdict(self.contract.MODE,1,self.baseline),
            'REENTRY_DIAGNOSTIC_FAILED_AND_CLEANUP_VERIFIED_NOT_FULL_GATE')
        with self.assertRaises(RuntimeError):self.outer.runner_verdict(self.contract.MODE,0,self.baseline)

    def test_missing_native_events_refused(self):
        def mutate(view):
            for snap in (view['side-left.json']['final'],view['action-left-up-browser-generates-click.json']):
                snap['events']=[e for e in snap['events'] if e['channel']!='dom']
                for i,e in enumerate(snap['events']):e['index']=i
        self.reject_view(mutate,'DOM|native|Native')

    def test_distinct_instance_oid_cannot_alias(self):
        def mutate(view):
            for snap in (view['side-left.json']['final'],view['action-left-up-browser-generates-click.json']):
                snap['state']['chartOid']=snap['state']['zrOid']
        self.reject_view(mutate,'Distinct positive chart/ZRender/element/indicator identities required')

    def test_up_original_cannot_differ_from_final(self):
        def mutate(view):view['action-left-up-browser-generates-click.json']['state']['downPoint']=[1288,61]
        self.reject_view(mutate,'retained up/click snapshot')

    def test_cumulative_event_prefix_cannot_be_rewritten(self):
        def mutate(view):
            events=view['action-left-down.json']['events'];events.pop(0)
            for i,e in enumerate(events):e['index']=i
        self.reject_view(mutate,'Cumulative event history changed')

    def test_click_record_must_match_native_and_echarts(self):
        def mutate(view):
            for snap in (view['side-left.json']['final'],view['action-left-up-browser-generates-click.json']):
                snap['clicks'][0]['native']['offsetX']=12345
        self.reject_view(mutate,'ECharts click')

    def test_extra_mouse_action_refused(self):
        def mutate(view):view['side-left.json']['actions'][1]['action']['command']='mouse.click'
        self.reject_view(mutate,'Exact six real mouse commands required')

    def test_retained_neutral_failure_cannot_be_removed(self):
        def mutate(view):view['result.json']['diagnostic_failures']=[f for f in view['result.json']['diagnostic_failures']
            if not(f['side']=='left' and f['class']==self.contract.CONTINUABLE[0])]
        self.reject_view(mutate,'lost a known behavior failure')

    def test_original_neutral_first_exception_cannot_be_removed(self):
        def mutate(view):view['result.json']['pair_neutral']['error']=None
        self.reject_view(mutate,'first exception lost')

    def test_reader_deadline_refusal_propagates(self):
        def expired():raise TimeoutError('OFFLINE_READER_EXPIRED')
        with self.assertRaisesRegex(TimeoutError,'OFFLINE_READER_EXPIRED'):
            self.contract.inspect_candidate(self.manifest,self.case,1,check=expired)


if __name__ == '__main__':
    unittest.main(verbosity=2)
