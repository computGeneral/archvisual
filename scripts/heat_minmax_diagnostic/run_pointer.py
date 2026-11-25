#!/usr/bin/env python3
"""Preparation artifact. No launch without --execute-approved-window.

One DPR1/16px ramp min/max observation candidate; a failure is never retried. Linux uses its
existing PATH Python/Node/Playwright. Only the owned Mac profile may be stopped.
"""
import argparse
import base64
import hashlib
import importlib.metadata
import json
import math
import os
from pathlib import Path
import secrets
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request

from local_cleanup import CleanupDenied, EXITED, LocalCleanup
from window_support import (evidence_usage, check_evidence_budget, prepare_window_receipt_budget,
                            TOTAL_EVIDENCE_BYTES, REENTRY_MODE, reentry_contract)

from diagnostic_paths import CODE, REPO, preparation
HERE = preparation()
OUTPUT_ROOT = Path(json.loads((HERE/'EXECUTION.json').read_text())['output_root'])
TARGET = 'gene@192.168.31.239'
MODE = 'statistic-minmax-pointer'
REENTRY_CODE = CODE.parent/'heat_reentry_diagnostic'
DIAGNOSTIC_SOURCES = {
    'dataviewer/static/js/metric_heat.js',
    'dataviewer/static/js/metric_heat_canvas.js',
    'dataviewer/static/js/echarts.min.js',
    'dataviewer/templates/metricviewer.html',
    'scripts/test_heat_canvas_browser.cjs',
    'scripts/heat_test_support.cjs',
}
SSH = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8', '-o', 'ConnectionAttempts=1',
       '-o', 'StrictHostKeyChecking=yes', '-o', 'ServerAliveInterval=5', '-o', 'ServerAliveCountMax=2']


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write(path, value):
    Path(path).write_text(json.dumps(value, indent=2) + '\n')


def raw_verdict(capture):
    actual = base64.b64decode(capture['actualRgbaBase64'], validate=True)
    reference = base64.b64decode(capture['referenceRgbaBase64'], validate=True)
    assert len(actual) == len(reference) == capture['totalChannels'] == capture['crop']['width'] * capture['crop']['height'] * 4
    mismatch = sum(a != b for a, b in zip(actual, reference))
    maximum = max((abs(a - b) for a, b in zip(actual, reference)), default=0)
    assert mismatch == capture['mismatchedChannels'] and maximum == capture['maxDifference'], 'Reported RGBA verdict does not match raw bytes'
    return {k: capture[k] for k in ('mismatchedChannels', 'maxDifference', 'totalChannels')}


def verify_baseline_binding(manifest):
    """Read-only: bind the preserved failure, never reinterpret it as a pass."""
    baseline = manifest['baseline']
    root = Path(baseline['root'])
    expected_names = {'WINDOW_END.json', 'remote-receipt.json', 'PREPARATION_MANIFEST.json',
                      'browser/statistic-hover-original.json', 'browser/statistic-hover-layers.json',
                      'browser/result.json', 'browser/colors.csv', 'browser/colors.h5'}
    assert set(baseline['files']) == {str(root / p) for p in expected_names}
    for p, digest in baseline['files'].items():
        assert sha(p) == digest, 'Baseline original missing or changed: ' + p
        assert sha(HERE / 'baseline_evidence' / Path(p).relative_to(root)) == digest, 'Baseline review copy drift'
    original = json.loads((root / 'browser/statistic-hover-original.json').read_text())
    end = json.loads((root / 'WINDOW_END.json').read_text())
    assert original['mode'] == 'statistic-hover-baseline' and original['referenceInput']['kind'] == 'dispatchAction-highlight'
    assert end['status'] == 'CAPTURED_FAIL' and end['browser_exit'] == 1 and end['attempts'] == 1
    assert raw_verdict(original) == {'mismatchedChannels': 82, 'maxDifference': 12, 'totalChannels': 24128}
    assert set(manifest['diagnostic_sources']) == DIAGNOSTIC_SOURCES and len(manifest['diagnostic_sources']) == 6
    expected_sources = {p: manifest['sources'][p] for p in DIAGNOSTIC_SOURCES}
    assert original['sourceSha256'] == baseline['diagnostic_sources'] == expected_sources, 'Six-source comparison requires a fresh review after drift'
    assert original['inputSha256'] == baseline['input_sha256']
    return {'root': str(root), 'files': baseline['files'], 'status': end['status'],
            'raw_verdict': raw_verdict(original), 'crop': original['crop'],
            'note': 'Preserved external-highlight failure, not superseded by this candidate'}


