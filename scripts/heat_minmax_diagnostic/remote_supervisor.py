#!/usr/bin/env python3
"""Prepared Mac-only Chrome supervisor. Importing this file starts nothing.

--probe is read-only. --run is the only browser-starting entry point.
--stop validates the recorded supervisor identity, then writes a stop request;
it never signals a browser or searches for a process to kill.
All profiles and evidence are retained. No directory removal is implemented.
"""

import argparse
import datetime
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import select
import signal
import socket
import stat
import subprocess
import sys
import time
import uuid


SCRIPT = Path(__file__).resolve()
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
PROFILE_LIMIT = 100 * 1024 * 1024
REENTRY_MODE = 'statistic-same-max-reentry-diagnostic'
REENTRY_RSS_LIMIT = 2 * 1024 * 1024 * 1024
REENTRY_LOG_LIMIT = 8 * 1024 * 1024
CLEANUP_RESERVE = 20.0
ENV = dict(os.environ, LC_ALL="C", LANG="C")
COMMAND_DEADLINE = None
PROFILE_CHECK_BOUNDARY = (
    "Refuse recognized browser executable basenames with --user-data-dir, and "
    "any process with explicit --remote-debugging-port/--remote-debugging-pipe. "
    "Other profile-only applications are reported separately, not called test "
    "browsers. Executable inference uses ps text before the first long option; "
    "renamed browsers, wrappers and lossy argv text limit this classification. "
    "Matches are not cleanup-owned and are never terminated. Ordinary user "
    "Chrome without these flags is allowed.")


def utc():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def emit(value):
    try:
        print(json.dumps(value, sort_keys=True), flush=True)
    except (BrokenPipeError, OSError):
        # SSH stdout may disappear with stdin. Cleanup/receipts must still run.
        pass


def command(argv, timeout=3):
    if COMMAND_DEADLINE is not None:
        remaining = COMMAND_DEADLINE - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Supervisor time budget exhausted before system inspection")
        timeout = min(timeout, remaining)
    result = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, env=ENV, timeout=timeout, check=False)
    return {"argv": argv, "returncode": result.returncode,
            "stdout": result.stdout, "stderr": result.stderr}


def process_rows():
    result = command(["/bin/ps", "-ww", "-axo",
                      "pid=,ppid=,uid=,rss=,lstart=,command="])
    if result["returncode"]:
        raise RuntimeError("ps failed: " + result["stderr"])
    rows = {}
    for line in result["stdout"].splitlines():
        fields = line.split(None, 9)
        if len(fields) != 10:
            continue
        pid, ppid, uid, rss = map(int, fields[:4])
        rows[pid] = {"pid": pid, "ppid": ppid, "uid": uid, "rss_kib": rss,
                     "lstart": " ".join(fields[4:9]), "command": fields[9]}
    return rows


def identity(row):
    return {key: row[key] for key in ("pid", "uid", "lstart", "command")}


def same_process(saved, current):
    return bool(saved and current and all(saved.get(key) == current.get(key)
                for key in ("pid", "uid", "lstart", "command")))


def idle_state():
    result = command(["/usr/sbin/ioreg", "-c", "IOHIDSystem"])
    values = [int(value) / 1e9 for value in
              re.findall(r'"HIDIdleTime"\s*=\s*(\d+)', result["stdout"])]
    return {"idle_seconds": min(values) if values and not result["returncode"] else None,
            "returncode": result["returncode"], "stderr": result["stderr"]}


def listeners(port):
    result = command(["/usr/sbin/lsof", "-nP", "-iTCP:" + str(port),
                      "-sTCP:LISTEN"])
    if result["returncode"] not in (0, 1) or (result["returncode"] == 1 and result["stderr"].strip()):
        raise RuntimeError("Cannot inspect TCP %d: %s" % (port, result["stderr"]))
    return {"port": port, "listening": result["returncode"] == 0,
            "listing": result["stdout"], "stderr": result["stderr"]}


