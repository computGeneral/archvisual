"""Backend direct-child cleanup tests; every process/system boundary is mocked."""
import errno
import hashlib
import importlib.util
import io
import json
from pathlib import Path, PurePosixPath
import select
import signal
import subprocess
import sys
import types
import unittest
from unittest import mock

HERE = Path(__file__).parent
SOURCE = HERE / 'local_cleanup.py'
spec = importlib.util.spec_from_file_location('backend_cleanup_subject', SOURCE)
subject = importlib.util.module_from_spec(spec)
spec.loader.exec_module(subject)
CASES = []


class BackendSandbox:
    owner = 30000
    pid = 41000
    descendant = 41001
    outsider = 42000
    fd = 57
    descendant_fd = 58

    def __init__(self, name, registered=True):
        self.name = name
        self.receipt = {}
        self.token = 'backend-mock-secret-token'
        self.private = 'backend-mock-private-environment'
        self.current_owner = self.owner
        self.identities = {
            self.pid: dict(pid=self.pid, ppid=self.owner, pgid=self.pid, startticks=700),
            self.descendant: dict(pid=self.descendant, ppid=self.pid, pgid=self.pid, startticks=701),
            self.outsider: dict(pid=self.outsider, ppid=1, pgid=self.outsider, startticks=702)}
        self.stat_sequences = {}
        self.stat_counts = {}
        self.failures = {}
        self.trace = []
        self.entries = [self.pid]
        self.descendant_alive = False
        self.descendant_exits_on_signal = True
        self.environment_matches = True
        self.root_environment_error = PermissionError(errno.EACCES, 'synthetic root environment denied')
        self.clock = 0.0
        self.wait_outcomes = []
        self.wait_durations = []
        self.budget_scale = 1.0
        self.p = mock.Mock(name='supervisor_created_backend_Popen')
        self.p.pid = self.pid
        self.p.returncode = None
        self.p.poll.side_effect = self.poll_child
        self.p.wait.side_effect = self.wait_child
        self.p.send_signal.side_effect = lambda sig: self.hit('Popen.send_signal', pid=self.p.pid, signal=int(sig))
        self.p.kill.side_effect = self.kill_child
        self.children = [self.p] if registered else []
        self.os = types.SimpleNamespace(getpid=mock.Mock(side_effect=self.getpid),
            pidfd_open=mock.Mock(side_effect=self.open_fd), close=mock.Mock(side_effect=self.close_fd),
            killpg=mock.Mock(side_effect=self.probe_group))
        self.signals = types.SimpleNamespace(SIGTERM=signal.SIGTERM, SIGKILL=signal.SIGKILL,
            Signals=signal.Signals, pidfd_send_signal=mock.Mock(side_effect=self.signal_fd))
        self.poller = mock.Mock(name='mock_pidfd_poller')
        self.poller.register.side_effect = lambda fd, mask: self.hit('poll.register', descriptor=fd, mask=mask)
        self.poller.poll.side_effect = self.poll_fd
        self.polls = types.SimpleNamespace(POLLIN=select.POLLIN, POLLERR=select.POLLERR,
            POLLNVAL=select.POLLNVAL, poll=mock.Mock(side_effect=self.create_poller))
        self.times = types.SimpleNamespace(monotonic=mock.Mock(side_effect=self.monotonic),
                                          sleep=mock.Mock(side_effect=self.sleep))
        self.budget = mock.Mock(side_effect=self.get_budget)
        self.subprocess = types.SimpleNamespace(TimeoutExpired=subprocess.TimeoutExpired,
            Popen=mock.Mock(side_effect=AssertionError('Creating a process is forbidden')))
        outer = self

        class Proc:
            def __init__(self, *parts):
                self.value = PurePosixPath(*parts)
                if self.value != PurePosixPath('/proc') and PurePosixPath('/proc') not in self.value.parents:
                    raise AssertionError('Unexpected subject filesystem access')

            def __str__(self):
                return str(self.value)

            @property
            def name(self):
                return self.value.name

            def __truediv__(self, item):
                return Proc(str(self.value / item))

            def iterdir(self):
                outer.hit('proc.list', path=str(self.value))
                return [Proc('/proc', str(pid)) for pid in outer.entries]

            def read_text(self):
                if self.value.name != 'stat':
                    raise AssertionError('Unmocked text read')
                pid = int(self.value.parent.name)
                outer.stat_counts[pid] = outer.stat_counts.get(pid, 0) + 1
                outer.hit('stat.read', pid=pid, path=str(self.value), count=outer.stat_counts[pid])
                if pid == outer.pid and outer.p.returncode is not None:
                    raise FileNotFoundError(errno.ENOENT, 'synthetic reaped process')
                sequence = outer.stat_sequences.get(pid)
                record = sequence.pop(0) if sequence else outer.identities[pid]
                if isinstance(record, BaseException):
                    raise record
                fields = ['0'] * 20
                fields[1] = str(record['ppid'])
                fields[2] = str(record['pgid'])
                fields[19] = str(record['startticks'])
                return str(record['pid']) + ' (mock backend worker) ' + ' '.join(fields)

            def read_bytes(self):
                if self.value.name != 'environ':
                    raise AssertionError('Unmocked binary read')
                pid = int(self.value.parent.name)
                outer.hit('environ.read', pid=pid, path=str(self.value))
                if pid == outer.pid:
                    raise outer.root_environment_error
                if pid != outer.descendant:
                    raise AssertionError('Non-target group environment was accessed')
                token = outer.token if outer.environment_matches else 'unrelated-token'
                return ('HEAT_POINTER_PROCESS_TOKEN=' + token + '\0PRIVATE=' + outer.private + '\0').encode()

        self.path = Proc
        self.owned_pidfds = []
        self.cleanup = subject.LocalCleanup(self.receipt, self.token, self.budget, self.children,
                                            owned_pidfds=self.owned_pidfds)

    def fail(self, operation, error, action=None):
        self.failures.setdefault(operation, []).append((error, action))

    def hit(self, operation, **context):
        self.trace.append(dict(operation=operation, **context))
        if self.failures.get(operation):
            error, action = self.failures[operation].pop(0)
            if action is not None:
                action()
            raise error

    def getpid(self):
        self.hit('getpid')
        return self.current_owner

    def open_fd(self, pid):
        self.hit('pidfd.open', pid=pid)
        if pid == self.pid:
            return self.fd
        if pid == self.descendant:
            return self.descendant_fd
        raise AssertionError('Unexpected pidfd target')

    def close_fd(self, fd):
        self.hit('pidfd.close', descriptor=fd)

    def signal_fd(self, fd, sig):
        if fd not in (self.fd, self.descendant_fd):
            raise AssertionError('Signal for unauthenticated descriptor')
        self.hit('pidfd.signal', descriptor=fd, signal=int(sig))
        if fd == self.descendant_fd and self.descendant_exits_on_signal:
            self.descendant_alive = False

    def probe_group(self, pid, sig):
        if pid != self.pid or sig != 0:
            raise AssertionError('Only registered group zero-signal probes are allowed')
        self.hit('group.probe', pid=pid)
        if self.p.returncode is not None and not self.descendant_alive:
            raise ProcessLookupError(errno.ESRCH, 'synthetic group has exited')

    def poll_child(self):
        self.hit('Popen.poll', pid=self.p.pid)
        return self.p.returncode

    def wait_child(self, timeout):
        if not 0 < timeout <= 3:
            raise AssertionError('Wait must stay inside the original 3-second phase budget')
        self.hit('Popen.wait', pid=self.p.pid, timeout=timeout)
        self.wait_durations.append(timeout)
        outcome = self.wait_outcomes.pop(0) if self.wait_outcomes else 'exit'
        if outcome == 'timeout':
            self.clock += timeout
            raise subprocess.TimeoutExpired('mock-backend-command', timeout)
        if isinstance(outcome, BaseException):
            raise outcome
        self.p.returncode = 0
        self.clock += min(.01, timeout)
        return 0

    def kill_child(self):
        self.hit('Popen.kill', pid=self.p.pid)
        self.p.returncode = 0

    def monotonic(self):
        self.clock += .01
        return self.clock

    def sleep(self, seconds):
        self.hit('sleep', seconds=seconds)
        self.clock += seconds

    def get_budget(self, amount, reserve):
        self.hit('budget', amount=amount, reserve=reserve)
        return amount * self.budget_scale

    def create_poller(self):
        self.hit('poll.create')
        return self.poller

    def poll_fd(self, timeout):
        if timeout != 0:
            raise AssertionError('No blocking pidfd poll')
        self.hit('poll.wait')
        return [(self.descendant_fd, select.POLLIN)]

    def register(self):
        return self.cleanup.open_backend_pidfd(self.p)

    def __enter__(self):
        self.patch = mock.patch.multiple(subject, Path=self.path, os=self.os, signal=self.signals,
            select=self.polls, time=self.times, subprocess=self.subprocess)
        self.patch.start()
        return self

    def __exit__(self, kind, value, traceback):
        self.patch.stop()
        CASES.append(dict(name=self.name, receipt=self.receipt, operations=self.trace,
            process_calls=[str(c) for c in self.p.mock_calls], exception=None if kind is None else kind.__name__))