def verify_pointer_failure_binding(manifest):
    """Keep the prior zero-pixel/cleanup-FAIL run distinct and immutable."""
    binding = manifest['preserved_pointer_failure']
    for name, digest in binding['files'].items():
        assert sha(Path(binding['root']) / name) == digest, 'Prior pointer failure changed: ' + name
        assert sha(HERE / 'pointer_failure_evidence' / name) == digest, 'Prior pointer failure copy drift'
    previous = json.loads((Path(binding['root']) / 'WINDOW_END.json').read_text())
    assert previous['status'] == 'FAIL' and previous['attempts'] == 1
    assert previous['cleanup_errors'] == ["Backend: PermissionError(13, 'Permission denied')"]
    return binding


def verify_cleanup_failure_binding(manifest):
    """Preserve the latest real 15-second FAIL and exact denied operation."""
    binding = manifest['preserved_cleanup_failure']
    root = Path(binding['root'])
    for name, digest in binding['files'].items():
        assert sha(root / name) == digest, 'Latest real cleanup failure changed: ' + name
        assert sha(HERE / 'cleanup_failure_evidence' / name) == digest, 'Latest failure copy drift'
    end = json.loads((root / 'WINDOW_END.json').read_text())
    assert end['status'] == 'FAIL' and end['attempts'] == 1
    assert end['cleanup_errors'] == ["Backend [SIGTERM/environ.token-match]: PermissionError(13, 'Permission denied')"]
    denied = [e for e in end['cleanup_events'] if e['disposition'] == 'DENY']
    assert len(denied) == 1
    assert {k: denied[0][k] for k in binding['denied_operation']} == binding['denied_operation']
    capture = json.loads((root / 'browser/statistic-hover-original.json').read_text())
    assert raw_verdict(capture) == {'mismatchedChannels': 0, 'maxDifference': 0, 'totalChannels': 24128}
    return binding  # Pixel agreement does not reverse the real supervisor FAIL.


from inspect_minmax import inspect_candidate


def sample_owned_resources(children, identities, logs, *, proc_root=Path('/proc'),
                           page_size=None, cpu_ids=None):
    """Read only registered roots/observed children; no process-wide environ scan.

    This sampled RSS guard is not an OS memory quota. Disappearance without a
    held Popen exit, PID reuse, unreadable identity and unknown ancestry refuse.
    It grants no signaling authority and does not change LocalCleanup.
    """
    page_size = os.sysconf('SC_PAGE_SIZE') if page_size is None else page_size
    rows = []
    seen = set()

    def read(pid):
        path = proc_root/str(pid)/'stat'
        raw = path.read_text()
        fields = raw.rsplit(')', 1)[1].split()
        value = dict(pid=int(raw.split('(', 1)[0]), ppid=int(fields[1]),
                     pgid=int(fields[2]), startticks=int(fields[19]))
        if value['pid'] != pid or int(fields[21]) < 0:
            raise RuntimeError('Unknown resource process identity/RSS')
        return value, int(fields[21])*page_size

    def visit(pid, expected):
        if pid in seen:
            raise RuntimeError('Duplicate/cyclic owned process ancestry')
        current, rss = read(pid)
        if current != expected:
            raise RuntimeError('Owned resource PID identity changed: '+str(pid))
        if (proc_root/str(pid)).stat().st_uid != os.getuid():
            raise RuntimeError('Owned resource UID changed: '+str(pid))
        seen.add(pid)
        rows.append(dict(identity=current, rss_bytes=rss))
        if cpu_ids is not None and os.sched_getaffinity(pid) != set(cpu_ids):
            raise RuntimeError('Owned business CPU affinity changed')
        # Include every thread's child process list, not merely the main thread.
        child_ids = set()
        for task in (proc_root/str(pid)/'task').iterdir():
            child_ids.update(map(int, (task/'children').read_text().split()))
        for child in sorted(child_ids):
            identity, _ = read(child)
            if identity['ppid'] != pid:
                raise RuntimeError('Unknown child ancestry during RSS observation')
            visit(child, identity)
        if read(pid)[0] != expected:
            raise RuntimeError('Owned resource identity changed during traversal')

    for child in children:
        if child.poll() is None:
            if str(child.pid) not in identities:
                raise RuntimeError('Resource root lacks registered identity')
            visit(child.pid, identities[str(child.pid)])
    # Supervisor is also owned, but its CPU affinity is not the business quota.
    own_identity, own_rss = read(os.getpid())
    total = own_rss + sum(row['rss_bytes'] for row in rows)
    if total > 768*1024*1024:
        raise RuntimeError('Owned Linux sampled RSS exceeds 768MiB')
    log_bytes = 0
    for path in logs:
        if path.is_symlink():
            raise RuntimeError('Owned log became a symlink')
        if path.exists():
            if not path.is_file(): raise RuntimeError('Owned log is not a regular file')
            log_bytes += path.stat().st_size
    if log_bytes > 16*1024*1024:
        raise RuntimeError('Owned Linux logs exceed supervisor reserve')
    return dict(owned_rss_bytes=total, supervisor=own_identity, processes=rows,
                log_bytes=log_bytes, observed_monotonic=time.monotonic(),
                boundary='Sampled owned-tree RSS; shared pages may count twice; not a hard quota')


