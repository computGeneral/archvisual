#!/usr/bin/env python3
"""Seal the fixed same-max browser diagnostic without running any service.

Manual and automated callers use this same command and the same launch.sh.
Every output must be new. This command never grants a browser window, installs
packages, imports the parent environment, starts SSH or imports product code.
"""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import site
import socket
import struct
import sys
import sysconfig

from contract import BUDGET, BUNDLE_SHA256, CONTINUABLE, MODE, SCHEMA, require, sha

CODE = Path(__file__).resolve().parent
REPO = CODE.parents[1]
SUPPORT = CODE.parent/'heat_minmax_diagnostic'
PROPOSAL = REPO.parent/'__output__/arch_heat_browser_reentry_proposal_gvaPwC'
PROPOSAL_SHA = '6d0c8f249de863a1c88dcb71b194de76c69a3de353c9bb46881573995bf6f0b2'
POLICY = {'python': 'caller-path', 'parent_python_lease': False,
          'resource_owner': 'central', 'release_lock': 'unchanged-release-only'}
ENV_NAMES = ('PATH', 'PYTHONPATH', 'PYTHONHOME', 'NODE_OPTIONS', 'NODE_PATH', 'LD_LIBRARY_PATH', 'LD_PRELOAD')
HOOK = Path('/home/liyijun04/computgeneral.com/cgi.computgeneral.com/__install__/bin/lan-dns-override.cjs')
HOOK_SHA = '662f64f8f68689e3ada2e8f62caaa1c7668d9765891e03a8c7ea85e97e4bd759'
NEW_FILES = {'prepare.py', 'contract.py', 'static_server.py', 'controller.cjs', 'page_fixture.cjs', 'test_contract.cjs'}


def read(path):
    return json.loads(Path(path).read_bytes())


def save(root, name, value):
    with (root/name).open('x') as stream:
        json.dump(value, stream, indent=2, allow_nan=False)
        stream.write('\n')


def membership(root):
    """Base inventory excludes caches, which are pinned separately under -B."""
    root = Path(root)
    files, directories, links = [], [], {}
    for directory, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d != '__pycache__')
        for name in dirs + sorted(names):
            path = Path(directory)/name
            rel = str(path.relative_to(root))
            if path.is_symlink():
                links[rel] = os.readlink(path)
            if path.is_dir():
                directories.append(rel)
            elif path.is_file():
                files.append(rel)
            else:
                raise RuntimeError('Unknown/dangling provider member: '+str(path))
    return {'files': sorted(files), 'directories': sorted(directories), 'symlinks': links}


def bytecode_membership(root, excluded=()):
    """Existing caches are inputs: -B prevents writes, not reads of .pyc files."""
    root = Path(root)
    directories, files = [], []
    for directory, dirs, names in os.walk(root, followlinks=False):
        relative = Path(directory).relative_to(root)
        if relative == Path('.'):
            dirs[:] = [name for name in dirs if name not in excluded]
        for name in dirs:
            path = Path(directory)/name
            rel = path.relative_to(root)
            if '__pycache__' in rel.parts:
                require(not path.is_symlink(), 'Bytecode directory symlink is not approved')
                directories.append(str(rel))
        if '__pycache__' in relative.parts:
            for name in names:
                path = Path(directory)/name
                require(path.is_file() and not path.is_symlink(), 'Unknown bytecode cache member')
                files.append(str(path.relative_to(root)))
    return {'files': sorted(files), 'directories': sorted(directories), 'excluded_top_directories': list(excluded)}


def path_kind(path):
    path = Path(path)
    if path.is_symlink():
        kind = 'symlink-directory' if path.is_dir() else 'symlink-file' if path.is_file() else 'dangling-symlink'
    else:
        kind = 'directory' if path.is_dir() else 'file' if path.is_file() else 'other' if path.exists() else 'absent'
    return {'kind': kind, 'resolved': str(path.resolve()),
            'symlink_target': os.readlink(path) if path.is_symlink() else None}


