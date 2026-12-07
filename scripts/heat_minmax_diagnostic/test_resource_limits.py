"""Resource partition/remaining-receipt checks only; no process or production imports."""
from pathlib import Path
import json
import sys
from window_support import EVIDENCE_CAPS,TOTAL_EVIDENCE_BYTES,check_evidence_budget,evidence_usage,prepare_window_receipt_budget

out=Path(sys.argv[1]);out.mkdir(mode=0o700,exist_ok=False)
cases=[]
def test(name,fn):fn();cases.append(dict(name=name,status='PASS'))
def deny(used,pending=0,match='exceeded'):
    try:check_evidence_budget(used,pending)
    except RuntimeError as e:assert match in str(e),str(e)
    else:raise AssertionError('Unexpected resource admission')
def equal_caps():
    assert sum(EVIDENCE_CAPS.values())==TOTAL_EVIDENCE_BYTES==128*1024*1024
    assert check_evidence_budget(dict(EVIDENCE_CAPS))==dict.fromkeys(EVIDENCE_CAPS,0)
test('exact-128MiB-partitions-fit',equal_caps)
for part in EVIDENCE_CAPS:
    test(part+'-cannot-borrow-other-reserve',lambda p=part:deny(dict.fromkeys(EVIDENCE_CAPS,0)|{p:EVIDENCE_CAPS[p]+1}))
test('final-receipt-is-counted-before-write',lambda:deny(dict(EVIDENCE_CAPS),1))
def final_fits():
    used=dict(EVIDENCE_CAPS);used['supervisor']-=4096
    assert check_evidence_budget(used,4096)==dict.fromkeys(EVIDENCE_CAPS,0)
test('exact-final-receipt-reserve-fits',final_fits)
test('boolean-count-refused',lambda:deny(dict(EVIDENCE_CAPS,supervisor=False),match='Invalid'))
test('negative-pending-refused',lambda:deny(dict(EVIDENCE_CAPS),-1,match='Invalid'))
def classify():
    files={'GRANT.json':3,'INPUT_BEFORE.json':5,'case/browser/evidence/sample-0.json':7,
        'case/browser/initializer.json':11,'case/browser/result.json':13,'case/browser.log':17,
        'case/gpu.json':19,'case/remote.log':23,'POSTCHECK.json':29,'case/WINDOW_END.json':31,
        'unexpected.log':37}
    for n,size in files.items():
        p=out/n;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b'x'*size)
    assert evidence_usage(out,out/'case')==dict(sampler=7,controller=24,supervisor=164)
test('all-logs-inputs-and-receipts-counted-as-supervisor',classify)
def reserve():
    used=dict.fromkeys(EVIDENCE_CAPS,0);used['supervisor']=EVIDENCE_CAPS['supervisor']-1024*1024
    assert check_evidence_budget(used,1024*1024)['supervisor']==0
    deny(used,1024*1024+1)
test('inner-retains-one-MiB-outer-postcheck-reserve',reserve)
def complete_receipt():
    r=dict(status='MINMAX_ZERO_DIFFERENCE_NOT_FULL_GATE',cleanup_errors=[],facts=['owned child reaped'])
    assert prepare_window_receipt_budget(dict.fromkeys(EVIDENCE_CAPS,0),r,1024*1024) is True
    assert r['status']=='MINMAX_ZERO_DIFFERENCE_NOT_FULL_GATE' and r['facts']==['owned child reaped']
test('complete-receipt-with-reserve-remains-unchanged',complete_receipt)
def fail_receipt():
    r=dict(status='MINMAX_ZERO_DIFFERENCE_NOT_FULL_GATE',cleanup_errors=[],facts=['owned child reaped'])
    used=dict.fromkeys(EVIDENCE_CAPS,0);used['supervisor']=EVIDENCE_CAPS['supervisor']-4096
    assert prepare_window_receipt_budget(used,r,1024*1024) is False
    assert r['status']=='FAIL' and r['postcheck_evidence_reserve_available'] is False
    assert r['facts']==['owned child reaped'] and len(r['cleanup_errors'])==1
    check_evidence_budget(used,len((json.dumps(r,indent=2)+'\n').encode()))
test('postcheck-reserve-denial-retains-complete-failed-cleanup-facts',fail_receipt)
def no_receipt():
    r=dict(status='MINMAX_ZERO_DIFFERENCE_NOT_FULL_GATE',cleanup_errors=[],facts=['owned child reaped'])
    used=dict.fromkeys(EVIDENCE_CAPS,0);used['supervisor']=EVIDENCE_CAPS['supervisor']
    try:prepare_window_receipt_budget(used,r,1024*1024)
    except RuntimeError as e:assert 'supervisor' in str(e)
    else:raise AssertionError('Refused evidence was falsely admitted')
    assert r['status']=='FAIL' and r['facts']==['owned child reaped']
test('no-space-propagates-refusal-without-truncation',no_receipt)
print(json.dumps(dict(status='PASS_RESOURCE_ONLY_OFFLINE',cases=cases,processes_started=False,old44Plus5Rerun=False)))
