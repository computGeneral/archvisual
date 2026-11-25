"""Verify the actual direct GNU timeout parent; never signal a discovered PID."""
import os
from pathlib import Path

from diagnostic_paths import CODE


def process_stat(text):
    pid, tail = int(text.split(' ', 1)[0]), text.rsplit(')', 1)[1].split()
    return dict(pid=pid, parent=int(tail[1]), group=int(tail[2]), start=int(tail[19]))


def validate_identity(before, after, child, executable, argv, parent_uid, uid, env, grant):
    duration = int(env['HEAT_WINDOW_END_EPOCH']) - int(env['HEAT_WINDOW_LAUNCH_WALL'].split('.')[0]) - 7
    expected = ['/usr/bin/timeout', '--signal=TERM', '--kill-after=5s', str(duration)+'s', '/bin/bash']
    if (before != after or before['pid'] != child['parent'] or before['pid'] != before['group'] or
            child['group'] != before['group'] or before['start'] > child['start'] or parent_uid != uid or
            executable != Path('/usr/bin/timeout').resolve() or len(argv) != 7 or argv[:5] != expected or
            Path(argv[5]).resolve() != CODE/'launch_inner.sh' or Path(argv[6]).resolve() != Path(grant).resolve()):
        raise RuntimeError('Missing or changed exact GNU timeout parent; use the unique launch.sh')
    return dict(pid=before['pid'], start_ticks=before['start'], argv=argv, uid=parent_uid, duration_seconds=duration)


def verify_timeout_parent(grant, env):
    child = process_stat(Path('/proc/self/stat').read_text())
    parent = Path('/proc', str(child['parent']))
    before = process_stat((parent/'stat').read_text())
    executable = (parent/'exe').resolve(strict=True)
    argv = (parent/'cmdline').read_bytes().rstrip(b'\0').decode().split('\0')
    parent_uid = parent.stat().st_uid
    after = process_stat((parent/'stat').read_text())
    # Permission errors/ESRCH/identity races are refusals, not proof of an outer timer.
    result = validate_identity(before, after, child, executable, argv, parent_uid, os.getuid(), env, grant)
    # /proc start ticks are identity only, never projected onto time.monotonic.
    # The inherited wall/grant bound and the actual GNU timeout remain independent.
    return result