def competing_supervisor(row):
    if row["pid"] == os.getpid():
        return False
    text = row["command"]
    # The legacy supervisor uses a positional case name, not --run. Treat any
    # live legacy invocation as occupied, including its brief stop operation.
    return ("remote_browser.py" in text or
            ("remote_supervisor.py" in text and re.search(r"(?:^|\s)--run(?:\s|$)", text)))


def browser_profile_classification(row):
    text = row["command"]
    # Mac executable paths commonly contain spaces. Splitting on all whitespace
    # would turn "Google Chrome" into "Google" and confuse Electron helpers.
    executable = re.split(r"\s+--", text, maxsplit=1)[0].strip().strip("\"'")
    basename = os.path.basename(executable)
    family = (
        r"(?:google[ -])?chrome(?:[ -]?(?:canary|beta|dev|for[ -]?testing))?"
        r"|chromium(?:-browser)?|(?:chrome[-_])?headless[-_]shell"
        r"|(?:microsoft[ -])?edge(?:[ -](?:canary|beta|dev))?|msedge"
        r"|brave(?:[ -]browser)?(?:[ -](?:beta|nightly|dev))?"
        r"|opera(?:[ -](?:gx|neon|beta|developer))?"
        r"|vivaldi(?:[ -]snapshot)?|arc|firefox(?:[ -](?:nightly|developer[ -]edition))?")
    browser = bool(re.fullmatch(r"(?:" + family + r")(?:[ -]helper(?: \([^)]*\))?)?",
                                basename, flags=re.IGNORECASE))
    profile = bool(re.search(r"(?:^|\s)--user-data-dir(?:=|\s|$)", text))
    debug = bool(re.search(r"(?:^|\s)--remote-debugging-(?:port|pipe)(?:=|\s|$)", text))
    own = row["pid"] == os.getpid()
    return {"executable_basename": basename, "recognized_browser": browser,
            "has_user_data_dir": profile, "has_remote_debugging": debug,
            "blocked": not own and (debug or (browser and profile)),
            "other_profile_only": not own and profile and not browser and not debug}


def profile_or_debug_process(row):
    return browser_profile_classification(row)["blocked"]


def profile_process_report(rows):
    blocked, other = [], []
    for row in rows:
        classification = browser_profile_classification(row)
        annotated = dict(row, profile_classification=classification)
        if classification["blocked"]:
            blocked.append(annotated)
        elif classification["other_profile_only"]:
            other.append(annotated)
    return {"profile_or_debug_processes": blocked,
            "other_profile_only_processes": other,
            "profile_check_boundary": PROFILE_CHECK_BOUNDARY}


def probe():
    """Only invoke read-only system inspection commands; create no files."""
    report = {"kind": "READ_ONLY_PROBE", "at": utc(), "script": str(SCRIPT),
              "uid": os.getuid(), "errors": []}
    checks = {
        "hid": idle_state,
        "processes": process_rows,
        "port_18180": lambda: listeners(18180),
        "port_19229": lambda: listeners(19229),
        "memory": lambda: {"physical": command(["/usr/sbin/sysctl", "-n", "hw.memsize"]),
                           "vm_stat": command(["/usr/bin/vm_stat"])},
        "disk": lambda: command(["/bin/df", "-k", "/private/tmp"]),
    }
    for name, function in checks.items():
        try:
            report[name] = function()
        except Exception as error:
            report["errors"].append(name + ": " + repr(error))
    rows = report.pop("processes", {})
    report["chrome_roots"] = [row for row in rows.values()
                              if CHROME in row["command"]]
    report.update(profile_process_report(rows.values()))
    report["supervisors"] = [row for row in rows.values()
        if ("remote_supervisor.py" in row["command"] or "remote_browser.py" in row["command"])
        and row["pid"] != os.getpid()]
    independent = [row for row in report["chrome_roots"] if "--user-data-dir=" in row["command"]]
    running_supervisors = [row for row in rows.values() if competing_supervisor(row)]
    report["competing_supervisors"] = running_supervisors
    report["independent_chrome_profiles"] = independent
    report["available"] = (not report["errors"]
        and report.get("hid", {}).get("idle_seconds") is not None
        and report["hid"]["idle_seconds"] >= 120
        and not report.get("port_18180", {}).get("listening", True)
        and not report.get("port_19229", {}).get("listening", True)
        and not report["profile_or_debug_processes"] and not running_supervisors)
    report["status"] = "PROBE_COMPLETE" if not report["errors"] else "PROBE_INCOMPLETE"
    emit(report)
    return 0 if not report["errors"] else 1


