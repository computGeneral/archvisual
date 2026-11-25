"""Pure deadline arithmetic for the inherited GNU timeout window."""
import math


def inherited_budget(env, monotonic_now, wall_now):
    launch = float(env['HEAT_WINDOW_LAUNCH_WALL'])
    end = int(env['HEAT_WINDOW_END_EPOCH'])
    term = int(env['HEAT_WINDOW_TERM_EPOCH'])
    if not all(math.isfinite(v) for v in (launch, monotonic_now, wall_now)):
        raise RuntimeError('Nonfinite launch clock')
    if term != end - 7 or not 0 <= wall_now-launch < 299 or not 0 < end-launch <= 299:
        raise RuntimeError('Invalid or expired inherited launch budget')
    started = monotonic_now - (wall_now-launch)
    deadline = monotonic_now + (term-wall_now)
    if deadline-monotonic_now < 90+75+20:
        raise RuntimeError('Insufficient body/cleanup/postcheck budget after startup')
    return started, launch, deadline
