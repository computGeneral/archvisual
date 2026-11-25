#!/usr/bin/env python3
"""One explicitly granted Heat diagnostic, with one end-to-end absolute deadline."""
import argparse
import base64
import json
import os
from pathlib import Path
import shlex
import signal
import sys
import time
import traceback

from diagnostic_paths import CODE
from launch_budget import inherited_budget
from launch_identity import verify_timeout_parent
from window_support import (HERE, POST_RESERVE, ReadOnlyCommands, check_local_pids,
                            check_local_ports, require, sha, validate_grant, verify_inputs,
                            evidence_usage, check_evidence_budget, epoch as epoch_value, REENTRY_MODE)


def runner_verdict(mode, raw_exit, end):
    """Separate a completed failing diagnostic from verified process cleanup."""
    if mode == REENTRY_MODE:
        require(end.get('mode') == mode and end.get('acquisition_complete') is True
                and end.get('fatal_error') is None, 'Reentry acquisition incomplete')
        failures = end.get('diagnostic_failures')
        require(isinstance(failures, list), 'Missing retained diagnostic findings')
        if failures:
            require(raw_exit == 1 and end.get('status') == 'REENTRY_DIAGNOSTIC_FAILED',
                    'Failed diagnostic was promoted or raw exit changed')
            return 'REENTRY_DIAGNOSTIC_FAILED_AND_CLEANUP_VERIFIED_NOT_FULL_GATE'
        require(raw_exit == 0 and end.get('status') == 'REENTRY_DIAGNOSTIC_ZERO_DIFFERENCE',
                'Reentry result mismatch')
        return 'REENTRY_ZERO_DIFFERENCE_AND_CLEANUP_VERIFIED_NOT_FULL_GATE'
    require(mode == 'statistic-minmax-pointer' and raw_exit == 0
            and end.get('status') == 'MINMAX_ZERO_DIFFERENCE_NOT_FULL_GATE', 'Runner did not pass')
    return 'MINMAX_ZERO_DIFFERENCE_AND_CLEANUP_VERIFIED_NOT_FULL_GATE'

def write(path,value):
    with Path(path).open('x') as f:
        json.dump(value,f,indent=2);f.write('\n')

def serialized_bytes(value):
    return (json.dumps(value,indent=2)+'\n').encode()

def mac_expectation(end):
    probe=end.get('resource_probe')
    rr=end.get('remote_cleanup')
    require(isinstance(probe,dict) and probe.get('available') is True, 'No admitted initial Mac identity')
    require(isinstance(rr,dict) and rr.get('status')=='STOPPED' and not rr.get('cleanup_errors'), 'Missing/failed Mac cleanup receipt')
    require(rr['output']==end['remote_output'] and rr['profile']==end['remote_output']+'/profile'
            and rr['token']==end['token'], 'Mac receipt ownership mismatch')
    owned=[rr['supervisor']]+[p['identity'] for p in rr['owned_process_identities']]
    require(owned and rr['browser'] in owned and rr['caffeinate'] in owned,'Incomplete Mac ownership set')
    return dict(user_chrome=probe['chrome_roots'],owned=owned,profile=rr['profile'])

def postcheck(window,out,end,commands):
    result={'status':'FAIL','errors':[]}
    try:
        window.remaining(reserve=3)
        result['local_pids']=check_local_pids(end)
        result['local_ports']=check_local_ports()
    except BaseException as error:
        result['errors'].append(dict(stage='local',error=repr(error),traceback=traceback.format_exc()))
    try:
        expected=mac_expectation(end)
        encoded=base64.b64encode(json.dumps(expected).encode()).decode()
        from run_pointer import SSH,TARGET
        argv=SSH+[TARGET,shlex.join(['/usr/bin/python3','-B','-',encoded])]
        data=commands.run(argv,(CODE/'mac_postcheck.py').read_bytes())
        (out/'mac-postcheck.stdout.json').write_bytes(data)
        result['mac']=json.loads(data)
        require(result['mac']['status']=='PASS','Mac postcheck failed')
    except BaseException as error:
        result['errors'].append(dict(stage='mac',error=repr(error),traceback=traceback.format_exc()))
    result['status']='PASS' if not result['errors'] else 'FAIL'
    return result

def invoke_runner(window,out,arm_outer):
    # One process and one monotonic clock: no subprocess timeout around the runner.
    import run_pointer
    try:
        return run_pointer.main(['--execute-approved-window','--output',str(out/'case')],window=window)
    finally:
        # Old runner finally ignores these signals and cancels ITIMER_REAL.
        # Re-arm our original absolute deadline, never a new 300-second interval.
        arm_outer()

