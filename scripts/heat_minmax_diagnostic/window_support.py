"""Private single-case deadline, admission and read-only verification helpers."""
import datetime
import hashlib
import importlib.metadata
import importlib.util
import json
import math
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import time
import traceback

from diagnostic_paths import CODE, REPO, preparation
from resource_admission import validate_resources
HERE = preparation()
POST_RESERVE = 20.0
EVIDENCE_CAPS = {'sampler': 80*1024*1024, 'controller': 32*1024*1024, 'supervisor': 16*1024*1024}
TOTAL_EVIDENCE_BYTES = 128*1024*1024
REENTRY_MODE = 'statistic-same-max-reentry-diagnostic'

def reentry_contract():
    """Fixed maintained sibling, never executable code from an output package."""
    name = '_archvisual_heat_reentry_contract'
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, CODE.parent/'heat_reentry_diagnostic/contract.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        sys.modules[name] = module
    return sys.modules[name]

def require(value, message):
    if not value:
        raise RuntimeError(message)

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def evidence_usage(root, case_root, check=lambda: None):
    """Partition all retained local bytes; no deletion or streaming-log throttle."""
    root,case_root=Path(root),Path(case_root)
    reentry = json.loads((HERE/'SCENARIO.json').read_text()).get('mode') == REENTRY_MODE
    metadata = {f'{prefix}-{side}.json' for prefix in ('initial','side') for side in ('left','right')}
    metadata |= {f'judgment-{side}-{stage}.json' for side in ('left','right')
                 for stage in ('first-entry','leave','same-max-reentry')}
    metadata |= {f'action-{side}-{stage}.json' for side in ('left','right')
                 for stage in ('down','up-browser-generates-click')}
    used=dict.fromkeys(EVIDENCE_CAPS,0)
    for p in root.rglob('*'):
        check()
        if not p.is_file(): continue
        if p.is_relative_to(case_root/'browser/evidence'):
            part='sampler'
        elif p in (case_root/'browser/initializer.json',case_root/'browser/result.json') or (
                reentry and p.parent == case_root/'browser' and p.name in metadata):
            part='controller'
        else:
            part='supervisor'
        used[part]+=p.stat().st_size
    return used

def check_evidence_budget(used, pending_supervisor_bytes=0):
    require(set(used)==set(EVIDENCE_CAPS) and all(type(n) is int and n>=0 for n in used.values()), 'Invalid evidence accounting')
    require(type(pending_supervisor_bytes) is int and pending_supervisor_bytes>=0, 'Invalid final receipt size')
    effective=dict(used,supervisor=used['supervisor']+pending_supervisor_bytes)
    for part,cap in EVIDENCE_CAPS.items():
        require(effective[part]<=cap,'Evidence partition exceeded: '+part)
    require(sum(effective.values())<=TOTAL_EVIDENCE_BYTES,'Unified output budget exceeded')
    return {part:EVIDENCE_CAPS[part]-effective[part] for part in EVIDENCE_CAPS}

def prepare_window_receipt_budget(used, receipt, postcheck_reserve):
    """Keep complete FAIL facts if they fit; never invent a successful reserve."""
    size=lambda: len((json.dumps(receipt,indent=2)+'\n').encode())
    try:
        check_evidence_budget(used,size()+postcheck_reserve)
        return True
    except RuntimeError as error:
        receipt['status']='FAIL'
        receipt['cleanup_errors'].append('Evidence/final-receipt reserve rejected: '+str(error))
        receipt['postcheck_evidence_reserve_available']=False
        # Failure facts may be saved only if this complete receipt passes the
        # unchanged actual-byte caps. Otherwise the outer sees missing/unverified.
        check_evidence_budget(used,size())
        return False

class Window:
    def __init__(self, started, deadline, clock=time.monotonic):
        now = clock()
        require(all(type(x) in (int, float) and math.isfinite(x) for x in (started, deadline)), 'Nonfinite window')
        require(started <= now < deadline <= started + 299, 'Invalid/expired absolute window')
        self.started, self.deadline, self.clock = started, deadline, clock

    @property
    def runner_deadline(self):
        return self.deadline - POST_RESERVE

    def remaining(self, limit=None, reserve=0):
        now = self.clock()
        require(type(now) in (int, float) and math.isfinite(now), 'Nonfinite runtime clock')
        require(type(reserve) in (int, float) and math.isfinite(reserve) and reserve >= 0, 'Invalid reserve')
        require(limit is None or (type(limit) in (int, float) and math.isfinite(limit) and limit > 0), 'Invalid limit')
        left = self.deadline - now - reserve
        require(left > 0, 'Unified deadline/reserve exhausted')
        return left if limit is None else min(limit, left)

    def require_runner_start(self):
        require(self.runner_deadline - self.clock() >= 90 + 75, 'Insufficient body/cleanup/postcheck budget')

