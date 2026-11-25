"""Local cleanup evidence for the private diagnostic supervisor.

No work at import time. Errors fail closed. Never record environment bytes,
ownership tokens, or traceback locals. This module grants no execution window.
"""
import errno
import os
from pathlib import Path
import select
import signal
import subprocess
import time
import traceback


EXITED = object()


class CleanupDenied(RuntimeError):
    """The original exception and operation context are already in the receipt."""


class LocalCleanup:
    def __init__(self, receipt, token, budget, children, owned_pidfds=None):
        self.receipt, self.token, self.budget, self.children = receipt, token, budget, children
        receipt.setdefault('cleanup_errors', [])
        receipt.setdefault('cleanup_events', [])
        self.backend = None
        # The runner owns final close, including descriptors whose registration
        # fails. Never close/reuse a descriptor while a backend record holds it.
        self.owned_pidfds = [] if owned_pidfds is None else owned_pidfds

    def backend_identity(self, pid, label, phase, **context):
        path = Path('/proc', str(pid), 'stat')
        def read():
            raw = path.read_text()
            fields = raw.rsplit(')', 1)[1].split()
            return dict(pid=int(raw.split('(', 1)[0]), ppid=int(fields[1]),
                        pgid=int(fields[2]), startticks=int(fields[19]))
        return self.operation(label, phase, 'backend.stat.read', read, pid=pid,
                              path=str(path), **context)

    def open_backend_pidfd(self, process):
        """Called only at the supervisor's actual backend Popen creation site."""
        label, phase = 'Backend', 'spawn'
        self.require(self.backend is None and any(p is process for p in self.children),
                     label, phase, 'backend.creation-check', pid=process.pid)
        owner = self.operation(label, phase, 'supervisor.getpid', os.getpid)
        self.require(self.operation(label, phase, 'Popen.poll', process.poll, pid=process.pid) is None,
                     label, phase, 'backend.unreaped-child', pid=process.pid)
        first = self.backend_identity(process.pid, label, phase)
        self.require(first['pid'] == process.pid and first['ppid'] == owner
                     and first['pgid'] == process.pid and first['startticks'] >= 0,
                     label, phase, 'backend.parent-birth-check', pid=process.pid, expected_identity=first)
        def open_owned():
            descriptor = None
            try:
                descriptor = os.pidfd_open(process.pid)
                self.owned_pidfds.append(descriptor)
                return descriptor
            finally:
                # An append/control-flow failure cannot publish a closed fd.
                # Once appended, only the runner's final close owns this fd.
                if descriptor is not None and descriptor not in self.owned_pidfds:
                    self.operation(label, phase, 'pidfd.close-unregistered', lambda: os.close(descriptor),
                                   pid=process.pid, descriptor=descriptor)
        descriptor = self.operation(label, phase, 'pidfd.open', open_owned,
                                    pid=process.pid, expected_identity=first)
        admitted = False
        try:
            second = self.backend_identity(process.pid, label, phase + '.bind', descriptor=descriptor)
            self.require(second == first, label, phase, 'backend.bind-check',
                         pid=process.pid, descriptor=descriptor, expected_identity=first)
            self.require(self.operation(label, phase, 'Popen.poll', process.poll, pid=process.pid) is None,
                         label, phase, 'backend.unreaped-child', pid=process.pid)
            # Strong Popen reference and descriptor stay owned until final cleanup.
            self.receipt['backend_registration'] = dict(identity=first, descriptor=descriptor,
                                                        authority='supervisor-created-Popen-and-held-pidfd')
            self.backend = dict(process=process, identity=first, descriptor=descriptor)
            admitted = True
            return descriptor
        finally:
            if not admitted:
                self.backend = None
                self.receipt.pop('backend_registration', None)
                # The registered Popen remains eligible for the OLD fallback;
                # this incomplete registration grants no backend exemption.

    def backend_record(self, process):
        return self.backend if self.backend is not None and self.backend['process'] is process else None

    def check_backend_owner(self, process, label, phase):
        record = self.backend_record(process)
        current_owner = self.operation(label, phase, 'supervisor.getpid', os.getpid)
        self.require(record is not None and current_owner == record['identity']['ppid'],
                     label, phase, 'backend.owner-check', pid=process.pid)

    def validate_backend(self, process, label, phase):
        record = self.backend_record(process)
        self.require(record is not None and any(p is process for p in self.children),
                     label, phase, 'backend.registered-object', pid=process.pid)
        self.check_backend_owner(process, label, phase)
        expected = record['identity']
        self.require(process.pid == expected['pid'], label, phase, 'backend.pid-check',
                     pid=process.pid, expected_identity=expected)
        current = self.backend_identity(process.pid, label, phase, descriptor=record['descriptor'],
                                        expected_identity=expected,
                                        exited=lambda: self.child_proof(process, label, phase + '.exit-proof'))
        if current is EXITED:
            return EXITED
        self.require(current == expected, label, phase, 'backend.identity-check',
                     pid=process.pid, descriptor=record['descriptor'], expected_identity=expected)
        return record

    def signal_backend(self, process, label, phase, sig):
        record = self.validate_backend(process, label, phase)
        if record is EXITED:
            return
        self.operation(label, phase, 'backend.pidfd.send_signal',
                       lambda: signal.pidfd_send_signal(record['descriptor'], sig),
                       pid=process.pid, descriptor=record['descriptor'], sig=sig,
                       expected_identity=record['identity'],
                       exited=lambda: self.child_proof(process, label, phase + '.exit-proof'))

    def recover_backend_handle(self, process, label):
        """Old direct-child recovery authority, narrowed to the held pidfd.

        This is NOT a successful fresh /proc validation. Any earlier DENY stays
        in the receipt. It cannot address a replacement process by numeric PID.
        """
        phase = 'fallback'
        record = self.backend_record(process)
        self.require(record is not None and any(p is process for p in self.children),
                     label, phase, 'backend.registered-object', pid=process.pid)
        self.check_backend_owner(process, label, phase)
        self.require(process.pid == record['identity']['pid']
                     and record['descriptor'] in self.owned_pidfds,
                     label, phase, 'backend.held-handle-check', pid=process.pid)
        if self.operation(label, phase, 'Popen.poll', process.poll, pid=process.pid) is not None:
            return  # It exited between the caller's poll and this held-handle recovery.
        self.operation(label, phase, 'backend.owned-pidfd.recover',
                       lambda: signal.pidfd_send_signal(record['descriptor'], signal.SIGKILL),
                       pid=process.pid, descriptor=record['descriptor'], sig=signal.SIGKILL,
                       expected_identity=record['identity'],
                       exited=lambda: self.child_proof(process, label, phase + '.exit-proof'))

    def backend_group_member(self, process, pid, saved, label, phase):
        record = self.backend_record(process)
        if record is None or pid != record['identity']['pid']:
            return False
        # A known reaped PID cannot be re-admitted as this direct child. Never
        # exempt a new process merely because its numeric PID matches.
        self.require(process.returncode is None, label, phase, 'backend.not-reaped', pid=pid)
        expected = record['identity']
        self.require(saved == (expected['pgid'], str(expected['startticks'])),
                     label, phase, 'backend.group-birth-check', pid=pid, expected_identity=expected)
        current = self.validate_backend(process, label, phase + '.direct-member')
        if current is not EXITED:
            self.receipt.setdefault('backend_member_checks', []).append(dict(
                phase=phase, identity=expected, descriptor=record['descriptor'],
                authority='registered-direct-child', environ_read=False))
        # Already signalled through the held fd in this round; no duplicate signal.
        return True

    def wait_backend(self, process, label, phase, timeout):
        record = self.backend_record(process)
        self.require(record is not None and any(p is process for p in self.children),
                     label, phase, 'backend.registered-object', pid=process.pid)
        self.check_backend_owner(process, label, phase)
        self.require(process.pid == record['identity']['pid'], label, phase, 'backend.pid-check', pid=process.pid)
        self.require(timeout > 0, label, phase, 'backend.wait-budget', pid=process.pid)
        def wait():
            try:
                code = process.wait(timeout=timeout)
            except subprocess.TimeoutExpired as error:
                self.receipt.setdefault('backend_waits', []).append(dict(
                    phase=phase, pid=process.pid, timeout=timeout, outcome='STILL_RUNNING',
                    next_action='SIGKILL' if phase == 'SIGTERM' else 'DENY'))
                if phase == 'SIGTERM':
                    return None  # Bounded TERM grace expired; never an exit proof.
                raise error
            self.require(isinstance(code, int) and code == process.returncode,
                         label, phase, 'backend.wait-status', pid=process.pid)
            self.receipt.setdefault('backend_waits', []).append(dict(
                phase=phase, pid=process.pid, timeout=timeout, outcome='EXITED', returncode=code))
            return code
        code = self.operation(label, phase, 'backend.Popen.wait', wait, pid=process.pid)
        if code is not None:
            self.require(code == process.returncode, label, phase, 'backend.wait-status', pid=process.pid)

    def operation(self, label, phase, operation, function, *, pid=None, pgid=None,
                  path=None, expected_identity=None, descriptor=None, sig=None,
                  exited=None):
        """Only process-specific ENOENT/ESRCH with stable proof can be benign."""
        try:
            return function()
        except BaseException as error:
            context = dict(label=label, phase=phase, operation=operation, pid=pid,
                           pgid=pgid, path=path, expected_identity=expected_identity,
                           descriptor=descriptor, signal=int(sig) if sig is not None else None,
                           exception_type=type(error).__name__, errno=getattr(error, 'errno', None),
                           exception=repr(error), traceback=''.join(traceback.format_exception(
                               type(error), error, error.__traceback__)), disposition='DENY')
            # Permission failure is never erased by a later successful exit check.
            missing = (isinstance(error, FileNotFoundError) and error.errno in (None, errno.ENOENT) or
                       isinstance(error, OSError) and error.errno == errno.ESRCH)
            permission_denied = (isinstance(error, PermissionError) or
                                 getattr(error, 'errno', None) in (errno.EACCES, errno.EPERM))
            if not permission_denied and missing and exited is not None:
                try:
                    proof = exited()
                except BaseException as proof_error:
                    proof = None
                    context['exit_evidence_error'] = dict(
                        exception_type=type(proof_error).__name__,
                        errno=getattr(proof_error, 'errno', None),
                        traceback=''.join(traceback.format_exception(
                            type(proof_error), proof_error, proof_error.__traceback__)))
                if proof:
                    context.update(disposition='EXIT_CONFIRMED', termination_evidence=proof)
                    self.receipt['cleanup_events'].append(context)
                    return EXITED
            self.receipt['cleanup_events'].append(context)
            self.receipt['cleanup_errors'].append(label + ' [' + phase + '/' + operation + ']: ' + repr(error))
            raise CleanupDenied(phase + '/' + operation) from error

    def child_proof(self, process, label, phase):
        if process not in self.children:
            return None
        code = self.operation(label, phase, 'Popen.poll', process.poll, pid=process.pid)
        return None if code is None else dict(kind='registered-Popen-exit', pid=process.pid, returncode=code)

    def pidfd_proof(self, descriptor, saved, pid, label, phase):
        # Callers may use this only AFTER group + birth + token authentication.
        poller = self.operation(label, phase, 'poll.create', select.poll, pid=pid, descriptor=descriptor)
        self.operation(label, phase, 'poll.register', lambda: poller.register(descriptor, select.POLLIN),
                       pid=pid, descriptor=descriptor)
        events = self.operation(label, phase, 'poll.wait', lambda: poller.poll(0), pid=pid, descriptor=descriptor)
        if len(events) != 1 or events[0][0] != descriptor:
            return None
        mask = events[0][1]
        if not mask & select.POLLIN or mask & (select.POLLERR | select.POLLNVAL):
            return None
        return dict(kind='authenticated-pidfd-exit', pid=pid, descriptor=descriptor,
                    identity=list(saved), poll_mask=mask)

    def identity(self, pid, label, phase, **context):
        path = Path('/proc', str(pid), 'stat')
        def read():
            fields = path.read_text().rsplit(')', 1)[1].split()
            return int(fields[2]), fields[19]
        return self.operation(label, phase, 'stat.read', read, pid=pid, path=str(path), **context)

    def require(self, condition, label, phase, operation, **context):
        def check():
            if not condition:
                raise RuntimeError('Identity or ownership check rejected')
        self.operation(label, phase, operation, check, **context)

    def open_child_pidfd(self, process):
        self.require(process in self.children, 'Registered child', 'spawn',
                     'registered-child', pid=process.pid)
        return self.operation('Registered child', 'spawn', 'pidfd.open',
                              lambda: os.pidfd_open(process.pid), pid=process.pid,
                              exited=lambda: self.child_proof(process, 'Registered child', 'spawn.exit-proof'))

    def group_alive(self, process, label='Final local inspection', phase='group-check'):
        self.require(process in self.children, label, phase, 'registered-child', pid=process.pid)
        result = self.operation(label, phase, 'group.probe', lambda: os.killpg(process.pid, 0),
                                pid=process.pid, pgid=process.pid,
                                exited=lambda: self.child_proof(process, label, phase + '.exit-proof'))
        return result is not EXITED

    def stop(self, process, label):
        if process is None:
            return
        registered = process in self.children
        try:
            self.require(registered, label, 'entry', 'registered-child', pid=process.pid)
            if self.backend_record(process):
                self.check_backend_owner(process, label, 'entry')
            for sig in (signal.SIGTERM, signal.SIGKILL):
                phase = signal.Signals(sig).name
                context = dict(pid=process.pid, pgid=process.pid, sig=sig)
                live = self.operation(label, phase, 'Popen.poll', process.poll, **context) is None
                if live:
                    if self.backend_record(process):
                        self.signal_backend(process, label, phase, sig)
                    else:
                        self.operation(label, phase, 'Popen.send_signal', lambda: process.send_signal(sig),
                                       exited=lambda: self.child_proof(process, label, phase + '.exit-proof'), **context)
                if not self.group_alive(process, label, phase):
                    break
                directories = self.operation(label, phase, 'proc.list', lambda: list(Path('/proc').iterdir()), path='/proc')
                for directory in directories:
                    if not directory.name.isdigit():
                        continue
                    pid = int(directory.name)
                    self.operation(label, phase, 'budget', lambda: self.budget(1, reserve=3), pid=pid)
                    # Unknown disappearance is NOT evidence of a terminated owned process.
                    record = self.backend_record(process)
                    proof = (lambda: self.child_proof(process, label, phase + '.discovery-exit-proof')) if (
                        record is not None and pid == record['identity']['pid']) else None
                    saved = self.identity(pid, label, phase + '.discovery', pgid=process.pid, exited=proof)
                    if saved is EXITED:
                        continue
                    if self.backend_group_member(process, pid, saved, label, phase):
                        continue
                    if saved[0] != process.pid:
                        continue
                    member = dict(pid=pid, pgid=process.pid, expected_identity=list(saved), sig=sig)
                    descriptor = self.operation(label, phase, 'pidfd.open', lambda: os.pidfd_open(pid), **member)
                    member['descriptor'] = descriptor
                    try:
                        current = self.identity(pid, label, phase + '.bind', pgid=process.pid,
                                                expected_identity=list(saved), descriptor=descriptor)
                        self.require(current == saved, label, phase, 'birth.check', **member)
                        path = directory / 'environ'
                        # No environ read for other groups, no environment/token data in receipts.
                        authenticated = self.operation(label, phase, 'environ.token-match',
                            lambda: ('HEAT_POINTER_PROCESS_TOKEN=' + self.token).encode()
                            in path.read_bytes().split(b'\0'), path=str(path), **member)
                        self.require(authenticated, label, phase, 'token.check', **member)
                        # Token bytes alone are insufficient: complete the birth
                        # recheck AFTER reading them before trusting fd exit proof.
                        current = self.identity(pid, label, phase + '.presignal', pgid=process.pid,
                                                expected_identity=list(saved), descriptor=descriptor)
                        self.require(current == saved, label, phase, 'birth.recheck', **member)
                        # Evidence only: the original authentication and signal authority stay unchanged.
                        self.receipt.setdefault('owned_descendant_identities', {})[str(pid)] = dict(
                            pid=pid, pgid=saved[0], startticks=saved[1])
                        proof = lambda: self.pidfd_proof(descriptor, saved, pid, label, phase + '.exit-proof')
                        self.operation(label, phase, 'pidfd.send_signal',
                                       lambda: signal.pidfd_send_signal(descriptor, sig), exited=proof, **member)
                    finally:
                        self.operation(label, phase, 'pidfd.close', lambda: os.close(descriptor), **member)
                until = time.monotonic() + self.operation(label, phase, 'budget', lambda: self.budget(3, reserve=3))
                if self.backend_record(process):
                    self.wait_backend(process, label, phase, until - time.monotonic())
                while time.monotonic() < until:
                    self.operation(label, phase, 'Popen.poll', process.poll, **context)
                    if not self.group_alive(process, label, phase):
                        break
                    self.operation(label, phase, 'sleep', lambda: time.sleep(.05))
            self.require(not self.group_alive(process, label), label, 'final', 'group-empty', pid=process.pid)
            self.operation(label, 'final', 'Popen.poll', process.poll, pid=process.pid)
        except CleanupDenied:
            pass  # Original structured failure remains in cleanup_errors: window must FAIL.
        except BaseException as error:
            # Unexpected Python/control-flow errors retain a traceback too.
            try:
                self.operation(label, 'unexpected', 'cleanup.control', lambda: self._reraise(error), pid=process.pid)
            except CleanupDenied:
                pass
        finally:
            # Inspection rejection must not bypass registered direct-child recovery.
            # No group/descendant signal is added to this fallback.
            if registered:
                try:
                    if self.operation(label, 'fallback', 'Popen.poll', process.poll, pid=process.pid) is None:
                        if self.backend_record(process):
                            self.recover_backend_handle(process, label)
                        else:
                            self.operation(label, 'fallback', 'Popen.kill', process.kill, pid=process.pid,
                                           exited=lambda: self.child_proof(process, label, 'fallback.exit-proof'))
                        timeout = self.operation(label, 'fallback', 'budget', lambda: self.budget(2, reserve=1))
                        self.operation(label, 'fallback', 'Popen.wait', lambda: process.wait(timeout=timeout), pid=process.pid)
                except CleanupDenied:
                    pass

    @staticmethod
    def _reraise(error):
        raise error
