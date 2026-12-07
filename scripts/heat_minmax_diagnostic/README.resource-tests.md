# Archived original-viewport resource tests

The 2026-11-13 resource decision retained the 1500 × 900 viewport and
1316 × 848 chart, with 128 MiB total evidence and 24 MiB per raw record.
These are the historical diagnostic's limits, not new architecture parameters
or general limits for ArchVisual. The fixture records that original decision.

The recovered tests check accounting, reserve refusal and serialization bounds.
They do not launch a browser, backend, SSH connection or native build. The Node
suite uses synthetic pixels and mocks the large artifact write; its runtime
memory requirement is larger than the bytes it actually writes.

From the ArchVisual repository root, using installed PATH Python and Node:

```bash
HEAT_MINMAX_PREPARATION="$(pwd -P)/scripts/heat_minmax_diagnostic/fixtures" \
  python3 -B scripts/heat_minmax_diagnostic/test_resource_limits.py \
  /absolute/path/to/__output__/archvisual/new-resource-python
node scripts/heat_minmax_diagnostic/test_resource_limits.cjs \
  /absolute/path/to/__output__/archvisual/new-resource-node
```

Choose new output directories with existing parent directories. The Python
environment value above supplies only an existing directory to the maintained
module's import-time path check. It is not a sealed preparation or permission
to run a real diagnostic. Neither command calls the window launcher. Manual and
automated callers use the same commands, arguments and exit status.

`fixtures/original_viewport.json` preserves the original small scenario input,
including historical paths. These fixtures exercise its resource fields; they
do not read its historical H5 file or use it as a runtime grant. Actual
diagnostics still require fresh preparation, provenance, admission and grant.

Historical evidence recorded 14 Node resource cases and 13 final Python
accounting cases passing. The Python source and scenario are byte-identical to
the original; the Node source changes only the relative scenario import.
Current Python and Node syntax checks passed. The relocated suites were not
executed. Current functional and full framework regression are waived for this
temporary archive under the user's 2026-12-06 instruction, not reported as PASS.

[ARCHIVE.resource-tests.json](ARCHIVE.resource-tests.json) records original
paths, hashes, the original review and execution receipts. Original failures
remain preserved. The ArchVisual owner will rerun the isolated suites when
scoped offline validation resumes against current source identities. These
fixtures cannot establish real browser pixels, disk throughput, process
cleanup or full framework correctness.
