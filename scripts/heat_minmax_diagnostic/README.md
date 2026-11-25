# Heat min/max observation diagnostic

This directory maintains the narrow Linux supervisor, owned Mac Chrome controller,
page initializer and raw RGBA sampler. Runtime code is no longer assembled in a
dated output directory. Immutable preparations contain data, pins and original
failure evidence; they are not executable source distributions.

The current migration is **preparation only, awaiting a fresh central grant**.
The user selected independent PATH Python, no parent Python lease, central host
and diagnostic-browser exclusivity, and unchanged existing child-repository locks.
`EXECUTION.json` and the hashed central admission must agree on that policy.

Use the caller's PATH `python3`; Python children use `sys.executable`. No interpreter
selection, parent environment sourcing, environment preparation or Python lock is
implemented here. Validation metadata pins one observed environment for a
specific experiment; they do not impose package versions on ArchVisual runtime.

## Preserved observation contract

- Original viewport 1500×900, chart 1316×848, DPR1, row16px, column1px, ramp row0.
- Only min → max → leave-neutral → min, with initial/final neutral observations.
- Independent precision4 expectations 0.0000/1.0000; whole statistics canvas RGBA
  zero tolerance, four complete RGBA buffers per observation. No missing decision.
- Total128MiB: sampler80MiB, controller32MiB, supervisor16MiB; per raw24MiB.
  Three raw groups hold71421984 base64 bytes; preserve metadata and failure reserve.
- Original 180-member sampler evidence and original Linux CSV/H5/result paths
  remain readable and hash-bound. Maintained code is pinned separately.
- Preserve baseline FAIL82/max12 and all subsequent cleanup failures. This one
  observation cannot establish a full browser or framework gate.

## Deadline and custody

`launch.sh <not-after-epoch-floor> <sealed-preparation> <fresh-grant>` is the sole
planned execution entry. Pure Bash argument/deadline bounds precede GNU timeout;
Python startup, imports and all further work occur inside it. The existing
7-second margin reserves5 seconds TERM→KILL and2 seconds launch/rounding slack,
both within the grant end. The internal absolute budget inherits the launch time
and finishes before TERM; startup consumes that budget. Body90, cleanup75 and
postcheck20 remain maximum/reserved allocations, never a renewed timeout.
The supervisor verifies its actual direct timeout parent (UID, executable,
arguments, process group and stable start ticks); environment variables alone
are not evidence that timeout is present. Permission failures remain refusals.

Two Mac checks remain in order: before backend, then before Chrome. No third
admission probe. Postcheck is the existing cleanup verification, not a new probe.
Token/profile/CDP authentication and exact Popen/pidfd/descendant custody remain.
GNU timeout is only the final bound:124/137 or missing receipts means failure,
never proof that new-session descendants or remote Chrome were cleared.

## Preparation and offline checks

The min/max `prepare.py` below is the historical migration entry for its exact
sealed source baseline. It rejects changed production inputs and directory
membership; the later `heat_reentry_diagnostic` directory is not in that baseline.
It is therefore not a general preparation command for the current main branch.
Keep those refusals and original preparations; do not update historical pins to
make the command pass.

Run `python3 -B prepare.py --origin <sealed-9mdj11jp> --output <new-directory>
--run-output-root <explicit-output-root>` from this directory. It preserves old
evidence, rejects production drift, accounts for this new source directory and
records actual PATH tool/package metadata without installing anything. Parent
environment declarations/metadata remain in a historical record and are excluded
from current runtime admission. Output preparation refuses source and original
evidence directory overlap before creating a directory. Existing
27 resource and44+5 sampler evidence is reused with its original applicability.

The original entry checks are selected explicitly with `python3 -B test_entry.py
EntryBudgetTests MaintainedPathsTests TimeoutIdentityTests PreparationIsolationTests
CentralResourcesTests`. Running the whole file also includes the later re-entry
checks: `HEAT_REENTRY_FIXTURE_ROOT` must name an existing isolated temporary-output
root, and `ARCHVISUAL_REENTRY_WRITER_FIXTURE` must name the preserved synthetic
writer evidence. These checks do not run a real browser.
`node test_migration.cjs <original-sampler-evidence-directory>`
checks maintained module loading and exact original input access, without loading
Playwright or production modules.
JavaScript syntax checks and static review do not exercise a browser. A real run
requires independent review, fresh input/environment pins, an exact central
exclusive-resource admission and a new299-second grant.

The separate same-max re-entry diagnostic uses this supervisor and its own
preparation entry, invoked from the ArchVisual repository root:

```bash
python3 -B scripts/heat_reentry_diagnostic/prepare.py \
  --output <new-absolute-preparation-directory> \
  --run-output-root <existing-absolute-output-directory> \
  --node-modules <existing-absolute-node_modules-directory>
```

This fixed experiment requires the hash-bound proposal and historical evidence
named in its sources, plus the existing independent PATH environment. These
records are not distributed with the repository; a clean checkout alone is
insufficient. Preparation neither starts a service/browser nor grants execution.
Its two library pages perform identical actions and are not the formal
product/reference comparison. Existing offline fixtures validate observation and
refusal logic only. A real run still requires fresh input/resource admission and
an authorized browser-control method; neither a historical grant nor this script
overrides the active browser-control policy.

The old central external wrapper sourced the parent's shared_env.sh and held its
Python environment SH lock. That is a parent-.venv reader lease, not a generic
host/browser lock. ArchVisual's AGENTS.md and spec_archvisual.md (2026-11-05)
forbid moving it into this independent repository. The user explicitly ruled out
that lease for this diagnostic. No replacement OS resource lock is invented.
Central admission declares exclusive use of the named Linux host, the Mac test
browser and ports18180/19229 for the exact owner/window/interval; ordinary user
Chrome remains protected by the existing probes and custody checks. This is a
central coordination declaration, not proof that all system writers are controlled.
The existing `.archvisual-release.lock` remains exclusive and release-only;
this non-build diagnostic neither acquires nor changes it. Central must exclude
conflicting release work throughout the window. Compiler/Python locks are unused.