class BackendCleanupTests(unittest.TestCase):
    def denied(self, s, operation=None):
        self.assertTrue(s.receipt['cleanup_errors'])
        events = [e for e in s.receipt['cleanup_events'] if e['disposition'] == 'DENY']
        self.assertTrue(events)
        if operation:
            self.assertTrue(any(e['operation'] == operation for e in events), s.receipt)
        for event in events:
            for name in ('phase', 'pid', 'path', 'errno', 'traceback', 'operation'):
                self.assertIn(name, event)
            self.assertIn('Traceback (most recent call last)', event['traceback'])
        text = json.dumps(s.receipt)
        self.assertNotIn(s.token, text)
        self.assertNotIn(s.private, text)

    def no_plain_child_signals(self, s):
        s.p.send_signal.assert_not_called()
        s.p.kill.assert_not_called()

    def test_registration_checks_order_and_holds_fd(self):
        with BackendSandbox('registration_order_and_held_fd') as s:
            self.assertEqual(s.register(), s.fd)
            operations = [e['operation'] for e in s.trace]
            self.assertEqual([x for x in operations if x in ('stat.read', 'pidfd.open')], ['stat.read', 'pidfd.open', 'stat.read'])
            self.assertEqual(s.cleanup.backend['identity'], s.identities[s.pid])
            self.assertIs(s.cleanup.backend['process'], s.p)
            self.assertEqual(s.owned_pidfds, [s.fd])
            s.os.close.assert_not_called()
            s.signals.pidfd_send_signal.assert_not_called()

    def test_duplicate_registration_retains_original_record_and_fd(self):
        with BackendSandbox('duplicate_registration') as s:
            s.register()
            record = s.cleanup.backend
            with self.assertRaises(subject.CleanupDenied):
                s.register()
            self.denied(s, 'backend.creation-check')
            self.assertIs(s.cleanup.backend, record)
            s.os.pidfd_open.assert_called_once_with(s.pid)
            self.assertEqual(s.owned_pidfds, [s.fd])

    def test_owned_list_append_failures_preserve_single_final_close_ownership(self):
        for mode in ('before_append', 'after_append', 'before_append_close_denied'):
            with self.subTest(mode=mode), BackendSandbox('append_failure_' + mode) as s:
                class BrokenList(list):
                    def append(self, item):
                        if mode == 'after_append':
                            super().append(item)
                        raise MemoryError('synthetic ownership-list failure')
                s.owned_pidfds = BrokenList()
                s.cleanup.owned_pidfds = s.owned_pidfds
                if mode == 'before_append_close_denied':
                    s.fail('pidfd.close', PermissionError(errno.EPERM, 'synthetic unregistered close denied'))
                with self.assertRaises(subject.CleanupDenied):
                    s.register()
                self.denied(s, 'pidfd.open')
                self.assertIsNone(s.cleanup.backend)
                self.assertNotIn('backend_registration', s.receipt)
                if mode == 'after_append':
                    self.assertEqual(s.owned_pidfds, [s.fd])
                    s.os.close.assert_not_called()
                else:
                    self.assertEqual(s.owned_pidfds, [])
                    s.os.close.assert_called_once_with(s.fd)
                if mode == 'before_append_close_denied':
                    self.denied(s, 'pidfd.close-unregistered')

    def test_receipt_failure_and_interrupted_publication_grant_no_backend_record(self):
        for mode in ('receipt_failure', 'publication_interrupt'):
            with self.subTest(mode=mode), BackendSandbox(mode) as s:
                if mode == 'receipt_failure':
                    class BrokenReceipt(dict):
                        def __setitem__(self, key, value):
                            if key == 'backend_registration':
                                raise MemoryError('synthetic receipt publication failed')
                            super().__setitem__(key, value)
                    s.receipt = BrokenReceipt(s.receipt)
                    s.cleanup.receipt = s.receipt
                    expected = MemoryError
                else:
                    class InterruptedCleanup(subject.LocalCleanup):
                        def __setattr__(self, name, value):
                            super().__setattr__(name, value)
                            if name == 'backend' and value is not None:
                                raise KeyboardInterrupt('synthetic admission publication interrupted')
                    s.cleanup = InterruptedCleanup(s.receipt, s.token, s.budget, s.children,
                                                    owned_pidfds=s.owned_pidfds)
                    expected = KeyboardInterrupt
                with self.assertRaises(expected):
                    s.register()
                self.assertIsNone(s.cleanup.backend)
                self.assertNotIn('backend_registration', s.receipt)
                self.assertEqual(s.owned_pidfds, [s.fd])
                s.os.close.assert_not_called()
                s.signals.pidfd_send_signal.assert_not_called()

    def test_non_direct_wrong_group_wrong_pid_and_invalid_birth_rejected(self):
        for key, value in [('ppid', 999), ('pgid', 999), ('pid', 999), ('startticks', -1)]:
            with self.subTest(key=key), BackendSandbox('registration_reject_' + key) as s:
                s.identities[s.pid][key] = value
                with self.assertRaises(subject.CleanupDenied):
                    s.register()
                self.denied(s, 'backend.parent-birth-check')
                s.os.pidfd_open.assert_not_called()
                self.assertIsNone(s.cleanup.backend)

    def test_same_object_required_not_equal_object_or_same_numeric_pid(self):
        with BackendSandbox('unregistered_equal_object', registered=False) as s:
            other = mock.MagicMock(name='different_equal_Popen')
            other.pid = s.pid
            other.__eq__.return_value = True
            s.children.append(other)
            with self.assertRaises(subject.CleanupDenied):
                s.register()
            self.denied(s, 'backend.creation-check')
            s.os.pidfd_open.assert_not_called()

    def test_reaped_or_exited_during_registration_is_rejected(self):
        for when in ('before', 'between'):
            with self.subTest(when=when), BackendSandbox('reaped_' + when) as s:
                if when == 'before':
                    s.p.returncode = 0
                else:
                    calls = 0
                    def poll():
                        nonlocal calls
                        calls += 1
                        s.hit('Popen.poll', pid=s.pid)
                        if calls == 2:
                            s.p.returncode = 0
                        return s.p.returncode
                    s.p.poll.side_effect = poll
                with self.assertRaises(subject.CleanupDenied):
                    s.register()
                self.denied(s, 'backend.unreaped-child')
                self.assertIsNone(s.cleanup.backend)
                if when == 'between':
                    self.assertEqual(s.owned_pidfds, [s.fd])
                    s.os.close.assert_not_called()

    def test_failed_registration_keeps_fd_for_final_close_without_backend_authority(self):
        for key in ('startticks', 'ppid', 'pgid', 'pid'):
            with self.subTest(key=key), BackendSandbox('bind_changed_' + key) as s:
                first = dict(s.identities[s.pid])
                second = dict(first)
                second[key] += 1
                s.stat_sequences[s.pid] = [first, second]
                with self.assertRaises(subject.CleanupDenied):
                    s.register()
                self.denied(s, 'backend.bind-check')
                self.assertIsNone(s.cleanup.backend)
                self.assertNotIn('backend_registration', s.receipt)
                self.assertEqual(s.owned_pidfds, [s.fd])
                s.os.close.assert_not_called()
                s.signals.pidfd_send_signal.assert_not_called()

    def test_registration_permissions_and_failed_close_remain_denials(self):
        for operation in ('getpid', 'Popen.poll', 'stat.read', 'pidfd.open'):
            for code in (errno.EACCES, errno.EPERM):
                with self.subTest(operation=operation, code=code), BackendSandbox('register_permission_' + operation + '_' + str(code)) as s:
                    s.fail(operation, PermissionError(code, 'synthetic registration denied'))
                    with self.assertRaises(subject.CleanupDenied):
                        s.register()
                    self.denied(s)
                    self.assertIsNone(s.cleanup.backend)
                    s.signals.pidfd_send_signal.assert_not_called()
        with BackendSandbox('failed_bind_and_failed_close') as s:
            first = dict(s.identities[s.pid])
            s.stat_sequences[s.pid] = [first, FileNotFoundError(errno.ENOENT, 'synthetic bind missing')]
            s.fail('pidfd.close', PermissionError(errno.EACCES, 'synthetic close denied'))
            with self.assertRaises(subject.CleanupDenied):
                s.register()
            self.assertEqual(s.owned_pidfds, [s.fd])
            s.os.close.assert_not_called()
            with self.assertRaises(subject.CleanupDenied):
                s.cleanup.operation('Registered child', 'final', 'pidfd.close',
                    lambda: subject.os.close(s.fd), descriptor=s.fd)
            self.denied(s, 'backend.stat.read')
            self.denied(s, 'pidfd.close')
            self.assertIsNone(s.cleanup.backend)
            s.signals.pidfd_send_signal.assert_not_called()

    def test_registration_failure_does_not_skip_registered_child_fallback(self):
        with BackendSandbox('registration_failure_then_plain_fallback') as s:
            s.fail('pidfd.open', PermissionError(errno.EACCES, 'synthetic register fd denied'))
            with self.assertRaises(subject.CleanupDenied):
                s.register()
            s.fail('proc.list', PermissionError(errno.EPERM, 'synthetic inspection denied'))
            s.cleanup.stop(s.p, 'Backend')
            self.denied(s)
            s.p.kill.assert_called_once_with()
            s.p.wait.assert_called_once()
            self.assertTrue(s.receipt['cleanup_errors'])

    def test_normal_stop_uses_held_fd_and_skips_only_registered_root_environ(self):
        with BackendSandbox('normal_stop_with_descendant_and_other_group') as s:
            s.register()
            s.entries = [s.outsider, s.pid, s.descendant]
            s.descendant_alive = True
            s.cleanup.stop(s.p, 'arbitrary display label')
            self.assertFalse(s.receipt['cleanup_errors'], s.receipt)
            self.no_plain_child_signals(s)
            self.assertEqual(s.signals.pidfd_send_signal.call_args_list,
                [mock.call(s.fd, signal.SIGTERM), mock.call(s.descendant_fd, signal.SIGTERM)])
            self.assertEqual([e['pid'] for e in s.trace if e['operation'] == 'environ.read'], [s.descendant])
            self.assertTrue(s.receipt['backend_member_checks'])
            s.os.close.assert_called_once_with(s.descendant_fd)
            self.assertTrue(all(0 < t <= 3 for t in s.wait_durations))
            self.assertEqual(s.receipt['backend_waits'][0]['outcome'], 'EXITED')

    def test_fake_backend_label_does_not_grant_environment_exemption(self):
        with BackendSandbox('fake_backend_label') as s:
            s.cleanup.stop(s.p, 'Backend')
            self.denied(s, 'environ.token-match')
            self.assertIsNone(s.cleanup.backend)
            self.assertTrue(any(e['operation'] == 'environ.read' and e['pid'] == s.pid for e in s.trace))
            s.signals.pidfd_send_signal.assert_not_called()

    def test_changed_identity_denies_primary_signal_but_recovers_only_held_fd(self):
        for key in ('ppid', 'startticks', 'pgid', 'pid'):
            with self.subTest(key=key), BackendSandbox('changed_registered_' + key) as s:
                s.register()
                s.identities[s.pid] = dict(s.identities[s.pid], **{key: s.identities[s.pid][key] + 1})
                s.cleanup.stop(s.p, 'Backend')
                self.denied(s, 'backend.identity-check')
                s.signals.pidfd_send_signal.assert_called_once_with(s.fd, signal.SIGKILL)
                self.assertEqual(s.p.returncode, 0)
                self.assertEqual(s.stat_counts[s.pid], 3)
                self.no_plain_child_signals(s)
        with BackendSandbox('changed_Popen_pid') as s:
            s.register()
            s.p.pid += 1
            s.cleanup.stop(s.p, 'Backend')
            self.denied(s, 'backend.pid-check')
            s.signals.pidfd_send_signal.assert_not_called()

    def test_denied_stat_recovery_does_not_repeat_proc_or_environment_reads(self):
        with BackendSandbox('persistent_stat_denial_recovered_by_held_fd') as s:
            s.register()
            s.fail('stat.read', PermissionError(errno.EACCES, 'synthetic persistent stat denial'))
            s.fail('stat.read', PermissionError(errno.EACCES, 'synthetic persistent stat denial'))
            s.cleanup.stop(s.p, 'Backend')
            self.denied(s, 'backend.stat.read')
            self.assertEqual(s.stat_counts[s.pid], 3)
            self.assertEqual(len(s.failures['stat.read']), 1)
            self.assertFalse(any(e['operation'] == 'environ.read' for e in s.trace))
            s.signals.pidfd_send_signal.assert_called_once_with(s.fd, signal.SIGKILL)
            self.assertEqual(s.p.returncode, 0)
            self.no_plain_child_signals(s)

    def test_unowned_or_reaped_handle_cannot_be_used_for_recovery(self):
        for kind in ('unowned_fd', 'already_reaped', 'foreign_object', 'wrong_pid', 'wrong_owner'):
            with self.subTest(kind=kind), BackendSandbox('recovery_rejected_' + kind) as s:
                s.register()
                process = s.p
                if kind == 'unowned_fd':
                    s.owned_pidfds.clear()
                elif kind == 'already_reaped':
                    s.p.returncode = 0
                elif kind == 'foreign_object':
                    process = mock.Mock(name='other_Popen_same_numeric_pid')
                    process.pid = s.pid
                    process.returncode = None
                elif kind == 'wrong_pid':
                    s.p.pid += 1
                else:
                    s.current_owner += 1
                if kind == 'already_reaped':
                    s.cleanup.recover_backend_handle(process, 'Backend')
                    self.assertFalse(s.receipt['cleanup_errors'])
                else:
                    with self.assertRaises(subject.CleanupDenied):
                        s.cleanup.recover_backend_handle(process, 'Backend')
                    self.denied(s)
                s.signals.pidfd_send_signal.assert_not_called()

    def test_fork_owner_and_removed_registered_object_are_rejected(self):
        for kind in ('fork_owner', 'removed_object'):
            with self.subTest(kind=kind), BackendSandbox(kind) as s:
                s.register()
                if kind == 'fork_owner':
                    s.current_owner += 1
                else:
                    s.children.clear()
                s.cleanup.stop(s.p, 'Backend')
                self.denied(s, 'backend.owner-check' if kind == 'fork_owner' else 'registered-child')
                s.signals.pidfd_send_signal.assert_not_called()
                self.no_plain_child_signals(s)

    def test_group_member_rechecks_birth_parent_and_reaped_state(self):
        for kind in ('birth', 'parent', 'reaped'):
            with self.subTest(kind=kind), BackendSandbox('member_recheck_' + kind) as s:
                s.register()
                saved = (s.pid, '700')
                if kind == 'birth':
                    saved = (s.pid, '701')
                elif kind == 'parent':
                    s.identities[s.pid] = dict(s.identities[s.pid], ppid=999)
                else:
                    s.p.returncode = 0
                with self.assertRaises(subject.CleanupDenied):
                    s.cleanup.backend_group_member(s.p, s.pid, saved, 'Backend', 'SIGTERM')
                self.denied(s)
                self.assertFalse(any(e['operation'] == 'environ.read' for e in s.trace))
                s.signals.pidfd_send_signal.assert_not_called()

    def test_term_timeout_only_escalates_kill_and_waits_remain_bounded(self):
        with BackendSandbox('term_timeout_then_kill_exit') as s:
            s.register()
            s.wait_outcomes = ['timeout', 'exit']
            s.cleanup.stop(s.p, 'Backend')
            self.assertFalse(s.receipt['cleanup_errors'], s.receipt)
            self.assertEqual(s.signals.pidfd_send_signal.call_args_list,
                [mock.call(s.fd, signal.SIGTERM), mock.call(s.fd, signal.SIGKILL)])
            self.assertEqual([w['outcome'] for w in s.receipt['backend_waits']], ['STILL_RUNNING', 'EXITED'])
            self.assertEqual(s.receipt['backend_waits'][0]['next_action'], 'SIGKILL')
            self.assertTrue(all(0 < t <= 3 for t in s.wait_durations))
            self.no_plain_child_signals(s)

    def test_wait_rejects_unowned_process_or_owner_before_Popen_wait(self):
        for kind in ('not_registered_backend', 'wrong_owner', 'foreign_object', 'wrong_pid'):
            with self.subTest(kind=kind), BackendSandbox('wait_rejected_' + kind) as s:
                process = s.p
                if kind != 'not_registered_backend':
                    s.register()
                if kind == 'wrong_owner':
                    s.current_owner += 1
                elif kind == 'foreign_object':
                    process = mock.Mock(name='foreign_wait_Popen')
                    process.pid = s.pid
                elif kind == 'wrong_pid':
                    s.p.pid += 1
                with self.assertRaises(subject.CleanupDenied):
                    s.cleanup.wait_backend(process, 'Backend', 'SIGTERM', 3)
                self.denied(s)
                process.wait.assert_not_called()

    def test_wait_invalid_budget_and_invalid_return_do_not_record_exit(self):
        for kind in ('zero_budget', 'none_result', 'mismatched_result', 'noninteger_result'):
            with self.subTest(kind=kind), BackendSandbox('wait_invalid_' + kind) as s:
                s.register()
                timeout = 0 if kind == 'zero_budget' else 3
                if kind != 'zero_budget':
                    s.p.returncode = 0
                    answer = {'none_result': None, 'mismatched_result': 1, 'noninteger_result': '0'}[kind]
                    s.p.wait.side_effect = lambda timeout: answer
                with self.assertRaises(subject.CleanupDenied):
                    s.cleanup.wait_backend(s.p, 'Backend', 'SIGTERM', timeout)
                self.denied(s)
                self.assertFalse(any(w['outcome'] == 'EXITED' for w in s.receipt.get('backend_waits', [])))

    def test_kill_timeout_is_denied_even_after_fallback_eventual_exit(self):
        with BackendSandbox('kill_timeout_then_fallback_exit') as s:
            s.register()
            s.wait_outcomes = ['timeout', 'timeout', 'exit']
            s.cleanup.stop(s.p, 'Backend')
            self.denied(s, 'backend.Popen.wait')
            self.assertEqual(s.receipt['backend_waits'][1]['next_action'], 'DENY')
            self.assertEqual(s.p.returncode, 0)
            self.assertEqual(s.signals.pidfd_send_signal.call_args_list,
                [mock.call(s.fd, signal.SIGTERM), mock.call(s.fd, signal.SIGKILL), mock.call(s.fd, signal.SIGKILL)])
            self.assertTrue(all(0 < t <= 3 for t in s.wait_durations))
            self.no_plain_child_signals(s)

    def test_backend_permission_errors_are_not_erased_by_exit_or_fallback(self):
        for operation in ('getpid', 'stat.read', 'pidfd.signal', 'Popen.wait', 'group.probe'):
            for code in (errno.EACCES, errno.EPERM):
                with self.subTest(operation=operation, code=code), BackendSandbox('cleanup_permission_' + operation + '_' + str(code)) as s:
                    s.register()
                    s.fail(operation, PermissionError(code, 'synthetic backend cleanup denied'))
                    s.cleanup.stop(s.p, 'Backend')
                    self.denied(s)
                    self.assertTrue(s.receipt['cleanup_errors'])
                    self.no_plain_child_signals(s)
        with BackendSandbox('fd_permission_then_exit') as s:
            s.register()
            s.fail('pidfd.signal', PermissionError(errno.EACCES, 'synthetic fd denied'),
                   action=lambda: setattr(s.p, 'returncode', 0))
            s.cleanup.stop(s.p, 'Backend')
            self.denied(s, 'backend.pidfd.send_signal')
            self.assertEqual(s.p.returncode, 0)
            self.assertTrue(all(e['disposition'] == 'DENY' for e in s.receipt['cleanup_events']
                                if e['exception_type'] == 'PermissionError'))

    def test_backend_missing_requires_registered_exit_proof(self):
        for operation in ('stat.read', 'pidfd.signal'):
            for exited in (False, True):
                with self.subTest(operation=operation, exited=exited), BackendSandbox('backend_missing_' + operation + '_' + str(exited)) as s:
                    s.register()
                    action = (lambda: setattr(s.p, 'returncode', 0)) if exited else None
                    s.fail(operation, ProcessLookupError(errno.ESRCH, 'synthetic direct child missing'), action=action)
                    s.cleanup.stop(s.p, 'Backend')
                    if exited:
                        self.assertFalse(s.receipt['cleanup_errors'], s.receipt)
                        self.assertTrue(any(e['disposition'] == 'EXIT_CONFIRMED' for e in s.receipt['cleanup_events']))
                    else:
                        self.denied(s)

    def test_descendant_token_failure_and_residual_group_remain_denied(self):
        with BackendSandbox('descendant_bad_token') as s:
            s.register()
            s.entries = [s.pid, s.descendant]
            s.descendant_alive = True
            s.environment_matches = False
            s.cleanup.stop(s.p, 'Backend')
            self.denied(s, 'token.check')
            self.assertFalse(any(c.args[0] == s.descendant_fd for c in s.signals.pidfd_send_signal.call_args_list))
        with BackendSandbox('bounded_wait_leaves_descendant') as s:
            s.register()
            s.entries = [s.pid, s.descendant]
            s.descendant_alive = True
            s.descendant_exits_on_signal = False
            s.cleanup.stop(s.p, 'Backend')
            self.denied(s, 'group-empty')
            self.assertTrue(s.descendant_alive)
            self.assertEqual(s.p.returncode, 0)
            self.assertTrue(all(0 < t <= 3 for t in s.wait_durations))

    def test_final_held_fd_close_boundary_denied_without_real_close(self):
        with BackendSandbox('held_fd_final_close_failure') as s:
            s.register()
            s.cleanup.stop(s.p, 'Backend')
            self.assertFalse(s.receipt['cleanup_errors'])
            s.fail('pidfd.close', PermissionError(errno.EPERM, 'synthetic final close denied'))
            with self.assertRaises(subject.CleanupDenied):
                s.cleanup.operation('Registered child', 'final', 'pidfd.close',
                    lambda: subject.os.close(s.fd), descriptor=s.fd)
            self.denied(s, 'pidfd.close')