def epoch(value):
    require(isinstance(value, str), 'Missing UTC bound')
    parsed = datetime.datetime.fromisoformat(value.replace('Z', '+00:00'))
    require(parsed.tzinfo is not None, 'UTC bound must be timezone-aware')
    return parsed.timestamp()

def validate_grant(grant, bundle_path, started, wall_started, clock=time.monotonic):
    mode = grant.get('mode')
    schemas = {'statistic-minmax-pointer': 'archvisual.heat-minmax-grant.v1',
               REENTRY_MODE: 'archvisual.heat-reentry-grant.v1'}
    require(mode in schemas and grant.get('schema') == schemas[mode]
            and grant.get('authorized') is True, 'No fresh execution grant')
    require(grant.get('target') == 'gene@192.168.31.239', 'Wrong Mac target')
    require(grant.get('local_host') == socket.gethostname(), 'Wrong Linux host')
    require(grant.get('attempts') == 1
            and grant.get('pixel_tolerance') == 0, 'Wrong diagnostic contract')
    require(grant.get('probe_order') == 'before-backend-then-before-chrome', 'Wrong probe order')
    require(grant.get('bundle_sha256') == sha(bundle_path), 'Grant package mismatch')
    require(isinstance(grant.get('window_id'), str) and grant['window_id']
            and isinstance(grant.get('owner'), str) and grant['owner'], 'Missing grant owner/window')
    scenario = json.loads((HERE/'SCENARIO.json').read_text())
    require(scenario.get('mode', 'statistic-minmax-pointer') == mode, 'Scenario mode mismatch')
    if mode == REENTRY_MODE:
        reentry_contract().validate_scenario(grant, scenario)
        require(grant.get('resource_budget_sha256') == sha(HERE/'RESOURCE_BUDGET.json'), 'Resource budget grant mismatch')
        cpus = grant.get('linux_cpu_ids')
        require(isinstance(cpus, list) and len(cpus) == 1 and type(cpus[0]) is int
                and cpus[0] in os.sched_getaffinity(0), 'One admitted available Linux CPU required')
    require(scenario.get('viewport_approved') is True and scenario.get('viewport') == {'width':1500,'height':900}
            and scenario.get('original_chart_size') == [1316,848] and scenario.get('max_canvas_pixels') == 1115968,
            'Original scene resource contract mismatch')
    require(grant.get('scenario_sha256') == sha(HERE/'SCENARIO.json'), 'Scenario grant mismatch')
    require(grant.get('evidence_budget_bytes') == scenario.get('total_output_budget_bytes') == TOTAL_EVIDENCE_BYTES
            and scenario.get('sampler_budget_bytes') == EVIDENCE_CAPS['sampler']
            and scenario.get('controller_failure_reserve_bytes') == EVIDENCE_CAPS['controller']
            and scenario.get('supervisor_reserve_bytes') == EVIDENCE_CAPS['supervisor']
            and scenario.get('max_raw_bytes') == 24*1024*1024, 'Central 128MiB allocation mismatch')
    begin, end = epoch(grant.get('not_before_utc')), epoch(grant.get('not_after_utc'))
    require(0 < end - begin <= 299 and begin <= wall_started < end, 'Grant not current or longer than 299 seconds')
    require(grant.get('resource_admission_confirmed') is True, 'Missing current resource coordination')
    output = Path(grant.get('output', ''))
    require(output.is_absolute() and output.parent == Path(json.loads((HERE/'EXECUTION.json').read_text())['output_root'])
            and output.name.startswith('heat_reentry_run_' if mode == REENTRY_MODE else 'heat_minmax_run_')
            and output.resolve() == output and not output.exists(), 'Output must be new and canonical')
    evidence = {key:grant.get(key,{}) for key in ('central_check','central_check_final','central_admission','input_stability')}
    originals={}
    require(len({v.get('path') for v in evidence.values() if isinstance(v,dict)})==4,'Distinct central originals required')
    for key,item in evidence.items():
        require(isinstance(item, dict) and Path(item.get('path', '')).is_file()
                and sha(item['path']) == item.get('sha256'), 'Central/stability receipt pin mismatch')
        originals[key]=json.loads(Path(item['path']).read_text())
    check,final=originals['central_check'],originals['central_check_final']
    # The adopted combined result covers the production domain and old registry.
    # ELIGIBLE is NOT execution authority; the separately signed exact admission is required below.
    require(check.get('blocking')==[] and check.get('production_adopted') is True
            and check.get('not_a_grant') is True
            and (check.get('eligible_to_preregister') is True or check.get('allowed') is True)
            and isinstance(check.get('domain_head'),dict)
            and len(check['domain_head'].get('sha256',''))==64
            and len(check.get('registry_state_digest',''))==64,'Central joint check rejected/incomplete')
    require(final.get('raw_exit')==0 and final.get('timed_out') is False
            and final.get('release_verified') is True and final.get('remaining_group')==[]
            and final.get('scan_errors')==[] and final.get('outer_errors')==[]
            and not final.get('identity_error')
            and final.get('output_hashes',{}).get('stdout.raw')==evidence['central_check']['sha256'],
            'Central capture failed or stdout not bound')
    require(epoch(grant.get('preflight_not_before_utc')) <= epoch(check.get('checked_utc')) <= wall_started,
            'Central check outside newly declared preflight interval')
    admission=originals['central_admission']; stability=originals['input_stability']
    for data in (admission,stability):
        require(data.get('window_id')==grant['window_id'] and data.get('bundle_sha256')==grant['bundle_sha256'],
                'Receipt belongs to another window/package')
    require(admission.get('schema')=='archvisual.heat-admission.v1'
            and admission.get('authorized') is True and admission.get('scope')=='heat-diagnostic-non-native'
            and admission.get('local_host')==grant['local_host'] and admission.get('target')==grant['target']
            and admission.get('output')==str(output)
            and admission.get('central_check')==evidence['central_check']
            and admission.get('central_check_final')==evidence['central_check_final']
            and admission.get('input_stability')==evidence['input_stability'], 'Missing exact central execution admission')
    validate_resources(json.loads((HERE/'EXECUTION.json').read_text()), admission, grant)
    require(stability.get('schema')=='archvisual.heat-input-stability.v1'
            and stability.get('stable') is True
            and stability.get('inputs_sha256')==sha(HERE/'inputs.json')
            and epoch(stability.get('valid_from_utc'))<=wall_started
            and epoch(stability.get('valid_until_utc'))>=end,'Input stability does not cover new window')
    window = Window(started, min(started + 299, started + end - wall_started), clock)
    window.mode = mode
    window.grant = grant
    window.reentry_cpu_ids = grant.get('linux_cpu_ids') if mode == REENTRY_MODE else None
    return window, output

