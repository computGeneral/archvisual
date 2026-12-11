# ArchVisual

A web-based visualization tool for exploring and analyzing architectural data using Django and HDF5.

## Requirements

- Python 3.10 or newer (compatibility depends on the installed packages)
- Bash (including macOS Bash 3.2) for shell wrappers; tar for release packaging

## Running with the current Python

ArchVisual uses `python3` from your terminal's `PATH`. This normally selects the
system Python; an activated virtual environment works through the same PATH.
Python build subprocesses use `sys.executable` to stay with the invoking
interpreter. No interpreter selection variable or setup script is required.

From this repository's root:

```bash
bash run_visual.sh 8000
# Or run Django directly:
python3 -B archvisual.py runserver 0.0.0.0:8000

python3 -B archvisual.py check
python3 -B archvisual.py test dataviewer --noinput
python3 -B build_visual.py
# Limit parallel C compiler jobs explicitly:
python3 -B build_visual.py -j 4
```

The environment must already provide Django, pandas, NumPy and PyTables
with their dependencies. Nuitka is needed for compilation.
Scripts use installed packages without comparing versions, creating a virtual
environment or installing dependencies. A missing or incompatible dependency
reports its actual import/build error. `requirements.txt` remains a reference
version list and a dependency input for the parent workspace. Release-only
compiler pins are in `requirements-release.txt`, so preparing the parent's
runtime environment does not install Nuitka. Provision that pin separately for
a release build under the intended environment's package-management policy.
Running and building ArchVisual do not read either file or require matching
versions.

If a package is missing, install it into the Python environment you intend to
use. For example, `python3 -m pip install tables` installs that
package where pip is permitted to manage dependencies. Use your system's
package-management policy when it manages Python packages.

ArchVisual is independent of parent repository environment scripts.
`scripts/paths.py` handles output paths only. Build, static, upload temporary
and test outputs default to this repository's `__output__/`.
`ARCHVISUAL_OUTPUT_ROOT` optionally overrides that root; `ARCHVISUAL_STATIC_ROOT`,
`ARCHVISUAL_TEMP_ROOT` and `ARCHVISUAL_RELEASE_DIR` override individual paths.
Relative overrides are anchored to the ArchVisual root, independent of the
caller's directory. Source-path protection and existing
`ARCHEXPLOR_ARCHVISUAL_*` output aliases are retained.

Releases use `bash rel_visual.sh [-j N] [maj|mid|min]`. Omit the version
argument to rebuild and release the current version. The release lock protects
version updates; builds use an isolated staging directory, verify archives
before publication and retain rollback protection. This lock controls release
publication, not the Python environment.

## CSV conversion scripts

```bash
python3 scripts/csv2hdf.py -i metrics.csv -o metrics.h5
python3 scripts/csv2json.py metrics.csv -o metrics.json
```

## Input Data Format

### HDF5 Files

ArchVisual primarily works with **HDF5 (Hierarchical Data Format 5)** files for efficient data storage and retrieval.

**File Requirements:**
- File extension: `.h5` or `.hdf5`
- Format: HDF5 binary format
- Supported data types: Numeric arrays, tables, and hierarchical datasets

**Example HDF5 File Structure:**
```
mydata.h5
├── /dataset1
│   └── (numerical array or table data)
├── /dataset2
│   └── (numerical array or table data)
└── /metadata
    └── (optional metadata)
```

**Creating HDF5 Files with Python:**
```python
import pandas as pd

# Create sample data
data = pd.DataFrame({
    'column1': [1, 2, 3, 4, 5],
    'column2': [10.5, 20.3, 15.7, 30.2, 25.1]
})

# Save to HDF5
data.to_hdf('mydata.h5', key='dataset', mode='w')
```

**Reading HDF5 Files:**
```python
import pandas as pd

# Read HDF5 file
data = pd.read_hdf('mydata.h5', key='dataset')
print(data)
```

### CSV Files

ArchVisual also supports **CSV (Comma-Separated Values)** files as an alternative input format.

**File Requirements:**
- File extension: `.csv`
- One metric per row, one sample per column. A `sample`/`Samples` header carries
  sample labels; an empty top-left header cell is also supported. Headerless
  files retain the first metric and use ordinal sample labels.