def controller_environment(manifest, out, scenario, reentry):
    env = dict(os.environ, NODE_PATH=manifest['playwright']['node_path'],
               NODE_OPTIONS='--require ' + str(CODE / 'remote_cdp.cjs'), HEAT_POINTER_RUN=str(out),
               ARCHVISUAL_OUTPUT_ROOT=str(out / 'application-output'))
    if reentry:
        env.pop('HEAT_MINMAX_SAMPLER_EVIDENCE', None)
    else:
        env['HEAT_MINMAX_SAMPLER_EVIDENCE'] = scenario['sampler_root']
    return env


def main(argv=None, *, window=None):
    if sys.flags.optimize:
        raise SystemExit('Optimized Python is forbidden: this preparation uses admission assertions')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute-approved-window', action='store_true')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args(argv)
    if not args.execute_approved_window:
        print(json.dumps({'status': 'PREPARED_NOT_EXECUTED', 'mode': MODE,
                          'revision': 'registered-direct-backend-cleanup', 'requires_new_window': True,
                          'limit_seconds': 299, 'body_seconds': 90, 'cleanup_reserve_seconds': 75,
                          'dependency_root': '/home/liyijun04/computgeneral.com/cgi.computgeneral.com/node_modules',
                          'requires': '--execute-approved-window --output <new-directory-under-__output__>'}))
        return 0
    if not args.output or not args.output.is_absolute():
        parser.error('An absolute, new output directory is required')
    if window is None:
        parser.error('Use run_window.py with a fresh grant; unified deadline is required')
    mode = getattr(window, 'mode', MODE)
    if mode not in (MODE, REENTRY_MODE):
        parser.error('Unknown diagnostic mode')
    reentry = mode == REENTRY_MODE
    out = args.output.resolve()
    if out != window.case_output or out.exists():
        parser.error('Use this unified window\'s new case directory')
    window.require_runner_start()
    start = window.started
    deadline = min(start + 299, window.runner_deadline)
    # Cover even initial directory/receipt I/O. No processes exist yet.
    signal.signal(signal.SIGALRM, lambda signum, frame: os._exit(124))
    signal.setitimer(signal.ITIMER_REAL, max(.001, deadline - time.monotonic() - .2))
    out.mkdir(parents=True, exist_ok=False)
    receipt = {'status': 'FAIL', 'started_utc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
               'limit_seconds': 299, 'mode': mode, 'attempts': 0,
               'commands': [], 'cleanup_errors': [], 'remote_output': None,
               'exit_124_meaning': 'FAIL_HARD_DEADLINE: cleanup/final receipt unverified; never PASS',
               'unified_started_monotonic': start, 'unified_deadline_monotonic': window.deadline,
               'runner_deadline_monotonic': deadline, 'postcheck_reserve_seconds': 20,
               'local_start_identities': {}}
    write(out / 'WINDOW_START.json', receipt)
    server = remote = browser = None
    remote_script = remote_out = token = None
    manifest = None
    ready = None
    local_token = secrets.token_hex(24)
    local_pidfds = []
    local_children = []
    cleanup_deadline = None
    exit_code = 1

    def budget(limit=10, reserve=90):
        ceiling = deadline if cleanup_deadline is None else cleanup_deadline
        remaining = ceiling - time.monotonic() - reserve
        if remaining <= 0:
            raise TimeoutError('Window cleanup reserve reached')
        return min(limit, remaining)

    def command(argv, **kwargs):
        receipt['commands'].append(argv)
        return subprocess.run(argv, capture_output=True, timeout=budget(kwargs.pop('limit', 10)), **kwargs)

    def remote_command(argv, **kwargs):
        return command(SSH + [TARGET, shlex.join(argv)], **kwargs)

    cleanup = LocalCleanup(receipt, local_token, budget, local_children, local_pidfds)
    last_resource_sample = [-math.inf]

    def sample_resources():
        if reentry and time.monotonic() - last_resource_sample[0] >= .25:
            last_resource_sample[0] = time.monotonic()
            row = sample_owned_resources(local_children, receipt['local_start_identities'],
                    [out/name for name in ('server.log','remote.log','browser.log')],
                    cpu_ids=window.reentry_cpu_ids)
            receipt.setdefault('resource_samples', []).append(row)
            if len(receipt['resource_samples']) > 1200:
                raise RuntimeError('Resource observation count exceeded bounded window')

    def business_affinity():
        os.sched_setaffinity(0, set(window.reentry_cpu_ids))

    def spawn(argv, direct_backend=False, **kwargs):
        kwargs['env'] = dict(kwargs.get('env', os.environ), HEAT_POINTER_PROCESS_TOKEN=local_token,
                             HEAT_POINTER_RUN=str(out))
        if reentry:
            kwargs['preexec_fn'] = business_affinity
        process = subprocess.Popen(argv, start_new_session=True, **kwargs)
        local_children.append(process)
        # A pidfd error is recorded, never silently discarded. The retained
        # registered Popen still permits direct-child recovery in finally.
        descriptor = cleanup.open_backend_pidfd(process) if direct_backend else cleanup.open_child_pidfd(process)
        if not direct_backend and descriptor is not EXITED:
            local_pidfds.append(descriptor)
        receipt['local_start_identities'][str(process.pid)] = cleanup.backend_identity(
            process.pid, 'Registered local child', 'spawn.postcheck-identity')
        return process

    group_alive = cleanup.group_alive
    stop_local = cleanup.stop

    def interrupted(signum, frame):
        raise RuntimeError('Runner interrupted: ' + str(signum))

    def hard_expiry(signum, frame):
        # Final ceiling after the earlier alarm has reserved 75 seconds for
        # cleanup. Do not block here on files, SSH, or process inspection.
        for descriptor in local_pidfds:
            try:
                signal.pidfd_send_signal(descriptor, signal.SIGKILL)
            except OSError:
                pass
        for child in local_children:
            try:
                if child.poll() is None:
                    child.kill()
            except OSError:
                pass
        os._exit(124)  # No potentially blocking stdout/stderr or file I/O.

    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, interrupted)
    signal.signal(signal.SIGALRM, interrupted)
    signal.setitimer(signal.ITIMER_REAL, max(.001, deadline - time.monotonic() - 75))
    try:
        assert hasattr(os, 'pidfd_open') and hasattr(signal, 'pidfd_send_signal'), 'Linux pidfd support is required'
        manifest = json.loads((HERE / 'manifest.json').read_text())
        assert manifest['mode'] == mode and manifest['not_general_reference'] is True
        receipt['manifest_sha256'] = sha(HERE / 'manifest.json')
        if reentry:
            receipt['preserved_failures'] = reentry_contract().verify_manifest(manifest)
        else:
            receipt['baseline_binding'] = verify_baseline_binding(manifest)
            receipt['pointer_failure_binding'] = verify_pointer_failure_binding(manifest)
            receipt['cleanup_failure_binding'] = verify_cleanup_failure_binding(manifest)
        assert all(sha(REPO / p) == digest for p, digest in manifest['sources'].items()), 'Source drift; freeze/review a new candidate'
        assert all(sha(CODE / p) == digest for p, digest in manifest['wrappers'].items()), 'Wrapper drift since review'
        assert all(sha(p) == digest for p, digest in manifest['package_files'].items()), 'Installed package declaration drift'
        shutil.copyfile(HERE / 'manifest.json', out / 'PREPARATION_MANIFEST.json')
        assert sha(out / 'PREPARATION_MANIFEST.json') == receipt['manifest_sha256']
        receipt['source_sha256'] = manifest['sources']
        receipt['python'] = {'executable': sys.executable, 'version': sys.version,
                             'packages': {} if reentry else {p: importlib.metadata.version(p) for p in ('Django', 'numpy', 'pandas', 'tables')}}
        assert os.path.abspath(shutil.which('python3')) == os.path.abspath(sys.executable), 'Fixture Python must use the identical PATH entry, including its environment'
        receipt['local_free_bytes'] = shutil.disk_usage(OUTPUT_ROOT).free
        assert receipt['local_free_bytes'] >= 512 * 1024 * 1024, 'Insufficient local disk reserve'
        for port in (18180, 19229):
            with socket.socket() as sock:
                sock.bind(('127.0.0.1', port))
        # Execute only the new supervisor's read-only probe over stdin; no remote files yet.
        probe = command(SSH + [TARGET, '/usr/bin/python3 -B - --probe'], input=(CODE / 'remote_supervisor.py').read_bytes(), limit=20)
        (out / 'resource-probe.stdout').write_bytes(probe.stdout)
        (out / 'resource-probe.stderr').write_bytes(probe.stderr)
        assert probe.returncode == 0, 'Mac resource probe failed'
        resource = json.loads(probe.stdout)
        receipt['resource_probe'] = resource
        assert resource['available'] is True, 'Mac is active or has a conflicting test session'
        assert all(resource['memory'][key]['returncode'] == 0 for key in ('physical', 'vm_stat')), 'Mac memory inspection failed'
        assert int(resource['memory']['physical']['stdout'].strip()) > 0 and resource['memory']['vm_stat']['stdout'].strip(), 'Mac memory inspection is incomplete'
        assert resource['disk']['returncode'] == 0, 'Mac disk inspection failed'
        disk_fields = resource['disk']['stdout'].splitlines()[-1].split()
        receipt['mac_free_bytes'] = int(disk_fields[3]) * 1024
        assert receipt['mac_free_bytes'] >= 512 * 1024 * 1024, 'Insufficient Mac disk reserve'
        token = secrets.token_hex(16)
        # Fresh remote root only after the admission check; transfer one small own script, no dependency.
        made = remote_command(['/usr/bin/mktemp', '-d', '/tmp/archvisual-hover-pointer.XXXXXX'])
        assert made.returncode == 0, made.stderr.decode(errors='replace')
        remote_root = made.stdout.decode().strip()
        assert remote_root.startswith('/tmp/archvisual-hover-pointer.') and '\n' not in remote_root
        remote_script, remote_out = remote_root + '/remote_supervisor.py', remote_root + '/pointer'
        # /tmp resolves to /private/tmp on Mac; use canonical absolute paths for identity checks.
        canonical = remote_command(['/usr/bin/python3', '-B', '-c', 'import os,sys;print(os.path.realpath(sys.argv[1]))', remote_root])
        assert canonical.returncode == 0
        remote_root = canonical.stdout.decode().strip()
        assert remote_root.startswith('/private/tmp/archvisual-hover-pointer.')
        remote_script, remote_out = remote_root + '/remote_supervisor.py', remote_root + '/pointer'
        uploaded = remote_command(['/usr/bin/python3', '-B', '-c',
            'import pathlib,sys; p=pathlib.Path(sys.argv[1]); p.open("xb").write(sys.stdin.buffer.read())', remote_script],
            input=(CODE / 'remote_supervisor.py').read_bytes())
        assert uploaded.returncode == 0, uploaded.stderr.decode(errors='replace')
        receipt.update(remote_output=remote_out, remote_script=remote_script, token=token)
        env = controller_environment(manifest, out, json.loads((HERE/'SCENARIO.json').read_text()), reentry)
        server_command = ([sys.executable, '-B', str(REENTRY_CODE/'static_server.py'), '--port', '18180',
                           '--bundle', str(REPO/'dataviewer/static/js/echarts.min.js'),
                           '--bundle-sha256', manifest['sources']['dataviewer/static/js/echarts.min.js']]
                          if reentry else [sys.executable, '-B', '-m', 'scripts.benchmark_metric_load', '--output', str(out / 'server'), '--port', '18180'])
        receipt['commands'].append(server_command)
        with (out / 'server.log').open('x') as log:
            window.require_runner_start()
            server = spawn(server_command, direct_backend=True, cwd=REPO, env=env, stdout=log, stderr=log)
        until = time.monotonic() + budget(15)
        while time.monotonic() < until:
            sample_resources()
            assert server.poll() is None, 'Backend exited before readiness'
            try:
                with urllib.request.urlopen('http://127.0.0.1:18180/__metric_benchmark_health', timeout=1) as response:
                    assert json.load(response)['pid'] == server.pid, 'Port belongs to another backend'
                break
            except OSError:
                time.sleep(.1)
        else:
            raise TimeoutError('Backend startup timeout')
        lifetime = int(budget(180, reserve=75))
        assert lifetime >= 90, 'Insufficient budget for the single case and cleanup'
        remote_mode_args = ['--diagnostic-mode', REENTRY_MODE] if reentry else []
        remote_argv = SSH + ['-o', 'ExitOnForwardFailure=yes', '-R', '127.0.0.1:18180:127.0.0.1:18180',
                            '-L', '127.0.0.1:19229:127.0.0.1:19229', TARGET,
                            shlex.join(['/usr/bin/python3', '-B', '-u', remote_script, '--run', '--output', remote_out,
                                        '--seconds', str(lifetime), '--token', token] + remote_mode_args)]
        receipt['commands'].append(remote_argv)
        with (out / 'remote.log').open('x') as log:
            remote = spawn(remote_argv, stdin=subprocess.PIPE, stdout=log, stderr=log)
        until = time.monotonic() + budget(20)
        while time.monotonic() < until:
            sample_resources()
            assert remote.poll() is None, 'Remote supervisor exited before readiness'
            for line in (out / 'remote.log').read_text(errors='replace').splitlines():
                try:
                    event = json.loads(line)
                    if event.get('ready'):
                        ready = event
                except ValueError:
                    pass
            if ready:
                break
            time.sleep(.1)
        assert ready, 'No remote browser readiness identity'
        assert ready['token'] == token and ready['profile'] == remote_out + '/profile'
        with urllib.request.urlopen('http://127.0.0.1:19229/json/version', timeout=2) as response:
            version = json.load(response)
        assert version['webSocketDebuggerUrl'] == ready['endpoint'], 'CDP endpoint does not belong to the owned browser'
        receipt['browser_version'] = version
        write(out / 'cdp-identity.json', {'endpoint': ready['endpoint'], 'token': token,
              'remoteProfile': ready['profile'], 'browserPid': ready['browser_pid']})
        argv = (['node', '--max-old-space-size=512', str(REENTRY_CODE/'controller.cjs'),
                 'http://127.0.0.1:18180', str(out/'browser')] if reentry else
                ['node', str(CODE / 'minmax_controller.cjs'), 'http://127.0.0.1:18180', str(out / 'browser')])
        receipt['commands'].append(argv)
        window.require_runner_start()
        receipt['attempts'] = 1
        body_start = time.monotonic()
        body_deadline = min(body_start + 90, deadline - 75)
        # Linux controller shares this host's wall clock; no new 90-second allowance.
        env['HEAT_MINMAX_BODY_DEADLINE_MS'] = str(int((time.time() + body_deadline - time.monotonic()) * 1000))
        receipt['evidence_before_controller'] = evidence_usage(out.parent, out, lambda: budget(1, reserve=75))
        receipt['evidence_remaining_before_controller'] = check_evidence_budget(receipt['evidence_before_controller'])
        assert sum(receipt['evidence_before_controller'].values()) <= 512*1024, 'Pre-controller metadata exceeds reserved allowance'
        env['HEAT_MINMAX_OUTPUT_BYTES_BEFORE'] = str(sum(receipt['evidence_before_controller'].values()))
        signal.setitimer(signal.ITIMER_REAL, max(.001, body_deadline - time.monotonic()))
        with (out / 'browser.log').open('x') as log:
            browser = spawn(argv, cwd=REPO, env=env, stdout=log, stderr=log)
        remaining_body = body_deadline - time.monotonic()
        if remaining_body <= 0:
            raise TimeoutError('Browser startup exhausted the body budget')
        if reentry:
            while browser.poll() is None:
                sample_resources()
                check_evidence_budget(evidence_usage(out.parent, out, lambda: budget(1,reserve=75)))
                remaining_body = body_deadline - time.monotonic()
                if remaining_body <= 0:
                    raise TimeoutError('Single reentry body deadline exhausted')
                try:
                    browser.wait(timeout=min(.25,remaining_body))
                except subprocess.TimeoutExpired:
                    pass
            sample_resources()
        else:
            browser.wait(timeout=remaining_body)
        receipt.update(browser_exit=browser.returncode, body_seconds=time.monotonic() - body_start)
        assert receipt['body_seconds'] <= 90, 'Body budget exceeded'
        if not reentry:
            signal.setitimer(signal.ITIMER_REAL, max(.001, deadline - time.monotonic() - 75))
        for name in (('result.json',) if reentry else ('initializer.json', 'result.json')):
            assert (out / 'browser' / name).is_file(), 'Incomplete capture: ' + name
        if reentry:
            def reader_check():
                if time.monotonic() >= body_deadline:
                    raise TimeoutError('Reentry raw reader exhausted body deadline')
                sample_resources()
            receipt.update(reentry_contract().inspect_candidate(manifest, out, browser.returncode, check=reader_check))
        else:
            receipt.update(inspect_candidate(manifest, out, browser.returncode))
        audit = json.loads((out / 'browser-adapter.json').read_text())
        assert not audit['errors'], 'Source or controller audit failed'
        expected_served = ({'dataviewer/static/js/echarts.min.js'} if reentry else {
            'dataviewer/static/js/metric_heat.js', 'dataviewer/static/js/metric_heat_canvas.js', 'dataviewer/static/js/echarts.min.js'})
        assert {v['relative'] for v in audit['served']} == expected_served
        if reentry:
            receipt['body_seconds'] = time.monotonic() - body_start
            assert time.monotonic() < body_deadline and receipt['body_seconds'] <= 90, 'Reentry validation exhausted body deadline'
        exit_code = browser.returncode
    except BaseException as error:
        receipt['status'], exit_code = 'FAIL', 1
        receipt['failure'] = repr(error)
    finally:
        cleanup_start = time.monotonic()
        cleanup_deadline = min(deadline, cleanup_start + 75)
        signal.signal(signal.SIGALRM, hard_expiry)
        signal.setitimer(signal.ITIMER_REAL, max(.001, cleanup_deadline - time.monotonic() - .2))
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(sig, signal.SIG_IGN)
        receipt['registered_local_pids'] = [p.pid for p in local_children]
        # A signal can arrive after spawn registered a Popen but before its
        # caller assigned server/remote/browser. Do not lose that ownership.
        receipt['unassigned_local_pids'] = []
        receipt['requested_remote_eof'] = False
        for process in local_children:
            if process not in (server, remote, browser):
                receipt['unassigned_local_pids'].append(process.pid)
                if process.stdin:
                    try:
                        process.stdin.close()
                        receipt['requested_remote_eof'] = True
                    except BaseException as error:
                        receipt['cleanup_errors'].append('Unassigned child stdin close: ' + repr(error))
                stop_local(process, 'Registered unassigned child')
        stop_local(browser, 'Node/controller descendants')
        # Closing this supervisor's stdin requests cleanup even if the CDP failed.
        if remote is not None and remote.stdin:
            try:
                remote.stdin.close()
                receipt['requested_remote_eof'] = True
            except BaseException as error:
                receipt['cleanup_errors'].append('Remote stdin close: ' + repr(error))
        if remote is not None:
            try:
                remote.wait(timeout=budget(15, reserve=30))
            except subprocess.TimeoutExpired:
                try:
                    stop = subprocess.run(SSH + [TARGET, shlex.join(['/usr/bin/python3', '-B', remote_script,
                        '--stop', '--output', remote_out, '--token', token])], capture_output=True, timeout=budget(10, reserve=20))
                    receipt['remote_stop'] = {'exit': stop.returncode, 'stdout': stop.stdout.decode(errors='replace'),
                                              'stderr': stop.stderr.decode(errors='replace')}
                    remote.wait(timeout=budget(10, reserve=15))
                except BaseException as error:
                    receipt['cleanup_errors'].append('Remote cleanup: ' + repr(error))
            except BaseException as error:
                receipt['cleanup_errors'].append('Remote wait: ' + repr(error))
            if remote.poll() is not None:
                receipt['remote_exit'] = remote.returncode
            stop_local(remote, 'SSH tunnel')
        stop_local(server, 'Backend')
        if remote_out:
            try:
                fetched = subprocess.run(SSH + [TARGET, shlex.join(['cat', remote_out + '/receipt.json'])],
                                         capture_output=True, timeout=budget(8, reserve=3))
                assert fetched.returncode == 0, fetched.stderr.decode(errors='replace')
                (out / 'remote-receipt.json').write_bytes(fetched.stdout)
                rr = json.loads(fetched.stdout)
                receipt['remote_cleanup'] = rr
                assert rr['token'] == token and rr['profile'] == remote_out + '/profile' and rr['output'] == remote_out
                assert rr['script_sha256'] == manifest['wrappers']['remote_supervisor.py']
                if ready:
                    assert rr['browser_pid'] == ready['browser_pid'] and rr['endpoint'] == ready['endpoint']
                assert rr['browser_stopped'] and rr['descendants_stopped'] and rr['caffeinate_stopped']
                assert not rr['cleanup_errors']
                assert receipt.get('remote_exit') == 0 and rr['status'] == 'STOPPED' and not rr['budget_overrun']
                assert rr['stop_reason'] == 'browser_exited' or (rr['stop_reason'] == 'stdin_closed' and receipt['requested_remote_eof']), 'Abnormal remote termination'
            except BaseException as error:
                receipt['cleanup_errors'].append('Remote receipt: ' + repr(error))
        receipt.update(local_processes_stopped=False, source_unchanged=False,
                       baseline_unchanged=False, pointer_failure_unchanged=False, cleanup_failure_unchanged=False,
                       wrappers_unchanged=False, local_output_bytes=None)
        try:
            receipt['local_processes_stopped'] = all(
                cleanup.operation('Final local inspection', 'final', 'Popen.poll', p.poll, pid=p.pid) is not None
                and not group_alive(p) for p in local_children)
            assert receipt['local_processes_stopped'], 'An owned local process group remains'
            receipt['source_unchanged'] = bool(manifest)
            for p, digest in (manifest or {}).get('sources', {}).items():
                budget(1, reserve=2)
                if sha(REPO / p) != digest:
                    receipt['source_unchanged'] = False
            if reentry:
                reentry_contract().verify_manifest(manifest)
                receipt['preserved_failures_unchanged'] = True
                # These booleans are used only by the old-mode check below.
            else:
                verify_baseline_binding(manifest)
                receipt['baseline_unchanged'] = True
                verify_pointer_failure_binding(manifest)
                receipt['pointer_failure_unchanged'] = True
                verify_cleanup_failure_binding(manifest)
                receipt['cleanup_failure_unchanged'] = True
            receipt['wrappers_unchanged'] = (sha(HERE / 'manifest.json') == receipt['manifest_sha256']
                and all(sha(CODE / p) == digest for p, digest in manifest['wrappers'].items()))
            total = 0
            for p in out.rglob('*'):
                budget(1, reserve=2)
                if p.is_file():
                    total += p.stat().st_size
            receipt['local_output_bytes'] = total
        except BaseException as error:
            receipt['cleanup_errors'].append('Final source/process/output inspection: ' + repr(error))
        # Close owned stable handles before the final verdict, so close errors
        # cannot escape after a misleading successful receipt has been written.
        for descriptor in local_pidfds:
            try:
                cleanup.operation('Registered child', 'final', 'pidfd.close',
                                  lambda: os.close(descriptor), descriptor=descriptor)
            except CleanupDenied:
                pass  # Structured error already recorded; final status remains FAIL.
        receipt['local_exit_codes'] = {str(p.pid): p.returncode for p in local_children}
        receipt['elapsed_seconds'] = time.monotonic() - start
        receipt['cleanup_seconds'] = time.monotonic() - cleanup_start
        receipt['finished_utc'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
        preserved_ok = receipt.get('preserved_failures_unchanged') is True if reentry else (
            receipt['baseline_unchanged'] and receipt['pointer_failure_unchanged'] and receipt['cleanup_failure_unchanged'])
        if (not receipt['source_unchanged'] or not preserved_ok
                or not receipt['wrappers_unchanged']
                or receipt['elapsed_seconds'] > 299 or receipt['cleanup_seconds'] > 75
                or receipt['local_output_bytes'] is None or receipt['local_output_bytes'] > TOTAL_EVIDENCE_BYTES):
            receipt['cleanup_errors'].append('Source/baseline/wrapper identity, time or local output budget violation')
        if receipt['cleanup_errors']:
            receipt['status'], exit_code = 'FAIL', 1
        # Includes outer files already present; keep 1MiB within the supervisor
        # partition for independent postcheck/final receipt, without extra time.
        receipt['evidence_bytes_before_window_end'] = evidence_usage(out.parent, out, lambda: budget(1, reserve=1))
        receipt['postcheck_evidence_reserve_bytes'] = 1024*1024
        if not prepare_window_receipt_budget(receipt['evidence_bytes_before_window_end'],
                receipt,receipt['postcheck_evidence_reserve_bytes']):
            exit_code = 1
        write(out / 'WINDOW_END.json', receipt)
        window.arm_outer()  # Preserve the same absolute deadline across print/return/postcheck.
    print(json.dumps({'status': receipt['status'], 'attempts': receipt['attempts'],
                      'elapsed_seconds': receipt['elapsed_seconds'], 'output': str(out),
                      'cleanup_errors': receipt['cleanup_errors']}))
    return exit_code


if __name__ == '__main__':
    sys.exit(main())