def recursive_members(directory, excluded_top_directories=None):
    """Inventory entries without following directory symlinks or bytecode caches."""
    base = Path(directory)
    result = dict(files=[], directories=[], symlinks={})
    excluded = set(excluded_top_directories or [])
    for root, directories, files in os.walk(base, followlinks=False):
        directories[:] = sorted(n for n in directories if n != '__pycache__'
                                and not (Path(root) == base and n in excluded))
        for kind, names in (('directories', directories), ('files', sorted(files))):
            for name in names:
                p = Path(root)/name
                rel = str(p.relative_to(base))
                result[kind].append(rel)
                if p.is_symlink(): result['symlinks'][rel] = os.readlink(p)
    result['files'].sort(); result['directories'].sort()
    if excluded_top_directories is not None:
        result['excluded_top_directories'] = list(excluded_top_directories)
    return result


def bytecode_members(directory, excluded_top_directories):
    """-B disables writes, not reads; pin existing and newly appearing caches."""
    base = Path(directory)
    result = dict(files=[], directories=[], excluded_top_directories=list(excluded_top_directories))
    for root, dirs, names in os.walk(base, followlinks=False):
        if Path(root) == base:
            dirs[:] = [d for d in dirs if d not in excluded_top_directories]
        for name in dirs + names:
            p = Path(root)/name; rel = p.relative_to(base)
            if '__pycache__' not in rel.parts: continue
            require(not p.is_symlink(), 'Unknown bytecode symlink: '+str(p))
            if p.is_dir(): result['directories'].append(str(rel))
            elif p.is_file(): result['files'].append(str(rel))
            else: raise RuntimeError('Unknown bytecode member: '+str(p))
    result['files'].sort(); result['directories'].sort()
    return result


