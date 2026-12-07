# Fixed historical hover-evidence inspection

These scripts preserve the approved offline investigation of the 2026-11-12
hover baseline failure: 82 differing composite channels, maximum difference 12.
They inspect saved RGBA and source text. They do not launch a browser, Canvas,
backend, SSH connection or model, and they do not change the original failure.

This is a fixed-case archive. Both entries require the exact four original
browser input files listed in
[ARCHIVE.provenance.json](ARCHIVE.provenance.json). Different input bytes are
rejected because the historical report contains baseline-specific explanations.
The original images and reports stay in their evidence directory, outside Git.

From the ArchVisual repository root, with installed PATH Node:

```bash
node scripts/heat_evidence_inspection/review_rgba.cjs \
  /absolute/path/to/original/browser \
  /absolute/path/to/__output__/archvisual/new-rgba-review
node scripts/heat_evidence_inspection/review_source.cjs \
  /absolute/path/to/archvisual-source-snapshot \
  /absolute/path/to/original/browser \
  /absolute/path/to/__output__/archvisual/new-source-review
```

Input and output arguments must be absolute. Output directories must be new,
separate from the input directory and located under an `__output__` path.
Create parent directories first. Manual and automated callers use these same
commands and exit codes. Neither entry installs packages or writes its source
directory or the input evidence.

`review_rgba.cjs` retains the original pixel comparison, row mapping and
source-over calculation body. Its report is a historical explanation, not a
general pixel oracle. `review_source.cjs` reads the explicitly supplied source
tree and reports whether its bytes match the capture; a mismatch is not hidden.
Generating either report is not a browser PASS or proof of the unique cause of
the old difference. Prior limitations, observer effects and the baseline FAIL
remain in the generated reports.

The source was archived on 2026-12-07 under the user's 2026-12-06 instruction.
Changes are limited to explicit input/source/output paths, immutable original
input checks, and referencing the maintained script in output hashes. Node
syntax passed and the five original input identities were rechecked. The
relocated tools were not run against data. Their current functional and full
framework regression are waived for this temporary archive, not reported as
PASS. Original investigation and independent-review paths/hashes are recorded
in the provenance file.

The original ArchVisual owner performs the fixed-data offline recheck when
that validation is resumed. Applying these tools to another baseline, changing
their report semantics, or running a new live diagnosis requires separately
reviewed scope. No old browser grant is preserved as a reusable permission.
