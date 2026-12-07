"""Offline LocalCleanup evidence fixtures. Never creates or inspects real processes."""
import errno
import hashlib
import importlib.util
import io
import json
from pathlib import Path, PurePosixPath
import select
import signal
import sys
import types
import unittest
from unittest import mock


HERE = Path(__file__).parent
SOURCE = HERE / 'local_cleanup.py'
spec = importlib.util.spec_from_file_location('cleanup_subject', SOURCE)
subject = importlib.util.module_from_spec(spec)
spec.loader.exec_module(subject)
CASES = []


class Sandbox:
    """Replace every process, /proc, signal, poll and time boundary of the subject."""
    root = 41000
    member = 41001
    other = 42000
    descriptor = 57

    def __init__(self, name, registered=True):
        self.name = name
        self.token = 'private-fixture-token-not-for-receipts'
        self.private_environment = 'synthetic-secret-environ-value'
        self.receipt = {}
        self.live = True
        self.group = True
        self.send_exits = True
        self.signal_ends_group = True
        self.entries = [str(self.member)]
        self.stat_counts = {}
        self.births = ['700', '700', '700']
        self.environment_token = self.token
        self.failures = {}
        self.trace = []
        self.poll_events = [(self.descriptor, select.POLLIN)]
        self.tick = 0
        self.interval_budget = 0
        self.process = mock.Mock(name='registered_Popen' if registered else 'foreign_Popen')
        self.process.pid = self.root
        self.process.poll.side_effect = self.child_poll
        self.process.send_signal.side_effect = self.child_signal
        self.process.kill.side_effect = self.child_kill
        self.process.wait.side_effect = self.child_wait
        self.children = [self.process] if registered else []
        self.os = types.SimpleNamespace(
            killpg=mock.Mock(side_effect=self.killpg),
            pidfd_open=mock.Mock(side_effect=self.pidfd_open),
            close=mock.Mock(side_effect=self.close))
        self.poller = mock.Mock(name='poller')
        self.poller.register.side_effect = lambda fd, mask: self.boundary('poll.register', fd=fd, mask=mask)
        self.poller.poll.side_effect = self.poll_wait
        self.poll_factory = mock.Mock(side_effect=self.poll_create)
        self.fake_select = types.SimpleNamespace(poll=self.poll_factory, POLLIN=select.POLLIN,
                                                POLLERR=select.POLLERR, POLLNVAL=select.POLLNVAL)
        self.fake_signal = types.SimpleNamespace(SIGTERM=signal.SIGTERM, SIGKILL=signal.SIGKILL,
            Signals=signal.Signals, pidfd_send_signal=mock.Mock(side_effect=self.fd_signal))
        self.fake_time = types.SimpleNamespace(monotonic=mock.Mock(side_effect=self.monotonic),
                                               sleep=mock.Mock(side_effect=lambda n: self.boundary('sleep')))
        self.budget = mock.Mock(side_effect=self.get_budget)
        sandbox = self

        class FakeProcPath:
            def __init__(self, *parts):
                self.value = PurePosixPath(*parts)
                if self.value != PurePosixPath('/proc') and PurePosixPath('/proc') not in self.value.parents:
                    raise AssertionError('Subject attempted non-/proc path')

            def __str__(self):
                return str(self.value)

            @property
            def name(self):
                return self.value.name

            def __truediv__(self, tail):
                return FakeProcPath(str(self.value / tail))

            def iterdir(self):
                sandbox.boundary('proc.list', path=str(self))
                return [FakeProcPath('/proc', item) for item in sandbox.entries]

            def read_text(self):
                if self.value.name != 'stat':
                    raise AssertionError('Only mocked stat reads permitted')
                pid = int(self.value.parent.name)
                count = sandbox.stat_counts.get(pid, 0) + 1
                sandbox.stat_counts[pid] = count
                phase = {1: 'discovery', 2: 'bind', 3: 'presignal'}.get(count, 'later')
                sandbox.boundary('stat.' + phase, pid=pid, path=str(self))
                fields = ['0'] * 20
                fields[2] = str(sandbox.root if pid == sandbox.member else sandbox.other)
                fields[19] = sandbox.births[min(count - 1, len(sandbox.births) - 1)]
                return str(pid) + ' (mock process) ' + ' '.join(fields)

            def read_bytes(self):
                if self.value.name != 'environ':
                    raise AssertionError('Only mocked environ reads permitted')
                pid = int(self.value.parent.name)
                if pid != sandbox.member:
                    raise AssertionError('Non-target environment read attempted')
                sandbox.boundary('environ.token-match', pid=pid, path=str(self))
                return ('HEAT_POINTER_PROCESS_TOKEN=' + sandbox.environment_token + '\0PRIVATE=' +
                        sandbox.private_environment + '\0').encode()

        self.fake_path = FakeProcPath
        self.cleanup = subject.LocalCleanup(self.receipt, self.token, self.budget, self.children)

    def fail(self, operation, error, *, terminate=False, after=None):
        self.failures.setdefault(operation, []).append((error, terminate, after))

    def boundary(self, operation, **context):
        self.trace.append(dict(operation=operation, **context))
        pending = self.failures.get(operation)
        if pending:
            error, terminate, after = pending.pop(0)
            if terminate:
                self.live = self.group = False
            if after is not None:
                after()
            raise error

    def child_poll(self):
        self.boundary('Popen.poll', pid=self.root)
        return None if self.live else 0

    def child_signal(self, sig):
        self.boundary('Popen.send_signal', pid=self.root, signal=int(sig))
        if self.send_exits:
            self.live = False

    def child_kill(self):
        self.boundary('Popen.kill', pid=self.root)
        self.live = False

    def child_wait(self, timeout):
        self.boundary('Popen.wait', pid=self.root, timeout=timeout)
        self.live = False
        return 0

    def killpg(self, pgid, sig):
        if pgid != self.root or sig != 0:
            raise AssertionError('Only own registered group zero-signal probe is allowed')
        self.boundary('group.probe', pid=pgid)
        if not self.group:
            raise ProcessLookupError(errno.ESRCH, 'synthetic group absent')

    def pidfd_open(self, pid):
        if pid not in (self.root, self.member):
            raise AssertionError('pidfd requested for an unexpected PID')
        self.boundary('pidfd.open', pid=pid)
        return self.descriptor

    def fd_signal(self, fd, sig):
        if fd != self.descriptor:
            raise AssertionError('Wrong descriptor')
        self.boundary('pidfd.send_signal', pid=self.member, fd=fd, signal=int(sig))
        if self.signal_ends_group:
            self.group = self.live = False

    def close(self, fd):
        self.boundary('pidfd.close', fd=fd)

    def poll_create(self):
        self.boundary('poll.create')
        return self.poller

    def poll_wait(self, timeout):
        if timeout != 0:
            raise AssertionError('Unexpected blocking poll')
        self.boundary('poll.wait')
        return self.poll_events

    def monotonic(self):
        self.tick += .1
        return self.tick

    def get_budget(self, amount, reserve):
        self.boundary('budget', amount=amount, reserve=reserve)
        return self.interval_budget if amount == 3 else 1

    def __enter__(self):
        self.patches = mock.patch.multiple(subject, Path=self.fake_path, os=self.os,
            select=self.fake_select, signal=self.fake_signal, time=self.fake_time)
        self.patches.start()
        return self

    def __exit__(self, kind, value, traceback):
        self.patches.stop()
        CASES.append(dict(name=self.name, receipt=self.receipt, operations=self.trace,
            process_calls=[str(c) for c in self.process.mock_calls],
            exception=None if kind is None else kind.__name__))