def node_candidate_identity(path):
    path = Path(path)
    if path.is_symlink():
        kind = 'symlink-directory' if path.is_dir() else 'symlink-file' if path.is_file() else 'dangling-symlink'
    else:
        kind = 'directory' if path.is_dir() else 'file' if path.is_file() else 'other' if path.exists() else 'absent'
    return dict(kind=kind, resolved=str(path.resolve()),
                symlink_target=os.readlink(path) if path.is_symlink() else None)


def verify_inputs(inputs, bundle, window):
    checked = []
    mappings = [inputs['maintained_source_sha256'], inputs['project_source_sha256'], inputs['tool_sha256'], inputs['package_metadata_sha256'], inputs['external_input_sha256'],
                {str(HERE/p):h for p,h in bundle['files_sha256'].items()}]
    for values in mappings:
        for path, expected in values.items():
            window.remaining(reserve=1)
            require(sha(path) == expected, 'Input drift: ' + path)
            checked.append(path)
    for directory, names in inputs['project_directory_members'].items():
        window.remaining(reserve=1)
        require(sorted(p.name for p in Path(directory).iterdir() if p.name != '__pycache__') == names,
                'Project membership drift: ' + directory)
    for directory, names in inputs.get('external_directory_members', {}).items():
        window.remaining(reserve=1)
        require(sorted(str(p.relative_to(directory)) for p in Path(directory).rglob('*') if p.is_file()) == names, 'External bundle membership drift: '+directory)
    require(sorted(str(p.relative_to(CODE)) for p in CODE.rglob('*')
                   if p.is_file() and '__pycache__' not in p.parts) == inputs['maintained_directory_members'],
            'Maintained diagnostic membership drift')
    for name, expected in inputs['path_entries'].items():
        require(shutil.which(name) == expected, 'PATH entry drift: ' + name)
    for name, expected in inputs['package_versions'].items():
        require(importlib.metadata.version(name) == expected, 'Installed version drift: ' + name)
    for name, expected in inputs.get('environment_values', {}).items():
        require(os.environ.get(name) == expected, 'Startup environment drift: '+name)
    for name, expected in inputs.get('path_identities', {}).items():
        p = Path(name)
        actual = dict(resolved=str(p.resolve(strict=True)),
                      symlink_target=os.readlink(p) if p.is_symlink() else None)
        require(actual == expected, 'Input path identity drift: '+name)
    for name, expected in inputs.get('recursive_directory_members', {}).items():
        window.remaining(reserve=1)
        require(recursive_members(name, expected.get('excluded_top_directories')) == expected,
                'Recursive input membership drift: '+name)
    for name, expected in inputs.get('bytecode_directory_members', {}).items():
        window.remaining(reserve=1)
        require(bytecode_members(name, expected['excluded_top_directories']) == expected,
                'Python readable bytecode membership drift: '+name)
    for search in inputs.get('node_resolution', {}).get('checks', []):
        for name, expected in search['candidates'].items():
            window.remaining(reserve=1)
            require(node_candidate_identity(name) == expected, 'Node resolution candidate drift: '+name)
    for item in inputs.get('startup_site_members', []):
        directory = Path(item['directory'])
        if 'path_kind' in item:
            kind = ('directory' if directory.is_dir() else 'file' if directory.is_file()
                    else 'absent' if not directory.exists() and not directory.is_symlink() else 'other')
            require(kind == item['path_kind'] and directory.exists() == item['exists'],
                    'Python startup search path existence/type drift')
            if kind == 'file':
                require(sha(directory) == item['sha256'], 'Python startup search archive drift')
        else:
            require(directory.is_dir() == item.get('exists', True), 'Python startup search directory existence drift')
        names = (sorted(p.name for p in directory.iterdir()
                        if p.suffix == '.pth' or p.name in ('sitecustomize.py','usercustomize.py','sitecustomize','usercustomize'))
                 if directory.is_dir() else [])
        require(names == item['names'], 'Python startup declaration membership drift')
    if 'python_identity' in inputs:
        require(inputs['python_identity'] == dict(executable=sys.executable, version=sys.version,
                prefix=sys.prefix, base_prefix=sys.base_prefix), 'Independent PATH Python identity drift')
    window.remaining(reserve=1)
    return dict(status='MATCH', file_checks=len(checked), directory_checks=len(inputs['project_directory_members']))

