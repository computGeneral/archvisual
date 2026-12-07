# Archived offline cleanup tests

These two reviewed test sources were recovered from the 2026-11-12 private
cleanup preparation on 2026-12-06. They exercise `local_cleanup.py` beside them.
They do not launch a backend, browser, SSH connection or native build. Process
identity, `/proc`, signals, pidfds, time and waiting are mocked by the tests.

From the ArchVisual repository root, use its independent PATH Python:

```bash
ARCHVISUAL_OUTPUT_ROOT=/absolute/path/to/__output__/archvisual \
  python3 -B scripts/heat_minmax_diagnostic/test_local_cleanup.py
ARCHVISUAL_OUTPUT_ROOT=/absolute/path/to/__output__/archvisual \
  python3 -B scripts/heat_minmax_diagnostic/test_backend_cleanup.py
```

Without the output override, the existing `scripts/paths.py` policy uses
ArchVisual's `__output__/`. Reports are preserved under
`heat_local_cleanup_fixtures/` and `heat_backend_cleanup_fixtures/`; numbered
JSON reports include the actual source identity, assertions, failures and exit
result. Manual and automated callers use these same commands and exit codes.
The scripts use only the standard library and do not install dependencies.

The original two suites recorded 16 tests / 102 fixture cases and 25 tests /
74 fixture cases passing. These are historical results for the original helper,
not a claim that the current helper or this relocated invocation has passed.
The maintained helper also records authenticated descendant identities.

For this archive, only the report destination in each `main()` changed to use
the existing output policy. Test definitions and assertions are unchanged.
Syntax and the assertion AST comparison passed. Current fixture execution and
full framework regression were waived for this temporary archive under the
user's 2026-12-06 instruction; neither is reported as PASS.

Exact original paths, hashes, input version and evidence are recorded in
[ARCHIVE.cleanup-tests.json](ARCHIVE.cleanup-tests.json). Original output
packages and historical failure records are preserved separately; they are not
runtime dependencies of these tests. Prior real cleanup failures remain FAIL.
Mock success does not authenticate real PID ownership, kernel permissions,
browser pixels, timing or successful cleanup of a real process.

The original ArchVisual owner is responsible for running these two isolated
suites against then-current sources when scoped offline validation resumes.
A real browser/backend window still requires its own authorization and resource
admission. This archive adds no product behavior or general permission to signal
processes, and does not enable the unapproved Line rendering changes.
