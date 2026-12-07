# Archived evidence-write refusal tests

`test_sink_failures.cjs` is the byte-identical, reviewed five-case test from the
2026-11-13 min/max sampler preparation. It checks expiry before file reads,
required output budgets, exclusive-write collisions, unknown completion after
a deadline, and preservation of the original failure when its receipt write
also fails. It does not launch a browser, import product rendering code or
control real processes.

From the ArchVisual repository root, create a new empty output directory under
`__output__`, then run the same entry for manual or automated use:

```bash
node scripts/heat_minmax_diagnostic/sampler/test_sink_failures.cjs \
  /absolute/path/to/__output__/archvisual/new-sink-test
```

The directory must already exist; case subdirectories must not exist. Preserve
stdout and the generated case files together. The test reports FAIL with a
nonzero exit when an assertion fails. It needs Node builtins and the maintained
sampler helpers, not an installed browser or the original input dataset.

Historical execution recorded five cases passing against its pinned helpers.
Current syntax and byte comparison passed, but the relocated test was not run.
Current functional and framework regression are waived for this temporary
archive under the user's 2026-12-06 instruction; old PASS does not establish
current helper correctness. Original inputs, result and source pins are in
[ARCHIVE.sink-tests.json](ARCHIVE.sink-tests.json).

The original ArchVisual owner will run the isolated test when scoped offline
validation resumes with current source identities. Original failures remain
preserved; these synthetic tests do not establish real pixels or process
cleanup. This archive adds no behavior to the diagnostic runner or product.