CSV loading (upload or server path) and `scripts/csv2hdf.py` accept an optional
`samplePeriod` metadata row, for example:

```csv
sample,100,200,300,400
samplePeriod,100
traffic_bytes,64,128,32,96
active_cycles,80,90,70,85
```

`samplePeriod` is case insensitive and contains one finite positive number;
trailing empty cells are allowed. The row may appear before or after the sample
header or metrics. It is excluded from the metrics and written to the H5
`config` Series as `SamplePeriod`; sample labels and metric values are retained
in the sample-by-metric `data` DataFrame. Invalid or duplicate metadata rows
report an error.

MetricViewer displays `config.SamplePeriod` in the read-only sample-period field
for the active file, in both Line and Heat modes. Missing metadata leaves the
field empty, including for older CSV files: no default of 100 and no inference
from sample-label differences. Existing H5 `config.SamplePeriod` is honored.
Metric/Trace range synchronization requires a valid period and retains the
existing sample-index/time-unit convention; this field does not declare sample
labels to be physical timestamps.

## Server Management

### Starting the Server

```bash
bash ./run_visual.sh 8000
```

Or use the provided shell script:

```bash
bash ./run_visual.sh 8000
```

**Note:** The default port is 8086 if not specified.

### Accessing the Application

Open your web browser and navigate to:

```
http://localhost:8000/
```

Or replace `localhost` with your server's IP address if running remotely.




## MetricViewer renderer optimization (future work)

Line and Heat currently use **Canvas**; there is no renderer selector or automatic
switching threshold. SVG remains a candidate for future Line optimization.

- **Line:** SVG is worth evaluating when a moderate number of curves contain many
  samples. A curve can use one SVG path rather than one element per sample,
  although point symbols, labels and other decorations also contribute to cost.
  Sample count alone cannot determine which renderer is faster.
- **Small Line plots:** current measurements show little difference, without a
  consistent winner. More curves, frequent updates, browser implementation and
  hardware acceleration can change the result.
- **Heat:** retain Canvas as the current preference for many independently colored
  cells. The relevant size is the visible rows multiplied by visible columns,
  since Heat renders visible windows. A direct Heat Canvas/SVG comparison has
  **not** been measured; this preference is not a measured speedup claim.

The 2026-11-10 Line diagnostic used a 10,000-metric by 10,000-sample H5 dataset,
selecting only 8 then 32 curves, with all queried values and curve styles retained:

| Operation | Canvas | SVG |
|---|---:|---:|
| First Plot, 8 curves with 10,000 samples each | 2.936 s | 0.729 s |
| Append curves to reach 32 total | 10.543 s | 2.330 s |

These are medians of three alternating rounds in headless Chrome 146 with
**software rendering**, measured from request dispatch through response handling
and two animation-frame opportunities, not physical display completion. A
separate single-round 15-sample comparison showed little difference. These
results do not establish desktop GPU performance or a universal sample threshold.