def node_resolution(node_modules):
    """Pin only relevant package candidates, not unrelated node_modules trees.

    CommonJS searches caller ancestors before NODE_PATH. Package installation
    bytes alone therefore do not exclude a same-version shadow implementation.
    No Node process or JavaScript package is loaded to compute this witness.
    """
    node_modules = Path(node_modules)
    expected = {name: node_modules/name for name in ('playwright', 'playwright-core')}
    for package in expected.values():
        require(package.is_dir() and package.resolve() == package, 'Physical installed package directory required')
    callers = {CODE, SUPPORT}
    # Include every installed JS directory: inner requires have their own
    # ancestor search order, not only the public index.js caller directory.
    for package in expected.values():
        callers.update(p.parent for p in package.rglob('*') if p.is_file() and p.suffix in ('.js', '.cjs', '.mjs'))
    checks = {}
    for caller in sorted(callers):
        search = [p/'node_modules' for p in (caller, *caller.parents) if p.name != 'node_modules']
        if node_modules not in search:
            search.append(node_modules)
        for name, approved in expected.items():
            found = False
            for directory in search:
                candidates = [directory/(name+suffix) for suffix in ('.js', '.json', '.node', '')]
                witness = {str(p): path_kind(p) for p in candidates}
                for p in candidates:
                    if p == approved:
                        require(witness[str(p)]['kind'] == 'directory', 'Approved Node directory changed kind')
                    else:
                        require(witness[str(p)]['kind'] == 'absent', 'Node resolution shadow: '+str(p))
                checks[str(directory)+'|'+name] = {'package': name, 'search_directory': str(directory), 'candidates': witness}
                if approved in candidates:
                    found = True
                    break
            require(found, 'Approved Node dependency not reachable from caller')
    return {'install_root': str(node_modules), 'expected': {name: str(p) for name, p in expected.items()},
            'checks': [checks[k] for k in sorted(checks)]}


def elf_needed(path):
    """Read trusted tool ELF metadata; no ldd execution or loader invocation."""
    blob = Path(path).read_bytes()
    if blob[:4] != b'\x7fELF':
        return []
    require(blob[4:6] == b'\x02\x01', 'Only observed ELF64 little-endian tools supported')
    phoff = struct.unpack_from('<Q', blob, 32)[0]
    phentsize, phnum = struct.unpack_from('<HH', blob, 54)
    loads, dynamic = [], None
    for index in range(phnum):
        item = struct.unpack_from('<IIQQQQQQ', blob, phoff+index*phentsize)
        if item[0] == 1:
            loads.append(item)
        if item[0] == 2:
            dynamic = item
    if dynamic is None:
        return []
    entries = []
    for offset in range(dynamic[2], dynamic[2]+dynamic[5], 16):
        tag, value = struct.unpack_from('<qQ', blob, offset)
        if tag == 0:
            break
        entries.append((tag, value))
    straddr = next((v for t, v in entries if t == 5), None)
    require(straddr is not None, 'ELF dynamic string table missing')
    segment = next((p for p in loads if p[3] <= straddr < p[3]+p[5]), None)
    require(segment is not None, 'Unmapped ELF dynamic string table')
    base = segment[2]+straddr-segment[3]
    def string(offset):
        end = blob.index(b'\0', base+offset)
        return blob[base+offset:end].decode()
    needed = [string(v) for t, v in entries if t == 1]
    rpaths = [string(v) for t, v in entries if t in (15, 29)]
    require(not rpaths, 'Unreviewed tool ELF RPATH/RUNPATH: '+str(path))
    return needed


def provider_closure(tools, external, path_identities):
    directories = [Path('/lib/x86_64-linux-gnu'), Path('/usr/lib/x86_64-linux-gnu'), Path('/lib64')]
    pending = [Path(p) for p in tools]
    visited = set()
    while pending:
        path = pending.pop()
        if path in visited:
            continue
        visited.add(path)
        path_identities[str(path)] = {'resolved': str(path.resolve()),
                                     'symlink_target': os.readlink(path) if path.is_symlink() else None}
        external[str(path)] = sha(path)
        for needed in elf_needed(path):
            require('/' not in needed, 'Absolute/relative ELF dependency not supported')
            matches = [p/needed for p in directories if (p/needed).is_file()]
            require(matches, 'Unresolved tool ELF provider: '+needed)
            require(len({p.resolve() for p in matches}) == 1, 'Ambiguous ELF provider: '+needed)
            pending.append(matches[0])
    for file in ('/etc/ld.so.cache', '/lib64/ld-linux-x86-64.so.2'):
        require(Path(file).is_file(), 'Missing loader metadata: '+file)
        external[file] = sha(file)


def output_path(path):
    require(path.is_absolute() and path.resolve() == path, 'Physical absolute output path required')
    require(not REPO.is_relative_to(path) and
            (not path.is_relative_to(REPO) or path.is_relative_to(REPO/'__output__')), 'Output overlaps source')


