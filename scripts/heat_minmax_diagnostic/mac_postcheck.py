"""Read-only postcheck over SSH stdin. No HID probe, browser start or signal."""
import base64
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

def identity(row):
    return {k:row[k] for k in ('pid','uid','lstart','command')}

def evaluate(expected, rows, ports, profile_ok):
    errors=[]
    before={str(row['pid']):identity(row) for row in expected['user_chrome']}
    chrome='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
    after={str(pid):identity(row) for pid,row in rows.items() if chrome in row['command']}
    if before != after: errors.append('Ordinary Chrome identity set changed')
    identities=expected['owned']
    if not identities: errors.append('Missing owned Mac identities')
    for saved in identities:
        if saved['pid'] in rows:
            errors.append('Owned PID present or reused: '+str(saved['pid']))
    if any(p['listening'] for p in ports): errors.append('Diagnostic port occupied')
    if not profile_ok: errors.append('Owned profile missing or changed')
    return dict(status='PASS' if not errors else 'FAIL',errors=errors,user_chrome_before=before,
                user_chrome_after=after,owned_absent=[p['pid'] for p in identities if p['pid'] not in rows],
                ports=ports,profile_preserved=profile_ok,readonly=True,not_a_probe=True)

def main():
    def expired(*_):
        raise TimeoutError('Mac read-only postcheck deadline')
    signal.signal(signal.SIGALRM,expired)
    signal.setitimer(signal.ITIMER_REAL,8)
    expected=json.loads(base64.b64decode(sys.argv[1],validate=True))
    deadline=time.monotonic()+8
    def command(argv):
        remain=deadline-time.monotonic()
        if remain<=0: raise TimeoutError('Mac postcheck deadline')
        return subprocess.run(argv,capture_output=True,text=True,timeout=min(2,remain),
                              env=dict(os.environ,LC_ALL='C',LANG='C'))
    p=command(['/bin/ps','-ww','-axo','pid=,ppid=,uid=,lstart=,command='])
    if p.returncode: raise RuntimeError('Cannot inspect Mac processes')
    rows={}
    for line in p.stdout.splitlines():
        parts=line.split(None,8)
        if len(parts)!=9: raise RuntimeError('Incomplete Mac process row')
        pid,ppid,uid=map(int,parts[:3])
        rows[pid]=dict(pid=pid,ppid=ppid,uid=uid,lstart=' '.join(parts[3:8]),command=parts[8])
    ports=[]
    for port in (18180,19229):
        p=command(['/usr/sbin/lsof','-nP','-iTCP:'+str(port),'-sTCP:LISTEN'])
        if p.returncode not in (0,1) or (p.returncode==1 and p.stderr.strip()): raise RuntimeError('Cannot inspect Mac port')
        ports.append(dict(port=port,listening=p.returncode==0,listing=p.stdout,stderr=p.stderr))
    profile=Path(expected['profile'])
    if not str(profile).startswith('/private/tmp/archvisual-hover-pointer.') or profile.name!='profile' or profile.parent.name!='pointer':
        raise ValueError('Unexpected owned profile path')
    # Missing, symlink, wrong owner and read/permission errors all fail; never delete it.
    profile_ok=(profile.resolve(strict=True)==profile and not profile.is_symlink()
                and profile.is_dir() and profile.stat().st_uid==os.getuid())
    result=evaluate(expected,rows,ports,profile_ok)
    print(json.dumps(result,sort_keys=True))
    signal.setitimer(signal.ITIMER_REAL,0)
    return 0 if result['status']=='PASS' else 1

if __name__=='__main__':
    sys.exit(main())
