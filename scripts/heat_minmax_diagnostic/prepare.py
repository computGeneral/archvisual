#!/usr/bin/env python3
"""Seal a new preparation from preserved evidence and maintained source.

No dependency installation, environment selection, service, browser or SSH.
This seals independent PATH inputs; real execution requires fresh central admission.
"""
import argparse
import datetime
import difflib
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import sys

CODE = Path(__file__).resolve().parent
REPO = CODE.parents[1]
sys.path.insert(0, str(REPO))
from scripts.paths import validate_output_path
from resource_admission import POLICY
ORIGIN_SHA = 'c25af9e7bec285aca88281fbe14e48aabe17f907ca1fe77b0b96e22c5f68707b'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_bytes())


def save(root, name, value):
    with (root/name).open('x') as stream:
        json.dump(value, stream, indent=2)
        stream.write('\n')


def protect_output(out, old, original_paths):
    validate_output_path(out)
    protected = [old, *(Path(p).parent for p in original_paths)]
    for path in protected:
        if out.is_relative_to(path) or path.is_relative_to(out):
            raise RuntimeError('Output overlaps preserved inputs: '+str(path))


def protect_run_root(root, old, original_paths):
    validate_output_path(root)
    # The normal shared output parent is allowed; an old evidence subtree is not.
    for path in [old, *(Path(p).parent for p in original_paths)]:
        if root.is_relative_to(path):
            raise RuntimeError('Run output root is inside preserved inputs: '+str(path))