def check_local_pids(end):
    expected = end.get('local_start_identities', {})
    codes = end.get('local_exit_codes', {})
    pids = end.get('registered_local_pids', [])
    require(bool(pids) and all(type(p) is int and p>0 for p in pids),'Missing/invalid registered local PID set')
    require(set(expected) == set(map(str,pids)) and set(codes) == set(map(str,pids)), 'Incomplete local PID identity/exit set')
    rows=[]
    for pid in pids:
        require(type(codes[str(pid)]) is int, 'Local child not reaped')
        # PermissionError is propagated, never interpreted as absence.
        try:
            raw=Path('/proc',str(pid),'stat').read_text()
        except FileNotFoundError:
            rows.append(dict(pid=pid, status='ABSENT_AFTER_REGISTERED_EXIT', saved=expected[str(pid)]))
        else:
            raise RuntimeError('Local PID still present or reused: '+str(pid))
        try: os.killpg(pid,0)
        except ProcessLookupError: pass
        else: raise RuntimeError('Owned process group remains: '+str(pid))
    for saved in end.get('owned_descendant_identities', {}).values():
        try: Path('/proc',str(saved['pid']),'stat').read_text()
        except FileNotFoundError: rows.append(dict(pid=saved['pid'],status='ABSENT_AFTER_GROUP_EXIT',saved=saved))
        else: raise RuntimeError('Observed descendant PID present or reused: '+str(saved['pid']))
    return rows

def check_local_ports():
    observed=[]
    for path in ('/proc/net/tcp','/proc/net/tcp6'):
        for line in Path(path).read_text().splitlines()[1:]:
            fields=line.split()
            if fields[3]=='0A' and int(fields[1].split(':')[1],16) in (18180,19229):
                observed.append(dict(path=path,address=fields[1]))
    require(not observed, 'A diagnostic TCP port remains occupied: '+repr(observed))
    return dict(ports=[18180,19229], listening=False)

class ReadOnlyCommands:
    """Only the postcheck SSH child; never signals remote/user processes."""
    def __init__(self, window, receipt):
        self.window, self.receipt, self.active = window, receipt, []

    def run(self, argv, data):
        timeout=self.window.remaining(12,reserve=4)
        child=None
        record={'argv':argv,'status':'STARTING'}
        holder=[None,None]
        self.active.append(holder)  # Registration precedes spawn; local reference is also kept below.
        try:
            child=subprocess.Popen(argv,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,start_new_session=True)
            holder[0]=child
            record.update(pid=child.pid,status='STARTED')
            self.receipt.setdefault('readonly_commands',[]).append(record)
            holder[1]=os.pidfd_open(child.pid)
            stdout,stderr=child.communicate(data,timeout=timeout)
            record.update(returncode=child.returncode,status='EXITED',stdout=stdout.decode(errors='replace'),stderr=stderr.decode(errors='replace'))
            require(child.returncode==0,'Remote postcheck command failed')
            return stdout
        except BaseException as error:
            record.update(status='FAIL',error=repr(error),traceback=traceback.format_exc())
            if isinstance(error,subprocess.TimeoutExpired):
                record['partial_stdout']=(error.output or b'').decode(errors='replace')
                record['partial_stderr']=(error.stderr or b'').decode(errors='replace')
            raise
        finally:
            try:
                if child is not None and child.poll() is None:
                    # This exact unreaped Popen was created here. No group/name search.
                    if holder[1] is not None: signal.pidfd_send_signal(holder[1],signal.SIGKILL)
                    else: child.kill()
                    child.wait(timeout=self.window.remaining(2,reserve=1))
                record['exit_confirmed']=child is None or child.poll() is not None
            except BaseException as error:
                record.update(status='FAIL',cleanup_error=repr(error),cleanup_traceback=traceback.format_exc())
                raise
            finally:
                if child is None or child.poll() is not None:
                    if holder[1] is not None: os.close(holder[1])
                    self.active.remove(holder)

    def finish(self):
        for holder in list(self.active):
            child,descriptor=holder
            if child is not None and child.poll() is None:
                if descriptor is not None: signal.pidfd_send_signal(descriptor,signal.SIGKILL)
                else: child.kill()
                child.wait(timeout=self.window.remaining(2,reserve=1))
            if descriptor is not None: os.close(descriptor)
            self.active.remove(holder)

    def hard_expiry(self):
        # Last-resort direct-owned-child handling; caller always exits124/UNVERIFIED.
        for child, descriptor in self.active:
            if child is not None and child.poll() is None:
                try:
                    if descriptor is not None: signal.pidfd_send_signal(descriptor,signal.SIGKILL)
                    else: child.kill()
                except OSError: pass