def canonical_output(value, exists):
    candidate = Path(value)
    if not candidate.is_absolute() or str(candidate) != value:
        raise ValueError("--output must be a normalized absolute path")
    if candidate.resolve(strict=exists) != candidate:
        raise ValueError("--output must not use symlinks or '..' aliases")
    if exists:
        if not candidate.is_dir() or candidate.stat().st_uid != os.getuid():
            raise ValueError("Output must be a directory owned by the current user")
    elif not candidate.parent.is_dir():
        raise ValueError("The output parent must already exist")
    return candidate


def write_json(output, name, value):
    # Only called in this run's freshly created directory. Atomic replacement
    # prevents --stop from observing a partially updated identity document.
    temporary = output / ("." + name + "." + uuid.uuid4().hex)
    with temporary.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2, sort_keys=True)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(str(temporary), str(output / name))


def read_owned_json(file):
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    descriptor = os.open(str(file), flags)
    with os.fdopen(descriptor, "r", encoding="utf-8") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > 1024 * 1024:
            raise ValueError("Identity/stop file must be a regular file of at most 1 MiB")
        if info.st_uid != os.getuid():
            raise ValueError("Identity/stop file has another owner")
        return json.load(stream)


def stop(output_value, token):
    output = canonical_output(output_value, True)
    saved = read_owned_json(output / "identity.json")
    if (saved.get("kind") != "ARCHVISUAL_OWNED_CHROME_SUPERVISOR"
            or saved.get("script") != str(SCRIPT)
            or saved.get("output") != str(output)
            or saved.get("profile") != str(output / "profile")
            or not hmac.compare_digest(saved.get("token", ""), token)):
        raise ValueError("Refusing a different output, script, profile, or token")
    supervisor = saved.get("supervisor", {})
    row = process_rows().get(supervisor.get("pid"))
    if not same_process(supervisor, row):
        raise ValueError("Recorded supervisor is absent or its identity changed; no stop request written")
    if str(SCRIPT) not in row["command"] or token not in row["command"] or "--run" not in row["command"]:
        raise ValueError("Recorded process is not this supervisor's explicit --run")
    marker = output / "stop.json"
    request = {"kind": "STOP_REQUEST", "token": token, "output": str(output),
               "supervisor": supervisor, "requested_at": utc()}
    try:
        fd = os.open(str(marker), os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                     getattr(os, "O_NOFOLLOW", 0), 0o600)
    except FileExistsError:
        previous = read_owned_json(marker)
        if (previous.get("token") != token or previous.get("supervisor") != supervisor
                or previous.get("output") != str(output)):
            raise ValueError("Existing stop marker has a different identity")
    else:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(request, stream)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
    emit({"status": "STOP_REQUESTED", "output": str(output),
          "supervisor_pid": supervisor["pid"], "direct_process_signals_sent": False})
    return 0


def profile_bytes(profile, deadline=None):
    """Do not follow profile symlinks into unrelated directories."""
    logical = allocated = 0
    pending = [profile]
    while pending:
        directory = pending.pop()
        try:
            with os.scandir(str(directory)) as entries:
                for entry in entries:
                    if deadline is not None and time.monotonic() >= deadline:
                        raise StopRequested("profile_scan_reached_cleanup_reserve")
                    try:
                        stat = entry.stat(follow_symlinks=False)
                        logical += stat.st_size
                        allocated += getattr(stat, "st_blocks", 0) * 512
                        if entry.is_dir(follow_symlinks=False):
                            pending.append(Path(entry.path))
                        if max(logical, allocated) > PROFILE_LIMIT:
                            return {"logical_bytes": logical, "allocated_bytes": allocated,
                                    "enforced_bytes": max(logical, allocated), "scan_stopped_at_limit": True}
                    except FileNotFoundError:
                        continue  # Chrome can finish replacing a file mid-scan.
        except FileNotFoundError:
            continue
    return {"logical_bytes": logical, "allocated_bytes": allocated,
            "enforced_bytes": max(logical, allocated)}