def historical_environment(inputs, manifest):
    # Explicit old parent-only dependencies, not arbitrary path-based exclusions.
    parent = REPO.parent
    names = [parent/'.venv/pyvenv.cfg', REPO/'requirements.txt', parent/'requirements.txt',
             parent/'scripts/setup_workspace_python.sh', parent/'scripts/shared_env.sh',
             parent/'scripts/workspace_python.py', parent/'__output__/python/state.json']
    return {str(p): inputs['external_input_sha256'][str(p)] for p in names}, {
        p: h for p, h in manifest['package_files'].items() if '/.venv/' in p}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--origin', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--run-output-root', type=Path, required=True)
    args = parser.parse_args()
    old, out = args.origin, args.output
    for path in (old, out, args.run_output_root):
        if not path.is_absolute() or path.resolve() != path:
            raise RuntimeError('Physical absolute paths required')
    if sha(old/'BUNDLE.json') != ORIGIN_SHA:
        raise RuntimeError('Wrong original preparation')
    origin_bundle = read(old/'BUNDLE.json')
    for name, digest in origin_bundle['files_sha256'].items():
        if sha(old/name) != digest:
            raise RuntimeError('Historical evidence drift: '+name)
    inherited = read(old/'inputs.json')
    manifest = read(old/'manifest.json')
    historical_env, historical_packages = historical_environment(inherited, manifest)
    current_external = {p: h for p, h in inherited['external_input_sha256'].items() if p not in historical_env}
    protect_output(out, old, current_external)
    protect_run_root(args.run_output_root, old, current_external)
    # Production and external originals cannot silently follow new working bytes.
    for mapping in (inherited['project_source_sha256'], current_external):
        for name, digest in mapping.items():
            if sha(name) != digest:
                raise RuntimeError('Original input drift: '+name)
    members = {}
    for name, expected in inherited['project_directory_members'].items():
        actual = sorted(p.name for p in Path(name).iterdir() if p.name != '__pycache__')
        allowed = sorted(expected+['heat_minmax_diagnostic']) if Path(name) == REPO/'scripts' else expected
        if actual != allowed:
            raise RuntimeError('Unexpected directory membership change: '+name)
        members[name] = actual
    sources = {str(p): sha(p) for p in sorted(CODE.rglob('*')) if p.is_file() and '__pycache__' not in p.parts}
    tools = {name: shutil.which(name) for name in ('python3', 'node', 'ssh')}
    if any(not p for p in tools.values()) or os.path.abspath(tools['python3']) != os.path.abspath(sys.executable):
        raise RuntimeError('Current Python must be the PATH entry; missing tool or interpreter mismatch')
    package_metadata = {}
    versions = {}
    for name in ('Django', 'numpy', 'pandas', 'tables'):
        distribution = importlib.metadata.distribution(name)
        versions[name] = distribution.version
        for file in distribution.files or ():
            if str(file).endswith(('.dist-info/METADATA', '.dist-info/RECORD')):
                path = Path(distribution.locate_file(file))
                package_metadata[str(path)] = sha(path)
    # Retain existing Node dependency location; refuse package drift.
    node_files = {path: digest for path, digest in manifest['package_files'].items() if path not in historical_packages}
    for path, digest in node_files.items():
        if sha(path) != digest:
            raise RuntimeError('Node declaration drift: '+path)
        package_metadata[path] = digest
    inputs = dict(inherited)
    manifest['package_files'] = node_files
    inputs.update(maintained_source_sha256=sources, project_directory_members=members,
                  tool_sha256={path: sha(path) for path in [*tools.values(), '/bin/bash', '/usr/bin/timeout']},
                  package_metadata_sha256=package_metadata, package_versions=versions,
                  external_input_sha256=current_external,
                  path_entries=tools, environment_witness_sha256=None,
                  boundary='Original 33 production sources and external originals retained; maintained diagnostic files separately pinned; current caller PATH metadata is an observation, not a new compatibility PASS or environment lease.')
    inputs['maintained_directory_members'] = sorted(str(p.relative_to(CODE)) for p in CODE.rglob('*') if p.is_file() and '__pycache__' not in p.parts)
    out.mkdir(mode=0o700, exist_ok=False)
    for directory in ('baseline_evidence', 'pointer_failure_evidence', 'cleanup_failure_evidence'):
        shutil.copytree(old/directory, out/directory)
    # The original sampler remains a sealed evidence/provenance bundle, never
    # executed. All live sampler modules now reside in maintained source.
    for name in ('SCENARIO.json', 'SOURCE_PLACEMENT.json', 'RESOURCE_DECISION.json'):
        shutil.copyfile(old/name, out/name)
    save(out, 'inputs.json', inputs)
    save(out, 'HISTORICAL_ENVIRONMENT.json', dict(declarations=historical_env, packages=historical_packages,
         status='HISTORICAL_ONLY_NOT_CURRENT_RUNTIME_ADMISSION',
         original_inputs_sha256=sha(old/'inputs.json'), original_manifest_sha256=sha(old/'manifest.json')))
    manifest.update(unified_inputs_sha256=sha(out/'inputs.json'), origin_bundle_sha256=ORIGIN_SHA,
                    origin_manifest_sha256=sha(old/'manifest.json'),
                    wrappers={str(Path(p).relative_to(CODE)): h for p, h in sources.items()},
                    status='MAINTAINED_SOURCE_PREPARED_WAITING_FRESH_CENTRAL_GRANT')
    # Historical HEAD snapshots remain labelled historical; they are not current pins.
    manifest.pop('fresh_readonly_heads', None)
    save(out, 'manifest.json', manifest)
    save(out, 'EXECUTION.json', dict(output_root=str(args.run_output_root), policy=POLICY,
                                   decision='User: independent PATH Python; no parent Python lease; central host/browser exclusivity; existing child locks unchanged.',
                                   actual_python=sys.executable, actual_packages=versions))
    for name in ('GRANT.template.json', 'ADMISSION.template.json', 'INPUT_STABILITY.template.json'):
        template = read(old/name)
        if name == 'ADMISSION.template.json':
            template['exclusive_resources'] = dict(linux_host=template['local_host'], mac_target=template['target'],
                tcp_ports=[18180,19229],window_id=None,owner=None,valid_from_utc=None,valid_until_utc=None,
                exclusive=False,user_chrome_protected=True,conflicting_release_excluded=False)
        if name == 'GRANT.template.json':
            template['scenario_sha256'] = sha(out/'SCENARIO.json')
        if name == 'INPUT_STABILITY.template.json':
            template['inputs_sha256'] = sha(out/'inputs.json')
        save(out, name, template)
    changes = []
    for path in sources:
        relative = str(Path(path).relative_to(CODE))
        before = (old/relative).read_text() if (old/relative).is_file() else ''
        changes.extend(difflib.unified_diff(before.splitlines(True), Path(path).read_text().splitlines(True),
                                          fromfile='historical/'+relative, tofile='maintained/'+relative))
    (out/'MAINTAINED_CHANGES.patch').write_text(''.join(changes))
    save(out, 'PREPARATION.json', dict(status='PREPARED_WAITING_FRESH_CENTRAL_GRANT',
         created_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(), source=str(CODE),
         original_preparation=str(old), original_bundle_sha256=ORIGIN_SHA,
         inputs_sha256=sha(out/'inputs.json'), production_sources_unchanged=33,
         environment_change={ 'previous': inherited['path_entries']['python3'], 'current': sys.executable,
                              'previous_packages': inherited['package_versions'], 'current_packages': versions,
                              'not_a_compatibility_test': True },
         no_browser_backend_native=True, no_grant=True))
    files = {str(p.relative_to(out)): sha(p) for p in sorted(out.rglob('*')) if p.is_file()}
    save(out, 'BUNDLE.json', dict(schema='archvisual.heat-minmax-maintained-preparation.v1',
                                status='PREPARED_WAITING_FRESH_CENTRAL_GRANT', files_sha256=files))
    print(json.dumps({'output': str(out), 'bundle_sha256': sha(out/'BUNDLE.json'), 'files': len(files), 'source_files': len(sources)}))


if __name__ == '__main__':
    main()