def main(argv=None):
    started,wall_started=time.monotonic(),time.time()
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute-approved-window',action='store_true')
    parser.add_argument('--grant',type=Path)
    args=parser.parse_args(argv)
    if not args.execute_approved_window:
        print(json.dumps({'status':'PREPARED_NOT_EXECUTED','requires':'fresh exact grant',
                          'seconds':299,'postcheck_reserve_seconds':POST_RESERVE}))
        return 0
    require(not sys.flags.optimize,'Optimized Python is forbidden')
    require(args.grant is not None,'Missing fresh grant file')
    started,wall_started,outer_deadline=inherited_budget(os.environ,started,wall_started)
    # Initial guard also covers grant reads/verification, before any process starts.
    signal.signal(signal.SIGALRM,lambda *_:os._exit(124))
    signal.setitimer(signal.ITIMER_REAL,max(.001,outer_deadline-time.monotonic()-.1))
    window=out=None
    receipt={'status':'FAIL','started_monotonic':started,'wall_started_epoch':wall_started,
             'errors':[],'execution_attempts':0,'not_full_gate':True,
             'hard_exit_124':'FAIL_UNVERIFIED; never proof of cleanup'}
    commands=None
    try:
        receipt['outer_timeout']=verify_timeout_parent(args.grant,os.environ)
        grant=json.loads(args.grant.read_text())
        bundle=json.loads((HERE/'BUNDLE.json').read_text())
        window,out=validate_grant(grant,HERE/'BUNDLE.json',started,wall_started)
        require(int(epoch_value(grant['not_after_utc'])) == int(os.environ['HEAT_WINDOW_END_EPOCH']), 'Outer deadline differs from grant')
        window.deadline=min(window.deadline,outer_deadline)
        window.require_runner_start()
        window.case_output=out/'case'
        commands=ReadOnlyCommands(window,receipt)
        def expire(*_):
            commands.hard_expiry()
            os._exit(124)
        def interrupt(number,_):
            raise RuntimeError('Unified window interrupted: '+str(number))
        def arm_outer():
            for sig in (signal.SIGTERM,signal.SIGINT,signal.SIGHUP): signal.signal(sig,interrupt)
            signal.signal(signal.SIGALRM,expire)
            signal.setitimer(signal.ITIMER_REAL,max(.001,window.deadline-time.monotonic()-.1))
            window.remaining()
        window.arm_outer=arm_outer
        arm_outer()
        out.mkdir(mode=0o700,exist_ok=False)
        receipt.update(deadline_monotonic=window.deadline,runner_deadline_monotonic=window.runner_deadline,
                       window_id=grant['window_id'],grant_sha256=sha(args.grant),bundle_sha256=sha(HERE/'BUNDLE.json'))
        write(out/'UNIFIED_START.json',receipt)
        write(out/'GRANT.json',grant)
        inputs=json.loads((HERE/'inputs.json').read_text())
        receipt['input_before']=verify_inputs(inputs,bundle,window)
        write(out/'INPUT_BEFORE.json',receipt['input_before'])
        window.require_runner_start()
        receipt['execution_attempts']=1
        try:
            receipt['runner_exit']=invoke_runner(window,out,arm_outer)
        except BaseException as error:
            receipt['errors'].append(dict(stage='runner',error=repr(error),traceback=traceback.format_exc()))
        # Raw inner WINDOW_END is never rewritten or promoted by this outer result.
        window.remaining(reserve=3)
        end_path=out/'case/WINDOW_END.json'
        end=json.loads(end_path.read_text()) if end_path.is_file() else {}
        receipt['runner_receipt_sha256']=sha(end_path) if end_path.is_file() else None
        receipt['postcheck']=postcheck(window,out,end,commands)
        write(out/'POSTCHECK.json',receipt['postcheck'])
        receipt['input_after']=verify_inputs(inputs,bundle,window)
        write(out/'INPUT_AFTER.json',receipt['input_after'])
        completed_status = runner_verdict(window.mode, receipt.get('runner_exit'), end)
        require(end.get('attempts')==1 and not end.get('cleanup_errors') and end.get('local_processes_stopped') is True, 'Runner cleanup/capture incomplete')
        require(receipt['postcheck']['status']=='PASS' and not receipt['errors'],'Postcheck/window failed')
        require(all(c.get('status')=='EXITED' and c.get('exit_confirmed') for c in receipt.get('readonly_commands',[])), 'Readonly child exit unverified')
        receipt['status']=completed_status
        if window.mode == REENTRY_MODE:
            receipt['diagnostic_failures'] = end['diagnostic_failures']
            receipt['acquisition_complete'] = end['acquisition_complete']
            receipt['diagnostic_pass'] = not bool(end['diagnostic_failures'])
    except BaseException as error:
        receipt['status']='FAIL'
        receipt['errors'].append(dict(stage='unified',error=repr(error),traceback=traceback.format_exc()))
    finally:
        if commands is not None:
            try:
                commands.finish()
            except BaseException as error:
                receipt['status']='FAIL'
                receipt['errors'].append(dict(stage='readonly-child-final-cleanup',error=repr(error),traceback=traceback.format_exc()))
        if out is not None and out.is_dir() and (out/'UNIFIED_START.json').is_file():
            # Still under the same alarm. No finalization grace beyond deadline.
            try:
                window.remaining(reserve=1)
                used=evidence_usage(out, out/'case', lambda: window.remaining(reserve=1))
                total=sum(used.values())
                receipt['evidence_bytes_before_final']=used
                receipt['output_bytes_before_final']=total
                receipt['elapsed_seconds']=time.monotonic()-started
                check_evidence_budget(used,len(serialized_bytes(receipt)))
                require(time.monotonic()<window.deadline and receipt['elapsed_seconds']<=299,'Unified deadline exceeded')
                write(out/'UNIFIED_END.json',receipt)
            except BaseException as error:
                # Missing final receipt is unverified; never overwrite raw evidence.
                receipt['status']='FAIL'
                receipt['errors'].append(dict(stage='finalization',error=repr(error)))
        if commands is not None and commands.active:
            # Do not cancel the absolute alarm and return while custody is unresolved.
            commands.hard_expiry()
            os._exit(124)
    try:
        print(json.dumps({'status':receipt['status'],'output':str(out) if out else None,
                          'errors':receipt['errors']}))
    finally:
        signal.setitimer(signal.ITIMER_REAL,0)
    return 0 if receipt['status'] in ('MINMAX_ZERO_DIFFERENCE_AND_CLEANUP_VERIFIED_NOT_FULL_GATE',
                                    'REENTRY_ZERO_DIFFERENCE_AND_CLEANUP_VERIFIED_NOT_FULL_GATE') else 1

if __name__=='__main__':
    sys.exit(main())