Before changing the default, compare real desktop browsers with hardware
acceleration, larger curve counts, redraw/interaction latency and memory use.
Verify zoom/pan, tooltips/pins/markers, stacking, group deletion, Reload, split
panels, Metric–Trace synchronization and Line/Heat switching. Any future automatic
selection needs measured crossover points and must preserve every sample and its
precision. Renderer choice affects frontend drawing, not H5 reading itself.
See the [ECharts renderer guidance](https://echarts.apache.org/handbook/en/best-practices/canvas-vs-svg/).

## MetricViewer Heat mode

**Load → reload** rereads the active panel's current CSV/H5 and keeps existing
Line/Heat plots, metric order, display settings, zoom and scroll. Server files
reload from their last successfully loaded path; local files ask you to select
the same filename again (the browser does not expose a reusable disk path).
Canceling or a read/validation failure keeps the current plots and data. Missing
metrics retain their positions with no values and an explicit notice; they can
recover on a later reload. Heat statistics refresh from all samples in the new
file. A shorter file clamps the visible sample range. Other split panels are
unaffected, and pinned Line cards remain frozen snapshots.

Load an `.h5` file through **Load → Local File / Server File**, choose
**Heat** in the Line/Heat selector, search for metrics (press Enter), and click **Plot**.
Each **Plot** appends a new heatmap below the existing ones, containing only
the metrics selected for that Plot. Multiple maps use compact, row-based heights
(minimum **140 px**) and **6 px** spacing. The default top margin is **52 px**,
with extra room for long sample labels; bottom space is **40 px**. Single maps
fill the panel. The same metric may appear in several maps.
Heat does not require a group name. Every row represents one selected metric
instance and every sample cell represents one sample, in the file's original order.
Hover a cell for the full metric name, sample label and raw value.

- Each map has independent **Color / Min / Max** settings and its own color bar.
  The complete color bar is centered below the visible **sample grid**,
  with an **8 px** gap. Its endpoint labels stay visible in narrow plots by
  shortening the bar and reducing the label font as needed.
  Adding another map does not change existing maps' color bounds.
- **Shared raw scale** compares absolute values across metrics within that map. Auto
  bounds use all selected samples and stay fixed while scrolling or zooming.
  Set **Min / Max** to choose explicit color bounds; values outside the color
  bounds retain their original tooltip values.
- **Per-metric normalized** compares each metric's trend using its full-row minimum
  and maximum. Constant rows map to 0. Raw values remain available in tooltips.
- The three **min / avg / max** columns immediately to the right summarize
  every sample in the loaded file for each metric. Their square cells follow
  **Cell size** (16 or 8 px) and stay fixed while sample columns zoom;
  they track metric rows when scrolling. Hover for full raw values.
  Column titles are vertical at 8 px to avoid overlap.
  Statistics share the map’s color scale. **avg** is the
  arithmetic mean of valid samples, including zero; missing samples are skipped.
  An entirely missing row stays gray. Start/End and panning do not change these
  full-file statistics. Ratio metrics use the sample mean. Statistics are cached
  after data queries and refreshed when the file reloads.
- Gray cells mean missing or nonfinite values; valid zero values use the normal
  color scale. Missing or nonnumeric metric columns produce an explicit error.
- Cells start at **16 × 16 CSS px**. Choose **16×16** or **8×8** using
  **Cell size** in any map's right sidebar. This sets the row height and resets
  sample columns to the chosen width for every map in that panel; split panels
  remain independent. New plots, Clear, Reload, file loads and Line/Heat switches
  retain the choice on the current page; refreshing the page restores 16×16.
  At 16 px, every visible metric row has a label. At 8 px, labels are spaced to
  avoid overlap; all metric rows and samples remain, with full names in tooltips.
  Use **Ctrl+wheel** to zoom sample columns, centered on the sample under the
  pointer. The minimum is **1 CSS px or 1 device pixel, whichever is larger**;
  the chosen cell size sets the maximum unless that physical minimum is larger.
  Zoom-out also stops when the selected range fits the viewport.
  Maps in the same panel share horizontal zoom, panning and Start/End so their
  samples stay aligned. Scroll vertically through the list of maps.
  Use **Shift+wheel** to pan horizontally, or use the horizontal/vertical
  scrollbars. Ordinary wheel gestures retain native vertical scrolling, over
  both data cells and metric labels. At narrow scales
  fewer x-axis labels are shown; every sample still has its own cell.
  Enter sample labels into **Start / End** and press Enter to select a range.
  Data is rendered by visible windows without merging or downsampling samples.
- Each map places its title, **Cell size / Color / Min / Max**, dynamic status and
  sample/value explanations and instructions **inside the right sidebar**.
  The four controls are equally **100 px** wide; hover Color to read its full
  selected label. The sidebar defaults to **180 px**. **Drag its left edge**
  to resize between **0 and 400 px**; at **0 px** the sidebar is hidden. Drag
  the plot's rightmost **8 px** edge left to show it again. This drag area
  overlays the plot and reserves no sidebar width. Every map in the same panel
  resizes together, keeping sample axes aligned; split panels remain independent.
  Focus the edge and use Left/Right (10 px), Home or End for keyboard resizing.
  New plots, mode switches, Clear and H5 reload retain the panel sidebar width.
  Status and instructions wrap and scroll without changing the plot height.
  Narrow panels scroll horizontally to reach the sidebar. Heat adds no extra
  control row to the main page toolbar.
- **Line / Heat** switches retain Plot groups, metrics and the selected sample range.
  Template export/import also preserves the groups and per-map color settings.
  Each split panel keeps its own data, mode, horizontal scale and color settings.
  **Clear** removes all groups in the active panel. In either mode, each group
  has a **⋯** menu with **Remove metric…** and **Remove group**. The metric list
  scrolls and supports Up/Down and Enter, including overlapping Line curves.
  Click a Line curve or a Heat cell, then press **Delete** to remove that metric
  only from its group; **Shift+Delete** removes the selected group. Selecting
  only a group does not make Delete remove the whole group. An empty group is
  removed automatically. Heat group actions remain available with the sidebar
  hidden. Removal affects the current plot selection, not the source file.
- Reloading a file refreshes values and retains metrics present in the new file;
  absent metrics are reported in the panel's status bar.

Compatible H5 files contain `/data` (pandas DataFrame: rows=samples,
columns=metric names) and optional `/config`. Perfmodel's generated
`*_perf_metric_*.h5` files use this structure. The x-axis displays sample labels;
Heat does not infer a physical time unit from the file name.

Heat draws visible sample cells directly in a transparent Canvas from the original
sample arrays. ECharts still draws the axes, color legend and min/avg/max columns.
This avoids allocating an ECharts data/rectangle object for every visible sample;
it does not aggregate samples, change numeric precision or alter H5 loading.
Hover, legend highlighting and selection use the same row/sample coordinates.
Sampling cells share device-pixel-aligned fill, border and hit geometry; each
edge moves at most half a device pixel. A map can reuse the clean overlapping
part of its previous sampling viewport only when data, colors, geometry and DPR
match and all shared edges translate by the same integer device-pixel offset.
Other frames redraw completely. This cache covers only the visible samples,
and is released when the map is offscreen or its panel is hidden; the displayed
frame, data and selection are retained. Clear/Delete releases the renderer,
and switching to Line suspends its sample bitmaps. Cache allocation/copy failure
falls back to complete drawing. The internal `bitmapReuse: false` renderer option
uses identical geometry with no clean cache; it is a test control, not a menu.
DPR changes invalidate both panels. Resolution, resize and focus events provide
immediate checks; a 250 ms DPR-only check covers delayed browser events while
Heat maps exist. Removing all Heat maps or switching both panels to Line stops
this watcher. Hidden maps rebuild at the current DPR before display.
Dense plots retain the original ECharts
hover-layer blending with a temporary transparent highlight Canvas. Sample hover
allocates only a small patch; legend hover can use a full visible-grid highlight
bitmap, which is released when the highlight ends.

The legend adapter in `metric_heat.js` uses the bundled ECharts 5.5.0 view's
indicator, hover range and hover-layer threshold. Revalidate this adapter when
upgrading ECharts.
`metric_heat_canvas.js` owns sample drawing, hit testing and local hover updates;
it does not own queries or compute full-file statistics.

Validation from the ArchVisual repository root:

```bash
python3 -B archvisual.py check
python3 -B archvisual.py test dataviewer --noinput
node dataviewer/test_metric_heat.cjs
node --test scripts/test_heat_canvas.cjs
node scripts/test_heat_bitmap_cache.cjs
```

Heat viewport stability is covered by an additional browser regression. With
Playwright available to Node and a local Chrome executable, start ArchVisual
and run from the repository root:

```bash
node dataviewer/test_heat_stability.cjs http://127.0.0.1:8000
node dataviewer/test_heat_scale.cjs http://127.0.0.1:8000
node dataviewer/test_heat_multiple_plot.cjs http://127.0.0.1:8000
node dataviewer/test_heat_statistics.cjs http://127.0.0.1:8000
```

The test keeps ordinary scrollbars visible and checks idle repaint, resize
feedback, fractional split dimensions, scrolling and tooltip stability.
`HEAT_TEST_CHROME` selects another Chrome executable; `HEAT_TEST_OUTPUT` selects
a report directory under the repository output tree. The scale regression
checks Ctrl+wheel zoom limits, ordinary scrolling, fixed row height, exact raw cells, pointer anchoring,
last-sample access and independent split-panel scales. Set `HEAT_TEST_FIXTURE`
to a sufficiently long H5 (for example 10,000 samples) for the explicit 1px
limit check; `scripts/test_heat_zoom_fit.cjs` covers shorter datasets and the
viewport fit floor. The multiple
Plot regression covers real Plot clicks, linked horizontal views, independent
colors, templates, out-of-order requests, Clear/Delete, reload and multi-map
layout stability. It also verifies compact controls and sidebar instructions,
error-status wrapping, shared drag resizing and limits, pointer cleanup,
keyboard resizing, hidden sidebar state and real edge-drag reopening (including
1–10 px widths), and real control clicks after narrow-panel horizontal scrolling.
`HEAT_TEST_RELOAD_FIXTURE` optionally selects a different H5 for its reload check. Template test artifacts are written under the output tree.
The statistics regression uses the locally selected Python to generate H5 fixtures and
independent math.fsum reference means under its output directory.

Canvas pixel and lifecycle checks use a dedicated server and explicit output
paths (Playwright and Chrome must already be installed):

```bash
node scripts/test_heat_canvas_browser.cjs http://127.0.0.1:8000 /path/to/output/heat-pixels
node scripts/test_heat_canvas_lifecycle.cjs http://127.0.0.1:8000 /path/to/output/heat-lifecycle
node scripts/test_heat_cell_size.cjs http://127.0.0.1:8000 /path/to/output/heat-cell-size
```

The pixel test generates a small metric fixture with 10,000 samples and compares
sampling RGBA bytes between bitmap reuse and uncached drawing at DPR 1, 1.25,
1.3, 1.5 and 2 with both 16px and 8px cells. It independently checks original
values, ECharts colors and statistics; legacy sample pixels are recorded
separately because device alignment changes edge antialiasing. It includes
missing values, manual/per-metric color scales, hover, legend highlighting and
actual copied frames during dense panning. The lifecycle test covers idle dual
panel DPR changes, hidden-panel cache release, group replacement, Line/Heat
transitions and repeated Plot/Clear/Delete. The Node cache test injects optional
cache failures and checks release/recovery; it does not simulate GPU exhaustion.

Each sample column keeps at least one device pixel: the CSS width floor is
1 CSS px at DPR >= 1; below 1 it is `(ceil(100 / DPR) + 1) / 100` CSS px,
combined with the viewport-fit floor. Rounding up and adding 0.01 CSS px
headroom prevents reciprocal/grid roundoff from collapsing adjacent pixel
boundaries. DPR 0.5 uses 2.01 CSS px per sample; DPR 0.75 uses 1.35 CSS px. At extremely low
DPR this physical minimum takes precedence over the selected horizontal cell
size; metric row heights stay at 8 or 16 CSS pixels. DPR changes recheck both
panels before drawing. Returning to a higher DPR preserves the current width
until the user zooms out.

Scoped validation record (2026-11-17): the maintained pixel test completed
all 10 cell-size/DPR configurations across three separate browser runs,
using the fixed pixel-a-v1, pixel-b-v1 and pixel-c-v1 shards. All three runs
returned zero, and all 430 strict pixel-comparison records had zero differences.
This is a complete matrix aggregate, not a single uninterrupted browser run.
The same test file still runs all 10 configurations by default; an optional
third argument selects one of those three fixed shards.

The current lifecycle validation passed all 9 checks. Earlier Mac/Chrome
validation had reported an independent ECharts statistic-pixel mismatch on
the frozen previous implementation as well as the candidate. That historical
failure is retained; the current matrix result follows the reviewed test-design
corrections and does not retroactively turn the earlier runs into passes.
The standalone device-floor test below, including its below-1 DPR cases, was
not rerun in this validation batch. These results do not establish full
production acceptance or a pass of the parent repository's framework regression.
The device-floor test uses an existing 80-metric, 10,000-sample `seams.h5`
fixture and writes only its report:

```bash
node scripts/test_heat_device_floor.cjs http://127.0.0.1:8000 /path/to/new-output /path/to/seams.h5
```

It checks actual device boundaries, raw values, native pointer selection,
strict sampling RGBA, viewport-fit limits and both panels during DPR changes.
It does not replace the independent statistic-pixel regression above.

The cell-size test checks linked maps, independent panels, metric labels, zoom
limits, original array reuse and settings across real CSV/H5 reloads and mode changes.
Use a new output directory for each test run. These tests do not establish
long-term browser memory use or performance on every graphics device.

## Metric / Trace keyboard synchronization

In **Metric vs. Trace**, enable MetricViewer's **Sync** checkbox, then click
inside the Trace timeline to focus its keyboard controls. `a` pans left and
`d` / `e` pan right; `Shift+A` / `Shift+D` use the larger existing pan step.
The Metric sample range follows the Trace pan. Turning Sync off keeps Metric
independent. Received Trace updates do not echo a rounded Metric range back
into a Trace zoom; user changes in Metric still synchronize to Trace.

Keyboard synchronization is covered by a browser regression using actual
key events, the example H5, and a minimal Catapult trace. It checks normal and
high pixel density, rapid repeated panning, Sync off, and standalone Trace:

```bash
node dataviewer/test_trace_metric_sync.cjs http://127.0.0.1:8000
```

`TRACE_SYNC_CHROME` selects Chrome; `TRACE_SYNC_TEST_OUTPUT` selects a report
directory under the repository output tree. Playwright must be available to Node.
The existing time conversion and Trace display padding remain unchanged.

## Safe release packaging

From the ArchVisual repository root, run `bash rel_visual.sh` to rebuild and
release the version currently recorded in `version.txt`, without incrementing
it. Pass `min`, `mid` or `maj` to increment the patch, minor or major version.

Both build and release entrypoints accept `-j N` (or `--jobs N`), where N
is a positive integer limiting parallel C compiler jobs. Omitting it keeps
Nuitka's default; it does not force a single job. On the release entrypoint,
the option can appear before or after the version increment:

```bash
python3 -B build_visual.py -j 4
bash rel_visual.sh -j 4          # rebuild the current version
bash rel_visual.sh min -j 4      # bump the patch version
```

Invalid or missing job counts fail before build cleanup or release staging.
This option controls compilation concurrency, not the running web service
or archive compression. More jobs can require more memory.

A validated rebuild atomically replaces an existing package with the same
version and platform; build or publication failures preserve the previous
package through the rollback protocol below.

The script uses the locally selected Python and serializes releases
with a source-project release lock, even when output overrides differ. The lock
uses Python's standard-library `fcntl.flock` on macOS and Linux; no external
`flock` command is required. It builds
inside a unique directory under `__output__/.release-staging/`; regular standalone build outputs
and existing release packages are kept separate.

On macOS, the build produces a command-line standalone directory for the
invoking Python's architecture. Packaging preserves that directory's runtime
libraries and code signatures.

Validated packages are published under `__output__/releases/` as
`archvisual.<version>.<system>.<machine>.tar.bz2`, for example
`archvisual.0.4.1.linux.x86_64.tar.bz2`. Source `version.txt` stays at its old
value while building and validating. The temporary archive is atomically
renamed into place, then the version is atomically updated. Publication errors
restore the previous archive/version; a failed rollback retains recovery
artifacts and reports their location. Cleanup failures after a completed
publication are reported separately. Package permissions follow the current umask.

`ARCHVISUAL_RELEASE_DIR` overrides the release destination. The legacy
`ARCHEXPLOR_ARCHVISUAL_RELEASE_DIR` and `ARCHEXPLOR_ARCHVISUAL_OUTPUT_DIR` remain
fallbacks for safe destinations; locations inside cleaned output/build/static
or release-staging directories are rejected. Existing packages are not moved
automatically. `build_visual.py` retains its standalone output layout.

The archive temporary file lives beside its final destination. Staged version
files must share a filesystem with source `version.txt`; cross-filesystem
copy fallback is deliberately avoided for atomic publication. This is a
rollback protocol around two atomic file replacements, not a crash-durable
multi-file transaction.

Release failure-path tests use isolated repositories and injected build/tar
failures; they do not compile Nuitka or publish a real release:

```bash
python3 -B -m unittest scripts.test_paths scripts.test_release_visual scripts.test_conversion_scripts -v
```