def protect_history(out, run_root, historical_roots):
    """Allow the shared output parent, never a preserved evidence subtree."""
    for history in map(Path, historical_roots):
        require(not out.is_relative_to(history) and not history.is_relative_to(out),
                'Preparation overlaps historical evidence: '+str(history))
        require(not run_root.is_relative_to(history), 'Run root overlaps historical evidence: '+str(history))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--run-output-root', type=Path, required=True)
    parser.add_argument('--node-modules', type=Path, required=True,
                        help='Existing installation only; normally the already reviewed Playwright node_modules')
    args = parser.parse_args(argv)
    out, run_root = args.output, args.run_output_root
    for path in (out, run_root):
        output_path(path)
    require(not out.exists() and run_root.is_dir(), 'New preparation and existing run root required')
    require(not run_root.is_relative_to(out), 'Run root cannot be inside the sealed preparation')
    require(sha(PROPOSAL/'BUNDLE.json') == PROPOSAL_SHA, 'Approved proposal seal changed')
    proposal_bundle = read(PROPOSAL/'BUNDLE.json')
    require(proposal_bundle['schema'] == 'archvisual.browser-diagnostic-proposal.v1',
            'Unexpected approved proposal schema')
    for member in proposal_bundle['members']:
        path = PROPOSAL/member['path']
        require(path.parent == PROPOSAL and path.is_file() and
                path.stat().st_size == member['bytes'] and sha(path) == member['sha256'],
                'Proposal file changed: '+member['path'])
    require(set(membership(CODE)['files']) == NEW_FILES, 'Unexpected new diagnostic source membership')
    tools = {name: shutil.which(name) for name in ('python3', 'node', 'ssh', 'bash', 'timeout')}
    require(all(tools.values()) and os.path.abspath(tools['python3']) == os.path.abspath(sys.executable),
            'Use the independent current PATH python3, with existing tools')
    tool_paths = sorted(set(tools.values()) | {'/bin/bash', '/usr/bin/timeout'})
    require(not Path(sys.prefix).is_relative_to(REPO.parent/'.venv'), 'Parent workspace Python is not this diagnostic environment')
    environment = {key: os.environ.get(key) for key in ENV_NAMES}
    require(not environment['PYTHONPATH'] and not environment['PYTHONHOME'] and not environment['LD_PRELOAD']
            and not environment['LD_LIBRARY_PATH'], 'Unreviewed Python/ELF search override')
    require(environment['NODE_OPTIONS'] in (None, '', '--require="'+str(HOOK)+'"'), 'Unreviewed caller Node startup hook')
    require(environment['NODE_PATH'] in (None, '', str(args.node_modules)), 'Unreviewed caller Node search path')
    require(args.node_modules.is_absolute() and args.node_modules.resolve() == args.node_modules,
            'Physical existing Node dependency root required')
    maintained = {str(SUPPORT/name): sha(SUPPORT/name) for name in membership(SUPPORT)['files']}
    project = {str(CODE/name): sha(CODE/name) for name in sorted(NEW_FILES)}
    project.update({str(REPO/'AGENTS.md'): sha(REPO/'AGENTS.md'),
                    str(REPO/'dataviewer/static/js/echarts.min.js'): BUNDLE_SHA256})
    require(sha(REPO/'dataviewer/static/js/echarts.min.js') == BUNDLE_SHA256, 'Approved ECharts bundle changed')
    package_files, external, recursive, identities, bytecode = {}, {}, {}, {}, {}
    for name in ('playwright', 'playwright-core'):
        directory = args.node_modules/name
        require(directory.is_dir(), 'Installed Playwright dependency missing: '+str(directory))
        recursive[str(directory)] = membership(directory)
        for rel in recursive[str(directory)]['files']:
            package_files[str(directory/rel)] = sha(directory/rel)
        declaration = read(directory/'package.json')
        required = declaration.get('dependencies', {})
        require(set(required) <= {'playwright-core'}, 'Unreviewed Node runtime dependency')
    playwright = read(args.node_modules/'playwright/package.json')
    require(playwright['version'] == read(args.node_modules/'playwright-core/package.json')['version'], 'Playwright/core version split')
    node_witness = node_resolution(args.node_modules)
    stdlib = Path(sysconfig.get_path('stdlib'))
    # Stdlib only. The startup site declarations are recorded independently;
    # this new static server/controller do not import Django/numpy/pandas/tables.
    stdlib_members = membership(stdlib)
    excluded = ('site-packages/', 'dist-packages/')
    stdlib_members['files'] = [p for p in stdlib_members['files'] if not p.startswith(excluded)]
    stdlib_members['directories'] = [p for p in stdlib_members['directories'] if p not in ('site-packages', 'dist-packages') and not p.startswith(excluded)]
    stdlib_members['symlinks'] = {p: v for p, v in stdlib_members['symlinks'].items() if not p.startswith(excluded)}
    for name in stdlib_members['files']:
        external[str(stdlib/name)] = sha(stdlib/name)
    # This filtered tree has its explicit exclusions so the verifier uses the
    # identical membership contract rather than freezing unrelated site packages.
    stdlib_members['excluded_top_directories'] = ['site-packages', 'dist-packages']
    recursive[str(stdlib)] = stdlib_members
    for directory, excluded in ((stdlib, ('site-packages', 'dist-packages')), (CODE, ()), (SUPPORT, ())):
        bytecode[str(directory)] = bytecode_membership(directory, excluded)
        for name in bytecode[str(directory)]['files']:
            external[str(directory/name)] = sha(directory/name)
    startup = []
    search_dirs = site.getsitepackages()+[site.getusersitepackages()]+list(sys.path)+[str(SUPPORT), str(CODE), str(REPO)]
    for directory in sorted(set(str(Path(p or os.getcwd()).absolute()) for p in search_dirs)):
        path = Path(directory)
        if path.is_dir():
            names = sorted(p.name for p in path.iterdir() if p.suffix == '.pth' or p.name in ('sitecustomize.py', 'usercustomize.py', 'sitecustomize', 'usercustomize'))
            startup.append({'directory': str(path), 'exists': True, 'path_kind': 'directory', 'names': names})
            for name in names:
                require((path/name).is_file(), 'Unreviewed startup customization package: '+str(path/name))
                external[str(path/name)] = sha(path/name)
        elif path.is_file():
            startup.append({'directory': str(path), 'exists': True, 'path_kind': 'file', 'names': [], 'sha256': sha(path)})
            external[str(path)] = sha(path)
        else:
            require(not path.exists() and not path.is_symlink(), 'Unknown startup search path kind: '+str(path))
            startup.append({'directory': str(path), 'exists': False, 'path_kind': 'absent', 'names': []})
    # Any actual already-loaded startup module outside stdlib is also pinned.
    for module in tuple(sys.modules.values()):
        filename = getattr(module, '__file__', None)
        if filename:
            path = Path(filename).absolute()
            if path.is_file() and not path.is_relative_to(CODE):
                external[str(path)] = sha(path)
            cached = getattr(module, '__cached__', None)
            if cached and Path(cached).is_file():
                external[str(Path(cached).absolute())] = sha(cached)
    if environment['NODE_OPTIONS']:
        require(sha(HOOK) == HOOK_SHA, 'Known Node startup hook changed')
        external[str(HOOK)] = HOOK_SHA
    provider_closure(tool_paths + [str(stdlib/name) for name in stdlib_members['files'] if name.endswith('.so')], external, identities)
    # SSH configuration is read, never contacted or modified here. User private
    # keys are deliberately not opened or included in the preparation package.
    for path in (Path('/etc/ssh/ssh_config'), Path.home()/'.ssh/config', Path.home()/'.ssh/known_hosts'):
        if path.is_file():
            external[str(path)] = sha(path)
    recursive[str(CODE)] = membership(CODE)
    recursive[str(SUPPORT)] = membership(SUPPORT)
    for path in tool_paths:
        identities[path] = {'resolved': str(Path(path).resolve()), 'symlink_target': os.readlink(path) if Path(path).is_symlink() else None}
    for directory, members in recursive.items():
        for rel, target in members['symlinks'].items():
            path = Path(directory)/rel
            identities[str(path)] = {'resolved': str(path.resolve()), 'symlink_target': target}
    history = {
        'proposal': {'not_runtime_pass': True, 'files': {str(PROPOSAL/'BUNDLE.json'): PROPOSAL_SHA}},
        'offline': {'not_runtime_pass': True, 'files': {}},
        'formal_neutral_failure': {'not_runtime_pass': True, 'files': {}},
    }
    offline = REPO.parent/'__output__/arch_heat_reentry_offline_9pWqeK'
    formal = REPO.parent/'__output__/heat_minmax_run_20261114T074603-passive'
    for name in ('BUNDLE.json', 'run-02/RESULT.json', 'run-02/TRACE.json', 'INDEPENDENT_REVIEW.json'):
        history['offline']['files'][str(offline/name)] = sha(offline/name)
    require(sha(offline/'BUNDLE.json') == '45eb6b6bbe7f866ad81178ed84f841b4967e7bf4ed7e4955407956ac1f2b07f2', 'Offline seal drift')
    for name in ('UNIFIED_END.json', 'case/WINDOW_END.json', 'case/browser/result.json'):
        history['formal_neutral_failure']['files'][str(formal/name)] = sha(formal/name)
    for binding in history.values():
        external.update(binding['files'])
    protect_history(out, run_root, (PROPOSAL, offline, formal))
    inputs = {'maintained_source_sha256': maintained, 'project_source_sha256': project,
              'tool_sha256': {p: sha(p) for p in tool_paths}, 'package_metadata_sha256': package_files,
              'external_input_sha256': external, 'package_versions': {}, 'path_entries': tools,
              'project_directory_members': {str(CODE): sorted(p.name for p in CODE.iterdir() if p.name != '__pycache__')},
              'external_directory_members': {}, 'maintained_directory_members': membership(SUPPORT)['files'],
              'recursive_directory_members': recursive, 'path_identities': identities,
              'bytecode_directory_members': bytecode,
              'node_resolution': node_witness,
              'environment_values': environment, 'startup_site_members': startup,
              'python_identity': {'executable': sys.executable, 'version': sys.version,
                                  'prefix': sys.prefix, 'base_prefix': sys.base_prefix},
              'boundary': 'Independent PATH stdlib-only diagnostic; no parent Python declaration, environment lock or product framework admission.'}
    resource = read(PROPOSAL/'RESOURCE_BUDGET.json')
    resource['status'] = 'APPROVED_DIAGNOSTIC_LIMITS_NOT_RUNTIME_FACTS'
    resource['linux_affinity_guard_implemented'] = True
    for key, expected in BUDGET.items():
        require(resource.get(key) == expected, 'Approved resource budget changed: '+key)
    action = read(PROPOSAL/'ACTION_SCOPE.json')
    action['status'] = 'APPROVED_IMPLEMENTATION_NOT_BROWSER_AUTHORIZATION'
    out.mkdir(mode=0o700, parents=False, exist_ok=False)
    save(out, 'RESOURCE_BUDGET.json', resource)
    save(out, 'ACTION_SCOPE.json', action)
    scenario = {'mode': MODE, 'viewport_approved': True, 'viewport': {'width': 1500, 'height': 900},
                'width': 1316, 'height': 848, 'original_chart_size': [1316, 848], 'max_canvas_pixels': 1115968,
                'device_scale_factor': 1, 'cell_pixels': 16, 'pixel_tolerance': 0,
                'bundle_sha256': BUNDLE_SHA256, 'approved_continuation_classes': CONTINUABLE,
                'total_output_budget_bytes': BUDGET['linux_evidence_bytes'], 'evidence_budget_bytes': BUDGET['linux_evidence_bytes'],
                'sampler_budget_bytes': BUDGET['sampler_bytes'], 'controller_failure_reserve_bytes': BUDGET['controller_failure_reserve_bytes'],
                'supervisor_reserve_bytes': BUDGET['supervisor_reserve_bytes'], 'max_raw_bytes': BUDGET['single_raw_bytes'],
                'resource_budget': resource, 'resource_budget_sha256': sha(out/'RESOURCE_BUDGET.json'),
                'action_scope_sha256': sha(out/'ACTION_SCOPE.json')}
    save(out, 'SCENARIO.json', scenario)
    save(out, 'inputs.json', inputs)
    manifest = {'mode': MODE, 'source_root': str(REPO), 'not_general_reference': True,
                'formal_predicate_unchanged': True, 'sources': {'dataviewer/static/js/echarts.min.js': BUNDLE_SHA256},
                'wrappers': {str(Path(p).relative_to(SUPPORT)): h for p, h in maintained.items()},
                'reentry_sources': {p: h for p, h in project.items() if Path(p).is_relative_to(CODE)},
                'maintained_source_pins': dict(maintained, **{p: h for p, h in project.items() if Path(p).is_relative_to(CODE)}),
                'package_files': package_files, 'playwright': {'node_path': str(args.node_modules), 'version': playwright['version']},
                'preserved_evidence': history, 'scenario_sha256': sha(out/'SCENARIO.json'),
                'unified_inputs_sha256': sha(out/'inputs.json'), 'status': 'PREPARED_WAITING_FRESH_CENTRAL_GRANT'}
    save(out, 'manifest.json', manifest)
    save(out, 'EXECUTION.json', {'output_root': str(run_root), 'policy': POLICY, 'actual_python': sys.executable,
                               'actual_packages': {}, 'mode': MODE, 'entry': str(SUPPORT/'launch.sh')})
    empty_ref = {'path': None, 'sha256': None}
    grant = {'schema': SCHEMA, 'authorized': False, 'target': 'gene@192.168.31.239', 'local_host': socket.gethostname(),
             'mode': MODE, 'attempts': 1, 'pixel_tolerance': 0, 'probe_order': 'before-backend-then-before-chrome',
             'bundle_sha256': None, 'scenario_sha256': sha(out/'SCENARIO.json'), 'resource_budget_sha256': sha(out/'RESOURCE_BUDGET.json'),
             'evidence_budget_bytes': BUDGET['linux_evidence_bytes'], 'approved_diagnostic_continuation_failure_classes': CONTINUABLE,
             'approved_diagnostic_continuation_after_neutral_fail': False, 'linux_cpu_ids': None, 'window_id': None, 'owner': None,
             'not_before_utc': None, 'not_after_utc': None, 'preflight_not_before_utc': None,
             'resource_admission_confirmed': False, 'output': str(run_root/'heat_reentry_run_<NEW_WINDOW_ID>'),
             'central_check': empty_ref, 'central_check_final': empty_ref, 'central_admission': empty_ref, 'input_stability': empty_ref}
    save(out, 'GRANT.template.json', grant)
    save(out, 'ADMISSION.template.json', {'schema': 'archvisual.heat-admission.v1', 'authorized': False,
         'scope': 'heat-diagnostic-non-native', 'window_id': None, 'bundle_sha256': None,
         'local_host': grant['local_host'], 'target': grant['target'], 'output': grant['output'],
         'central_check': empty_ref, 'central_check_final': empty_ref, 'input_stability': empty_ref,
         'exclusive_resources': {'linux_host': grant['local_host'], 'mac_target': grant['target'], 'tcp_ports': [18180, 19229],
             'window_id': None, 'owner': None, 'valid_from_utc': None, 'valid_until_utc': None, 'exclusive': False,
             'user_chrome_protected': False, 'conflicting_release_excluded': False}})
    save(out, 'INPUT_STABILITY.template.json', {'schema': 'archvisual.heat-input-stability.v1', 'stable': None,
         'window_id': None, 'bundle_sha256': None, 'inputs_sha256': sha(out/'inputs.json'),
         'valid_from_utc': None, 'valid_until_utc': None, 'owner_scope': None, 'verification': None})
    save(out, 'CHECK_ONCE.template.json', {'stdout.raw': {'path': None, 'sha256': None},
         'FINAL.json': {'path': None, 'sha256': None}, 'status': 'MUST_BE_CAPTURED_BY_CENTRAL_CURRENT_FIXED_CHECK'})
    save(out, 'PREPARATION.json', {'status': 'PREPARED_WAITING_FRESH_CENTRAL_GRANT',
         'created_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
         'source': str(CODE), 'proposal_bundle_sha256': PROPOSAL_SHA,
         'no_browser_backend_native': True, 'no_grant': True,
         'limitations': ['No current Mac idle/Chrome/port observation', 'No real DOM or pixel acceptance',
                        'Preserved formal neutral FAIL remains FAIL', 'Runtime safety and fresh central originals required']})
    files = {str(p.relative_to(out)): sha(p) for p in sorted(out.iterdir()) if p.is_file()}
    save(out, 'BUNDLE.json', {'schema': 'archvisual.heat-reentry-preparation.v1', 'mode': MODE,
         'status': 'PREPARED_WAITING_FRESH_CENTRAL_GRANT', 'files_sha256': files})
    print(json.dumps({'output': str(out), 'bundle_sha256': sha(out/'BUNDLE.json'), 'files': len(files),
                      'inputs': sum(len(inputs[k]) for k in ('maintained_source_sha256', 'project_source_sha256', 'tool_sha256', 'package_metadata_sha256', 'external_input_sha256'))}))


if __name__ == '__main__':
    main()