class StopRequested(Exception):
    pass


def reentry_resource_sample(rows, active, owned, output):
    """Only owned identities; sampled refusal thresholds, not kernel quotas."""
    for pid, saved in owned.items():
        if pid in rows and not same_process(saved['identity'], rows[pid]):
            raise RuntimeError('Owned resource identity changed; no signal authorized')
    chrome = [pid for pid in active if owned[pid]['root'] == 'browser']
    rss = sum(rows[pid]['rss_kib']*1024 for pid in chrome)
    if any(type(rows[pid]['rss_kib']) is not int or rows[pid]['rss_kib'] < 0 for pid in chrome):
        raise RuntimeError('Unknown owned Chrome RSS')
    logs = 0
    for name in ('chrome.log', 'caffeinate.log'):
        path = output/name
        if path.is_symlink(): raise RuntimeError('Owned log became symlink')
        if path.exists():
            if not path.is_file(): raise RuntimeError('Owned log is not regular')
            logs += path.stat().st_size
    if rss > REENTRY_RSS_LIMIT: raise StopRequested('owned_chrome_sampled_rss_exceeds_2_GiB')
    if logs > REENTRY_LOG_LIMIT: raise StopRequested('owned_logs_exceed_8_MiB')
    return dict(owned_chrome_rss_bytes=rss, owned_log_bytes=logs,
                rss_limit_bytes=REENTRY_RSS_LIMIT, log_limit_bytes=REENTRY_LOG_LIMIT,
                boundary='Nominal 0.25s sampled thresholds; inspections take time; not hard quotas')