class CleanupTests(unittest.TestCase):
    def assert_denied(self, sandbox, operation=None, code=None):
        self.assertTrue(sandbox.receipt['cleanup_errors'])
        rejected = [e for e in sandbox.receipt['cleanup_events'] if e['disposition'] == 'DENY']
        self.assertTrue(rejected)
        if operation is not None:
            rejected = [e for e in rejected if e['operation'] == operation]
            self.assertTrue(rejected, sandbox.receipt)
        for event in rejected:
            for field in ('phase', 'pid', 'path', 'errno', 'traceback', 'operation', 'exception_type'):
                self.assertIn(field, event)
            self.assertTrue(event['phase'])
            self.assertIn('Traceback (most recent call last)', event['traceback'])
            if event['operation'] == 'stat.read':
                self.assertEqual(event['pid'], sandbox.member)
                self.assertEqual(event['path'], '/proc/%d/stat' % sandbox.member)
            elif event['operation'] == 'environ.token-match':
                self.assertEqual(event['pid'], sandbox.member)
                self.assertEqual(event['path'], '/proc/%d/environ' % sandbox.member)
            elif event['operation'] == 'proc.list':
                self.assertEqual(event['path'], '/proc')
            elif event['operation'] not in ('poll.create', 'poll.register', 'poll.wait', 'sleep', 'budget'):
                self.assertIn(event['pid'], (sandbox.root, sandbox.member))
        if code is not None:
            self.assertTrue(any(e['errno'] == code for e in rejected))
        serialized = json.dumps(sandbox.receipt)
        self.assertNotIn(sandbox.token, serialized)
        self.assertNotIn(sandbox.private_environment, serialized)

    def assert_direct_recovery(self, sandbox):
        sandbox.process.kill.assert_called_once_with()
        sandbox.process.wait.assert_called_once()
        self.assertFalse(sandbox.live)

    def test_normal_authenticated_stop_and_non_target_skip(self):
        with Sandbox('normal_authenticated_stop_and_non_target_skip') as s:
            s.entries = ['self', str(s.other), str(s.member)]
            s.cleanup.stop(s.process, 'Backend')
            self.assertFalse(s.receipt['cleanup_errors'])
            s.fake_signal.pidfd_send_signal.assert_called_once_with(s.descriptor, signal.SIGTERM)
            s.os.close.assert_called_once_with(s.descriptor)
            self.assertEqual([x['pid'] for x in s.trace if x['operation'] == 'environ.token-match'], [s.member])
            self.assertTrue(any(e['disposition'] == 'EXIT_CONFIRMED' for e in s.receipt['cleanup_events']))

    def test_permissions_at_primary_operations_never_become_exit(self):
        operations = {'Popen.poll': 'Popen.poll', 'Popen.send_signal': 'Popen.send_signal',
            'group.probe': 'group.probe', 'proc.list': 'proc.list', 'budget': 'budget',
            'stat.discovery': 'stat.read', 'pidfd.open': 'pidfd.open', 'stat.bind': 'stat.read',
            'environ.token-match': 'environ.token-match', 'stat.presignal': 'stat.read',
            'pidfd.send_signal': 'pidfd.send_signal', 'pidfd.close': 'pidfd.close'}
        for operation, logged in operations.items():
            for kind, code in (('PermissionError', None), ('EACCES', errno.EACCES), ('EPERM', errno.EPERM)):
                with self.subTest(operation=operation, kind=kind), Sandbox(operation + '_' + kind) as s:
                    s.send_exits = False
                    s.signal_ends_group = False
                    error = PermissionError('synthetic permission refusal') if code is None else PermissionError(code, 'synthetic permission refusal')
                    s.fail(operation, error)
                    s.cleanup.stop(s.process, 'Backend')
                    self.assert_denied(s, logged, code)
                    self.assert_direct_recovery(s)
                    self.assertTrue(s.receipt['cleanup_errors'])
                    if operation not in ('pidfd.send_signal', 'pidfd.close'):
                        s.fake_signal.pidfd_send_signal.assert_not_called()
                    for event in s.receipt['cleanup_events']:
                        if event['exception_type'] == 'PermissionError':
                            self.assertEqual(event['disposition'], 'DENY')

    def test_permission_cannot_be_washed_by_later_exit(self):
        for api in ('open', 'probe', 'stop'):
            for code in (errno.EACCES, errno.EPERM):
                with self.subTest(api=api, code=code), Sandbox('late_exit_' + api + '_' + str(code)) as s:
                    operation = {'open': 'pidfd.open', 'probe': 'group.probe', 'stop': 'Popen.send_signal'}[api]
                    s.fail(operation, PermissionError(code, 'synthetic refusal before exit'), terminate=True)
                    if api == 'stop':
                        s.cleanup.stop(s.process, 'Backend')
                    else:
                        with self.assertRaises(subject.CleanupDenied):
                            (s.cleanup.open_child_pidfd if api == 'open' else s.cleanup.group_alive)(s.process)
                    self.assert_denied(s, operation, code)
                    self.assertEqual(s.process.poll(), 0)
                    self.assertTrue(s.receipt['cleanup_errors'])

    def test_foreign_process_all_apis_refused_before_syscall(self):
        for api in ('open', 'probe', 'stop'):
            with self.subTest(api=api), Sandbox('foreign_' + api, registered=False) as s:
                s.fail('pidfd.open', FileNotFoundError(errno.ENOENT, 'synthetic missing PID'))
                s.fail('group.probe', ProcessLookupError(errno.ESRCH, 'synthetic missing group'))
                if api == 'stop':
                    s.cleanup.stop(s.process, 'Foreign')
                else:
                    with self.assertRaises(subject.CleanupDenied):
                        (s.cleanup.open_child_pidfd if api == 'open' else s.cleanup.group_alive)(s.process)
                self.assert_denied(s, 'registered-child')
                s.os.pidfd_open.assert_not_called()
                s.os.killpg.assert_not_called()
                s.process.send_signal.assert_not_called()
                s.process.kill.assert_not_called()

    def test_registered_child_exit_accepts_only_missing(self):
        for api in ('open', 'probe'):
            for code in (errno.ENOENT, errno.ESRCH):
                with self.subTest(api=api, code=code), Sandbox('registered_exit_' + api + '_' + str(code)) as s:
                    s.live = False
                    op = 'pidfd.open' if api == 'open' else 'group.probe'
                    s.fail(op, OSError(code, 'synthetic gone'))
                    result = (s.cleanup.open_child_pidfd if api == 'open' else s.cleanup.group_alive)(s.process)
                    self.assertIs(result, subject.EXITED if api == 'open' else False)
                    self.assertFalse(s.receipt['cleanup_errors'])
                    self.assertEqual(s.receipt['cleanup_events'][-1]['termination_evidence']['kind'], 'registered-Popen-exit')

    def test_missing_without_child_exit_is_denied(self):
        for api in ('open', 'probe'):
            with self.subTest(api=api), Sandbox('live_child_missing_' + api) as s:
                op = 'pidfd.open' if api == 'open' else 'group.probe'
                s.fail(op, ProcessLookupError(errno.ESRCH, 'synthetic missing'))
                with self.assertRaises(subject.CleanupDenied):
                    (s.cleanup.open_child_pidfd if api == 'open' else s.cleanup.group_alive)(s.process)
                self.assert_denied(s, op, errno.ESRCH)

    def test_mismatched_exception_type_and_errno_cannot_wash_denial(self):
        variants = [('FileNotFoundError_EACCES', FileNotFoundError, errno.EACCES),
                    ('FileNotFoundError_EPERM', FileNotFoundError, errno.EPERM),
                    ('FileNotFoundError_EIO', FileNotFoundError, errno.EIO),
                    ('PermissionError_ENOENT', PermissionError, errno.ENOENT),
                    ('PermissionError_ESRCH', PermissionError, errno.ESRCH)]
        for api in ('open', 'probe', 'fd-signal'):
            for name, error_type, code in variants:
                with self.subTest(api=api, name=name), Sandbox('mismatched_' + api + '_' + name) as s:
                    op = {'open': 'pidfd.open', 'probe': 'group.probe', 'fd-signal': 'pidfd.send_signal'}[api]
                    s.fail(op, error_type(code, 'synthetic exception type/errno mismatch'), terminate=True)
                    if api == 'fd-signal':
                        s.cleanup.stop(s.process, 'Backend')
                    else:
                        with self.assertRaises(subject.CleanupDenied):
                            (s.cleanup.open_child_pidfd if api == 'open' else s.cleanup.group_alive)(s.process)
                    self.assert_denied(s, op, code)
                    event = next(e for e in s.receipt['cleanup_events'] if e['operation'] == op)
                    self.assertEqual(event['disposition'], 'DENY')
                    self.assertNotIn('termination_evidence', event)
                    s.poll_factory.assert_not_called()

    def test_unknown_or_unauthenticated_disappearance_is_denied(self):
        for operation in ('stat.discovery', 'pidfd.open', 'stat.bind', 'environ.token-match', 'stat.presignal'):
            for code in (errno.ENOENT, errno.ESRCH):
                with self.subTest(operation=operation, code=code), Sandbox('unauthenticated_' + operation + '_' + str(code)) as s:
                    s.send_exits = False
                    s.poll_events = [(s.descriptor, select.POLLIN)]
                    s.fail(operation, OSError(code, 'synthetic disappeared before complete authentication'))
                    s.cleanup.stop(s.process, 'Backend')
                    self.assert_denied(s, code=code)
                    s.fake_signal.pidfd_send_signal.assert_not_called()
                    s.poll_factory.assert_not_called()
                    self.assert_direct_recovery(s)

    def test_birth_change_and_token_mismatch_refuse_member_signal(self):
        for kind in ('birth.bind', 'birth.presignal', 'token'):
            with self.subTest(kind=kind), Sandbox(kind) as s:
                s.send_exits = False
                if kind == 'birth.bind':
                    s.births = ['700', '701']
                elif kind == 'birth.presignal':
                    s.births = ['700', '700', '701']
                else:
                    s.environment_token = 'unrelated-synthetic-token'
                s.cleanup.stop(s.process, 'Backend')
                self.assert_denied(s, {'birth.bind': 'birth.check', 'birth.presignal': 'birth.recheck', 'token': 'token.check'}[kind])
                s.fake_signal.pidfd_send_signal.assert_not_called()
                s.poll_factory.assert_not_called()
                s.os.close.assert_called_once_with(s.descriptor)
                self.assert_direct_recovery(s)

    def test_authenticated_pidfd_missing_signal_with_pollin_confirms_exit(self):
        for code in (errno.ENOENT, errno.ESRCH):
            with self.subTest(code=code), Sandbox('authenticated_fd_exit_' + str(code)) as s:
                s.fail('pidfd.send_signal', OSError(code, 'synthetic authenticated process exited'), terminate=True)
                s.cleanup.stop(s.process, 'Backend')
                self.assertFalse(s.receipt['cleanup_errors'])
                event = next(e for e in s.receipt['cleanup_events'] if e['operation'] == 'pidfd.send_signal')
                self.assertEqual(event['disposition'], 'EXIT_CONFIRMED')
                self.assertEqual(event['termination_evidence']['kind'], 'authenticated-pidfd-exit')
                self.assertEqual(event['termination_evidence']['identity'], [s.root, '700'])
                self.assertEqual(s.stat_counts[s.member], 3)

    def test_pidfd_poll_error_invalid_or_no_event_rejected(self):
        cases = {'none': [], 'POLLERR': [(57, select.POLLERR)], 'POLLNVAL': [(57, select.POLLNVAL)],
            'POLLIN_ERR': [(57, select.POLLIN | select.POLLERR)], 'POLLIN_NVAL': [(57, select.POLLIN | select.POLLNVAL)],
            'wrong_fd': [(58, select.POLLIN)], 'multiple': [(57, select.POLLIN), (58, select.POLLIN)]}
        for name, events in cases.items():
            with self.subTest(name=name), Sandbox('invalid_poll_' + name) as s:
                s.send_exits = False
                s.poll_events = events
                s.fail('pidfd.send_signal', ProcessLookupError(errno.ESRCH, 'synthetic missing'))
                s.cleanup.stop(s.process, 'Backend')
                self.assert_denied(s, 'pidfd.send_signal', errno.ESRCH)
                self.assert_direct_recovery(s)

    def test_exit_evidence_queries_cannot_hide_errors(self):
        for operation in ('poll.create', 'poll.register', 'poll.wait'):
            for code in (errno.EACCES, errno.EPERM):
                with self.subTest(operation=operation, code=code), Sandbox('proof_error_' + operation + '_' + str(code)) as s:
                    s.send_exits = False
                    s.fail('pidfd.send_signal', ProcessLookupError(errno.ESRCH, 'synthetic missing'))
                    s.fail(operation, PermissionError(code, 'synthetic evidence denied'))
                    s.cleanup.stop(s.process, 'Backend')
                    self.assert_denied(s, operation, code)
                    event = next(e for e in s.receipt['cleanup_events'] if e['operation'] == 'pidfd.send_signal')
                    self.assertEqual(event['disposition'], 'DENY')
                    self.assertIn('exit_evidence_error', event)
                    self.assert_direct_recovery(s)

    def test_registered_child_proof_query_error_is_not_exit(self):
        with Sandbox('registered_child_proof_query_error') as s:
            s.fail('pidfd.open', ProcessLookupError(errno.ESRCH, 'synthetic missing'))
            s.fail('Popen.poll', PermissionError(errno.EACCES, 'synthetic child evidence denied'))
            with self.assertRaises(subject.CleanupDenied):
                s.cleanup.open_child_pidfd(s.process)
            self.assert_denied(s, 'Popen.poll', errno.EACCES)
            self.assertEqual(s.receipt['cleanup_events'][-1]['disposition'], 'DENY')

    def test_fallback_permission_errors_remain_structured(self):
        for operation in ('Popen.kill', 'Popen.wait'):
            for code in (errno.EACCES, errno.EPERM):
                with self.subTest(operation=operation, code=code), Sandbox('fallback_' + operation + '_' + str(code)) as s:
                    s.send_exits = False
                    s.fail('proc.list', PermissionError(errno.EACCES, 'synthetic primary inspection denied'))
                    s.fail(operation, PermissionError(code, 'synthetic fallback denied'), terminate=True)
                    s.cleanup.stop(s.process, 'Backend')
                    self.assert_denied(s, operation, code)
                    self.assertTrue(any(e['phase'] == 'fallback' for e in s.receipt['cleanup_events']))
                    self.assertTrue(s.receipt['cleanup_errors'])
                    s.process.kill.assert_called_once()

    def test_sleep_and_polling_are_mocked_and_failure_is_retained(self):
        with Sandbox('sleep_permission') as s:
            s.send_exits = False
            s.signal_ends_group = False
            s.interval_budget = 1
            s.fail('sleep', PermissionError(errno.EPERM, 'synthetic sleep failure'))
            s.cleanup.stop(s.process, 'Backend')
            self.assert_denied(s, 'sleep', errno.EPERM)
            s.fake_time.sleep.assert_called_once_with(.05)
            self.assert_direct_recovery(s)

    def test_normal_open_and_live_group_and_none_stop(self):
        with Sandbox('normal_open_live_group_none') as s:
            self.assertEqual(s.cleanup.open_child_pidfd(s.process), s.descriptor)
            self.assertTrue(s.cleanup.group_alive(s.process))
            s.cleanup.stop(None, 'None')
            self.assertFalse(s.receipt['cleanup_errors'])