def main():
    before = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    stream = io.StringIO()
    result = unittest.TextTestRunner(stream=stream, verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(BackendCleanupTests))
    after = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    # Reuse ArchVisual's output policy; keep reports outside maintained source.
    path_spec = importlib.util.spec_from_file_location('archvisual_fixture_paths', HERE.parent / 'paths.py')
    path_module = importlib.util.module_from_spec(path_spec)
    path_spec.loader.exec_module(path_module)
    output = path_module.output_root() / 'heat_backend_cleanup_fixtures'
    output.mkdir(parents=True, exist_ok=True)
    number = 1
    while (output / ('run-%02d.json' % number)).exists():
        number += 1
    target = output / ('run-%02d.json' % number)
    report = dict(scope='Offline Backend LocalCleanup API with all process/proc/getpid/pidfd/signal/poll/time/Popen boundaries mocked; no wrapper/browser/SSH/native execution',
        command='python3 -B ' + str(Path(__file__).resolve()), cwd=str(Path.cwd()),
        executable=sys.executable, python=sys.version, source_sha256_before=before, source_sha256_after=after,
        source_unchanged=before == after, test_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        tests_run=result.testsRun, fixture_cases=len(CASES), failures=len(result.failures), errors=len(result.errors),
        success=result.wasSuccessful() and before == after, unittest_output=stream.getvalue(), cases=CASES)
    with target.open('x') as handle:
        json.dump(report, handle, indent=2)
        handle.write('\n')
    print(stream.getvalue(), end='')
    print(json.dumps({k: report[k] for k in ('executable', 'tests_run', 'fixture_cases', 'failures', 'errors', 'success', 'source_unchanged')}))
    print('Evidence:', target)
    return 0 if report['success'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