def run(output_value, token, seconds, diagnostic_mode=None):
    global COMMAND_DEADLINE
    if diagnostic_mode not in (None, REENTRY_MODE):
        raise ValueError('Unknown diagnostic mode')
    output = canonical_output(output_value, False)
    # Failure here cannot safely write a receipt into somebody else's directory.
    output.mkdir(mode=0o700, exist_ok=False)
    started = time.monotonic()
    deadline = started + seconds
    COMMAND_DEADLINE = deadline
    active_deadline = deadline - CLEANUP_RESERVE
    profile = output / "profile"
    owned = {}
    children = []
    samples = []
    cleanup_errors = []
    signal_stop = []
    record = {"kind": "ARCHVISUAL_OWNED_CHROME_SUPERVISOR", "script": str(SCRIPT),
              "script_sha256": hashlib.sha256(SCRIPT.read_bytes()).hexdigest(),
              "output": str(output), "profile": str(profile), "token": token,
              "created_at": utc(), "requested_seconds": seconds,
              "cleanup_reserve_seconds": CLEANUP_RESERVE, "status": "PREPARING",
              "profile_limit_bytes": PROFILE_LIMIT, "uid": os.getuid(),
              "profile_preserved": True, "headless": False,
              "rss_note": "Observed owned Chrome root/descendants only; summed RSS includes shared pages. Not a performance measurement."}
    if diagnostic_mode == REENTRY_MODE:
        record.update(diagnostic_mode=diagnostic_mode, resource_limits=dict(
            sampled_rss_bytes=REENTRY_RSS_LIMIT, owned_log_bytes=REENTRY_LOG_LIMIT,
            nominal_sample_seconds=.25, mac_cpu_hard_quota=None))

    def on_signal(number, _frame):
        signal_stop.append(number)

    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, on_signal)

    def observe():
        rows = process_rows()
        active = {pid for pid, info in owned.items() if same_process(info["identity"], rows.get(pid))}
        while True:
            found = {pid for pid, row in rows.items()
                     if row["ppid"] in active and pid not in active and row["uid"] == os.getuid()}
            if not found:
                break
            for pid in found:
                parent = rows[pid]["ppid"]
                owned[pid] = {"identity": identity(rows[pid]), "root": owned[parent]["root"],
                              "first_seen_at": utc(), "parent_when_observed": parent}
            active.update(found)
        return rows, active

    def guard():
        if signal_stop:
            raise StopRequested("supervisor_signal_" + str(signal_stop[-1]))
        if time.monotonic() >= active_deadline:
            raise StopRequested("execution_budget_cleanup_reserve")
        readable, _, _ = select.select([sys.stdin.fileno()], [], [], 0)
        if readable and not os.read(sys.stdin.fileno(), 4096):
            raise StopRequested("stdin_closed")
        marker = output / "stop.json"
        if marker.exists() or marker.is_symlink():
            request = read_owned_json(marker)
            if (request.get("token") != token or request.get("output") != str(output)
                    or request.get("supervisor") != record.get("supervisor")):
                raise StopRequested("invalid_stop_marker")
            raise StopRequested("authenticated_stop_marker")
        hid = idle_state()
        if hid["idle_seconds"] is None or hid["idle_seconds"] < 120:
            raise StopRequested("user_active_or_hid_unknown")
        size = profile_bytes(profile, active_deadline)
        if size["enforced_bytes"] > PROFILE_LIMIT:
            raise StopRequested("profile_exceeds_100_MiB")
        return hid, size

    def spawn(argv, label, stdout):
        # Keep the Popen object immediately, before any inspection can fail.
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=stdout,
                                stderr=stdout, env=ENV, start_new_session=True)
        children.append((label, proc))
        record[label + "_pid"] = proc.pid
        row = process_rows().get(proc.pid)
        if not row:
            raise RuntimeError("Cannot record startup identity for " + label)
        owned[proc.pid] = {"identity": identity(row), "root": label,
                           "first_seen_at": utc(), "parent_when_observed": os.getpid()}
        record[label] = identity(row)
        write_json(output, "identity.json", record)
        return proc

    def cleanup():
        # Ignore repeated disconnect/termination signals while writing receipts.
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(sig, signal.SIG_IGN)
        try:
            observe()
        except Exception as error:
            cleanup_errors.append("final descendant observation: " + repr(error))

        # Every still-unreaped direct Popen child remains ours, even if ps fails
        # later or its inspection budget has expired. Poll immediately before
        # signaling; never apply this proof to descendants or --stop.
        direct_pids = {proc.pid for _label, proc in children}
        for label, proc in children:
            if proc.poll() is None:
                try:
                    record.setdefault("direct_child_cleanup", []).append(
                        {"pid": proc.pid, "root": label, "signal": "SIGTERM",
                         "startup_identity_recorded": proc.pid in owned,
                         "proof": "live unreaped Popen child"})
                    proc.terminate()
                except Exception as error:
                    cleanup_errors.append(label + " direct-child terminate: " + repr(error))

        for sig, grace in ((signal.SIGTERM, 4.0), (signal.SIGKILL, 4.0)):
            try:
                rows, active = observe()
                for pid in sorted(active, reverse=True):
                    if pid in direct_pids:
                        continue  # Direct children use the live Popen proof.
                    # Re-read immediately before each signal. Never kill by name,
                    # profile substring, group ID, an old PID, or a foreign token.
                    current = process_rows().get(pid)
                    if same_process(owned[pid]["identity"], current):
                        try:
                            os.kill(pid, sig)
                        except ProcessLookupError:
                            pass
            except Exception as error:
                cleanup_errors.append("identity-checked cleanup: " + repr(error))
            until = min(deadline, time.monotonic() + grace)
            while time.monotonic() < until:
                for _label, proc in children:
                    proc.poll()
                try:
                    rows, active = observe()
                    if not active:
                        break
                except Exception as error:
                    cleanup_errors.append("cleanup observation: " + repr(error))
                    break
                remaining = until - time.monotonic()
                if remaining > 0:
                    time.sleep(min(0.15, remaining))
        for label, proc in children:
            if proc.poll() is None:
                try:
                    record.setdefault("direct_child_cleanup", []).append(
                        {"pid": proc.pid, "root": label, "signal": "SIGKILL",
                         "startup_identity_recorded": proc.pid in owned,
                         "proof": "live unreaped Popen child"})
                    proc.kill()
                    remaining = deadline - time.monotonic()
                    if remaining > 0:
                        proc.wait(timeout=min(2.0, remaining))
                    elif proc.poll() is None:
                        cleanup_errors.append(label + " kill sent; deadline exhausted before exit confirmation")
                except Exception as error:
                    cleanup_errors.append(label + " direct-child kill: " + repr(error))
        try:
            rows, active = observe()
            record["remaining_owned_processes"] = [owned[pid] for pid in sorted(active)]
            record["all_observed_owned_stopped"] = not active and all(p.poll() is not None for _, p in children)
            record["descendants_stopped"] = not any(pid not in [p.pid for _, p in children] for pid in active)
            changed = [pid for pid, saved in owned.items() if pid in rows
                and saved["identity"]["lstart"] == rows[pid]["lstart"]
                and saved["identity"]["uid"] == rows[pid]["uid"]
                and saved["identity"]["command"] != rows[pid]["command"]]
            if changed:
                record["same_start_changed_command_pids"] = changed
                record["all_observed_owned_stopped"] = False
                record["descendants_stopped"] = False
                cleanup_errors.append("Owned start identity still exists with changed command; not signaled")
        except Exception as error:
            record["all_observed_owned_stopped"] = False
            record["descendants_stopped"] = False
            cleanup_errors.append("final identity check: " + repr(error))
        record["direct_child_exit_codes"] = {label: proc.poll() for label, proc in children}
        record["browser_stopped"] = all(proc.poll() is not None for label, proc in children if label == "browser")
        record["caffeinate_stopped"] = all(proc.poll() is not None for label, proc in children if label == "caffeinate")
        record["cleanup_errors"] = cleanup_errors
        record["owned_process_identities"] = list(owned.values())

    try:
        record["supervisor"] = identity(process_rows()[os.getpid()])
        write_json(output, "identity.json", record)
        hid, size = guard()
        record["preflight_hid"] = hid
        record["preflight_ports"] = [listeners(18180), listeners(19229)]
        if record["preflight_ports"][1]["listening"]:
            raise StopRequested("debug_port_19229_occupied")
        competitors = [row for row in process_rows().values() if competing_supervisor(row)]
        if competitors:
            record["competing_supervisors"] = competitors
            raise StopRequested("another_test_supervisor_is_running")
        record.update(profile_process_report(process_rows().values()))
        if record["profile_or_debug_processes"]:
            raise StopRequested("another_profile_or_debug_process_is_running")
        with socket.socket() as check:
            check.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            check.bind(("127.0.0.1", 19229))
        guard()
        profile.mkdir(mode=0o700, exist_ok=False)
        argv = [CHROME, "--user-data-dir=" + str(profile),
                "--remote-debugging-address=127.0.0.1", "--remote-debugging-port=19229",
                "--no-first-run", "--no-default-browser-check",
                "--window-position=20,40", "--window-size=1700,1200", "about:blank"]
        record["browser_command"] = argv
        with (output / "chrome.log").open("xb") as log:
            browser = spawn(argv, "browser", log)
        guard()
        with (output / "caffeinate.log").open("xb") as log:
            spawn(["/usr/bin/caffeinate", "-di", "-w", str(browser.pid)], "caffeinate", log)
        record["status"] = "RUNNING"
        write_json(output, "identity.json", record)
        ready = False
        while browser.poll() is None:
            hid, size = guard()
            rows, active = observe()
            chrome_pids = sorted(pid for pid in active if owned[pid]["root"] == "browser")
            samples.append({"elapsed_seconds": time.monotonic() - started,
                "chrome_rss_kib": sum(rows[pid]["rss_kib"] for pid in chrome_pids),
                "chrome_pids": chrome_pids, "hid": hid, "profile": size})
            if diagnostic_mode == REENTRY_MODE:
                samples[-1]['diagnostic_resources'] = reentry_resource_sample(rows, active, owned, output)
            if not ready:
                with (output / "chrome.log").open("r", errors="replace") as log:
                    text = log.read(65536)
                match = re.search(r"DevTools listening on (ws://127\.0\.0\.1:19229/\S+)", text)
                if match:
                    record["endpoint"] = match.group(1)
                    emit({"ready": True, "output": str(output), "token": token,
                          "profile": str(profile),
                          "supervisor_pid": os.getpid(), "browser_pid": browser.pid,
                          "endpoint": match.group(1), "remaining_active_seconds": max(0, active_deadline - time.monotonic())})
                    ready = True
            time.sleep(0.25)
        record["stop_reason"] = "browser_exited" if ready else "browser_exited_before_ready"
        record["status"] = "STOPPED" if ready else "ERROR"
    except StopRequested as error:
        record["stop_reason"] = str(error)
        record["status"] = "STOPPED"
    except BaseException as error:
        record["status"] = "ERROR"
        record["error"] = repr(error)
    finally:
        try:
            cleanup()
        except BaseException as error:
            cleanup_errors.append("cleanup routine failed: " + repr(error))
            record["all_observed_owned_stopped"] = False
            record["browser_stopped"] = False
            record["caffeinate_stopped"] = False
            record["descendants_stopped"] = False
        record["cleanup_errors"] = cleanup_errors
        record["ended_at"] = utc()
        record["elapsed_seconds"] = time.monotonic() - started
        record["budget_overrun"] = record["elapsed_seconds"] > seconds
        record["sampled_peak_chrome_rss_kib"] = max([s["chrome_rss_kib"] for s in samples] or [0])
        record["observation_boundary"] = "Only direct children and descendants whose parent identity was observed are owned. Unknown/reparented unobserved processes are never killed. All profile/evidence files remain."
        if cleanup_errors or not record.get("all_observed_owned_stopped") or record["budget_overrun"]:
            record["status"] = "ERROR"
        for name, value in (("memory.json", samples), ("identity.json", record)):
            try:
                write_json(output, name, value)
            except BaseException as error:
                cleanup_errors.append(name + " write failed: " + repr(error))
                record["status"] = "ERROR"
        try:
            write_json(output, "receipt.json", record)
        except BaseException as error:
            cleanup_errors.append("receipt.json write failed: " + repr(error))
            record["status"] = "ERROR"
        emit(record)
    return 0 if record["status"] == "STOPPED" else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--probe", action="store_true")
    modes.add_argument("--run", action="store_true")
    modes.add_argument("--stop", action="store_true")
    parser.add_argument("--output")
    parser.add_argument("--token")
    parser.add_argument("--seconds", type=float)
    parser.add_argument("--diagnostic-mode", choices=[REENTRY_MODE])
    args = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("This prepared supervisor may run only on the authorized Mac")
    if args.probe:
        if args.output or args.token or args.seconds is not None or args.diagnostic_mode:
            parser.error("--probe accepts no output/token/time options and writes no files")
        return probe()
    if not args.output or not args.token or not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", args.token):
        parser.error("--run/--stop require an absolute --output and a unique 16-128 character alphanumeric/_/- token")
    if args.stop:
        if args.seconds is not None or args.diagnostic_mode:
            parser.error("--stop does not accept --seconds")
        return stop(args.output, args.token)
    if args.seconds is None or not 30 <= args.seconds <= 180:
        parser.error("--run requires --seconds between 30 and 180, including a 20-second cleanup reserve")
    return run(args.output, args.token, args.seconds, args.diagnostic_mode)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:
        emit({"status": "REFUSED_OR_FAILED", "error": repr(error), "at": utc()})
        sys.exit(1)