def main():
    source_before = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    stream = io.StringIO()
    result = unittest.TextTestRunner(stream=stream, verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(CleanupTests))
    source_after = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    # Reuse ArchVisual's output policy; keep reports outside maintained source.
    path_spec = importlib.util.spec_from_file_location('archvisual_fixture_paths', HERE.parent / 'paths.py')
    path_module = importlib.util.module_from_spec(path_spec)
    path_spec.loader.exec_module(path_module)
    fixtures = path_module.output_root() / 'heat_local_cleanup_fixtures'
    fixtures.mkdir(parents=True, exist_ok=True)
    number = 1
    while (fixtures / ('run-%02d.json' % number)).exists():
        number += 1
    output = fixtures / ('run-%02d.json' % number)
    report = dict(scope='Mock-only cleanup evidence fixtures; no real process/proc/signal/pidfd/poll/sleep/SSH/browser/service/native',
        command='python3 -B ' + str(Path(__file__).resolve()), cwd=str(Path.cwd()),
        executable=sys.executable, python=sys.version, source_sha256_before=source_before,
        source_sha256_after=source_after, source_unchanged=source_before == source_after,
        test_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        tests_run=result.testsRun, fixture_cases=len(CASES), failures=len(result.failures), errors=len(result.errors),
        success=result.wasSuccessful() and source_before == source_after, unittest_output=stream.getvalue(), cases=CASES)
    with output.open('x') as handle:
        json.dump(report, handle, indent=2)
        handle.write('\n')
    print(stream.getvalue(), end='')
    print(json.dumps({k: report[k] for k in ('scope', 'executable', 'tests_run', 'fixture_cases', 'failures', 'errors', 'source_unchanged', 'success')}))
    print('Evidence:', output)
    return 0 if report['success'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
