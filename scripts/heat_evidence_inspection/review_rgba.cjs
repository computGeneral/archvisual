'use strict';
// Offline evidence inspection only. No browser, Canvas, network, Python, or process launch.
// Usage: node review_rgba.cjs <BASELINE_BROWSER_DIRECTORY> <NEW_OUTPUT_DIRECTORY>
// Writes report files only into the explicitly requested new output directory.
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const assert = require('node:assert/strict');
if (process.argv.length !== 4 || !path.isAbsolute(process.argv[2]) || !path.isAbsolute(process.argv[3]))
    throw Error('Usage: node review_rgba.cjs <absolute-original-browser-directory> <absolute-new-output-directory>');
const input = path.resolve(process.argv[2]);
const output = path.resolve(process.argv[3]);
if (!output.split(path.sep).includes('__output__') || output === input || output.startsWith(input + path.sep))
    throw Error('Separate __output__ directory required');
const baselinePins = require('./ARCHIVE.provenance.json').baseline_input_sha256;
fs.mkdirSync(output, {mode: 0o700});
const inputNames = ['statistic-hover-original.json', 'statistic-hover-layers.json', 'result.json', 'colors.csv'];
const sha = bytes => crypto.createHash('sha256').update(bytes).digest('hex');
const inputBytes = Object.fromEntries(inputNames.map(n => [n, fs.readFileSync(path.join(input, n))]));
const inputSha256 = Object.fromEntries(inputNames.map(n => [n, sha(inputBytes[n])]));
for (const [name, expected] of Object.entries(baselinePins)) assert.equal(inputSha256[name], expected, 'Fixed historical input: ' + name);
const original = JSON.parse(inputBytes[inputNames[0]]), layers = JSON.parse(inputBytes[inputNames[1]]);
const result = JSON.parse(inputBytes[inputNames[2]]);
assert.equal(original.mode, 'statistic-hover-baseline');
assert.equal(original.inputSha256['colors.csv'], inputSha256['colors.csv']);
assert.deepEqual(original.sourceSha256, layers.sourceSha256);
assert.deepEqual(original.sourceSha256, result.diagnostic.sourceSha256);
assert.deepEqual(original.inputSha256, layers.inputSha256);
assert.deepEqual(original.inputSha256, result.diagnostic.inputSha256);
const fixture = inputBytes['colors.csv'].toString('utf8').trimEnd().split('\n').map(line => line.split(','));
assert.equal(fixture[0][0], 'sample');
const metricNames = fixture.filter(row => !['sample', 'samplePeriod'].includes(row[0])).map(row => row[0]);
const scenes = layers.layers.scenes;
assert.equal(scenes.length, 2);
assert.deepEqual(scenes[0].grid, scenes[1].grid);
assert.deepEqual(scenes[0].domOrder, ['zr_0', 'zr_100000']);
assert.deepEqual(scenes[1].domOrder, scenes[0].domOrder);
const crop = original.crop, grid = scenes[0].grid, dpr = original.dpr;
assert.equal(dpr, 1, 'This recorded crop has one device pixel per CSS pixel');
const columnNames = ['min', 'avg', 'max'], columnSize = grid.width / columnNames.length;
const rowSize = layers.frame.rowHeight, rowCount = grid.height / rowSize;
assert.equal(rowCount, metricNames.length);
assert.equal(columnSize, 16); assert.equal(rowSize, 16);
const length = crop.width * crop.height * 4;
function decode(text) {
    const bytes = Buffer.from(text, 'base64');
    assert.equal(bytes.length, length);
    assert.equal(bytes.toString('base64'), text, 'Canonical, complete Base64 required');
    return bytes;
}
const composite = [decode(original.actualRgbaBase64), decode(original.referenceRgbaBase64)];
function layer(side, key) {
    const matches = scenes[side].layers.filter(l => l.key === key);
    assert.equal(matches.length, 1);
    const saved = matches[0];
    return {saved, first: decode(saved.rgbaBase64), repeated: decode(saved.repeatedReadRgbaBase64)};
}
const main = [layer(0, '0'), layer(1, '0')], hover = [layer(0, '100000'), layer(1, '100000')];
const at = (bytes, pixel) => Array.from(bytes.subarray(pixel * 4, pixel * 4 + 4));
const pixelIndex = (x, y) => {
    assert(x >= crop.x && x < crop.x + crop.width && y >= crop.y && y < crop.y + crop.height);
    return (y - crop.y) * crop.width + x - crop.x;
};
function diff(a, b) {
    assert.equal(a.length, b.length);
    const differences = []; let maxDifference = 0;
    for (let i = 0; i < a.length; ++i) if (a[i] !== b[i]) {
        const p = Math.floor(i / 4), delta = Math.abs(a[i] - b[i]);
        differences.push({x: crop.x + p % crop.width, y: crop.y + Math.floor(p / crop.width),
            channel: i % 4, actual: a[i], reference: b[i]});
        maxDifference = Math.max(maxDifference, delta);
    }
    return {totalChannels: a.length, mismatchedChannels: differences.length, maxDifference, differences};
}
const compositeDiff = diff(...composite), mainFirstDiff = diff(main[0].first, main[1].first);
const mainRepeatedDiff = diff(main[0].repeated, main[1].repeated);
const hoverFirstDiff = diff(hover[0].first, hover[1].first), hoverRepeatedDiff = diff(hover[0].repeated, hover[1].repeated);
assert.equal(compositeDiff.totalChannels, original.totalChannels);
assert.equal(compositeDiff.mismatchedChannels, original.mismatchedChannels);
assert.equal(compositeDiff.maxDifference, original.maxDifference);
assert.deepEqual(compositeDiff.differences, original.differences);
const repeatedReads = [0, 1].map(side => {
    const m = diff(main[side].first, main[side].repeated), h = diff(hover[side].first, hover[side].repeated);
    assert.equal(m.mismatchedChannels, main[side].saved.repeatedReadDifferences);
    assert.equal(h.mismatchedChannels, hover[side].saved.repeatedReadDifferences);
    return {side: side ? 'reference' : 'actual', main: m, hover: h};
});
const compactDiff = d => ({totalChannels: d.totalChannels, mismatchedChannels: d.mismatchedChannels, maxDifference: d.maxDifference});
function mapping(x, y) {
    // Pixel-center ownership in the nominal category grid, independent of raster paint order.
    const r = Math.floor((y + .5 - grid.top) / rowSize), c = Math.floor((x + .5 - grid.left) / columnSize);
    const verticalEdges = [], horizontalEdges = [];
    for (let n = 0; n <= 3; ++n) {
        const position = grid.left + n * columnSize;
        if (Math.abs(x + .5 - position) <= .5) verticalEdges.push({position,
            adjacentStatistics: columnNames.filter((_, i) => i === n - 1 || i === n)});
    }
    for (let n = 0; n <= rowCount; ++n) {
        const position = grid.top + n * rowSize;
        if (Math.abs(y + .5 - position) <= .5) horizontalEdges.push({position,
            adjacentRows: [n - 1, n].filter(i => i >= 0 && i < rowCount).map(i => ({row: i, metric: metricNames[i]}))});
    }
    return {nominalRow: r >= 0 && r < rowCount ? r : null,
        metric: r >= 0 && r < rowCount ? metricNames[r] : null,
        nominalColumn: c >= 0 && c < 3 ? c : null,
        statistic: c >= 0 && c < 3 ? columnNames[c] : null,
        outsideNominalGrid: r < 0 || r >= rowCount || c < 0 || c >= 3,
        verticalEdges, horizontalEdges};
}
const byPixel = new Map();
for (const p of compositeDiff.differences) byPixel.set(p.x + ',' + p.y, {x: p.x, y: p.y});
const differingPixels = [...byPixel.values()].map(p => {
    const i = pixelIndex(p.x, p.y), actual = at(composite[0], i), reference = at(composite[1], i);
    return {...p, ...mapping(p.x, p.y), actual, reference,
        changedChannels: actual.map((v, c) => v === reference[c] ? null : c).filter(c => c !== null),
        mainActual: at(main[0].first, i), mainReference: at(main[1].first, i),
        mainRepeatedActual: at(main[0].repeated, i), mainRepeatedReference: at(main[1].repeated, i),
        hoverActual: at(hover[0].first, i), hoverReference: at(hover[1].first, i)};
});
const perRow = [];
for (let row = 0; row < rowCount; ++row) {
    const p = differingPixels.filter(p => p.nominalRow === row);
    perRow.push({row, metric: metricNames[row], nominalY: [grid.top + row * rowSize, grid.top + (row + 1) * rowSize],
        pixels: p.length, changedChannels: p.reduce((n, p) => n + p.changedChannels.length, 0),
        coordinates: p.map(p => [p.x, p.y]), xValues: [...new Set(p.map(p => p.x))]});
}
const key = d => [d.x, d.y, d.channel].join(',');
const mainKeys = new Set(mainFirstDiff.differences.map(key)), compositeKeys = new Set(compositeDiff.differences.map(key));
const onlyMain = mainFirstDiff.differences.filter(d => !compositeKeys.has(key(d)));
const onlyComposite = compositeDiff.differences.filter(d => !mainKeys.has(key(d)));
const transparent = differingPixels.filter(p => p.hoverActual[3] === 0 && p.hoverReference[3] === 0);
const nontransparent = differingPixels.filter(p => p.hoverActual[3] !== 0 || p.hoverReference[3] !== 0);
const transparentMatch = transparent.every(p => JSON.stringify(p.actual) === JSON.stringify(p.mainActual) &&
    JSON.stringify(p.reference) === JSON.stringify(p.mainReference));
function modelOpaqueSourceOver(bottom, top) {
    assert.equal(bottom[3], 255);
    return [...bottom.slice(0, 3).map((c, i) => Math.round((top[i] * top[3] + c * (255 - top[3])) / 255)), 255];
}
const overlayModel = nontransparent.map(p => ({x: p.x, y: p.y, identicalHover: JSON.stringify(p.hoverActual) === JSON.stringify(p.hoverReference),
    actualModel: modelOpaqueSourceOver(p.mainActual, p.hoverActual), referenceModel: modelOpaqueSourceOver(p.mainReference, p.hoverReference),
    actualMeasured: p.actual, referenceMeasured: p.reference}));
const sourceOver = {method: 'Measured original composite is primary. First and repeated source-layer reads happened later. Formula below is a consistency model only, not Canvas execution or a replacement oracle.',
    identicalHoverAcrossEntireCrop: hoverFirstDiff.mismatchedChannels === 0 && hoverRepeatedDiff.mismatchedChannels === 0,
    transparentHoverDifferencePixels: transparent.length,
    transparentHoverDifferenceChannels: transparent.reduce((n, p) => n + p.changedChannels.length, 0),
    measuredCompositeExactlyEqualsOwnFirstMainAtAllTransparentDifferencePixels: transparentMatch,
    nontransparentDifferencePixels: nontransparent.length,
    nontransparentDifferenceChannels: nontransparent.reduce((n, p) => n + p.changedChannels.length, 0),
    mainOnlyDifferenceChannels: onlyMain, compositeOnlyDifferenceChannels: onlyComposite,
    modelFormula: 'Opaque bottom: round((top.rgb * top.alpha + bottom.rgb * (255 - top.alpha)) / 255); output alpha 255. Does not model internal premultiplication/readback quantization.',
    modelExamples: overlayModel};
function transformedBounds(el) {
    const {x, y, width, height} = el.shape, t = el.transform || [1, 0, 0, 1, 0, 0];
    const points = [[x, y], [x + width, y], [x, y + height], [x + width, y + height]]
        .map(([x, y]) => [t[0] * x + t[2] * y + t[4], t[1] * x + t[3] * y + t[5]]);
    return {left: Math.min(...points.map(p => p[0])), right: Math.max(...points.map(p => p[0])),
        top: Math.min(...points.map(p => p[1])), bottom: Math.max(...points.map(p => p[1]))};
}
const indicator = scenes.map(s => ({invisible: s.indicator.invisible, pathBounds: transformedBounds(s.indicator),
    style: s.indicator.style, text: s.indicatorLabel.style.text, textInvisible: s.indicatorLabel.invisible,
    textAnchor: [s.indicatorLabel.transform[4] + s.indicatorLabel.style.x, s.indicatorLabel.transform[5] + s.indicatorLabel.style.y],
    limitation: 'Text actual glyph bounds and post-filter shadow bounds were not captured; no exact text/shadow raster bound is invented.'}));
const target = scenes.map(s => ({value: s.target.value, shape: s.target.element.shape, style: s.target.element.style,
    hoverStyle: s.target.element.hoverStyle, highByOuter: s.target.element.highByOuter,
    inHover: s.target.element.inHover, hoverState: s.target.element.hoverState,
    currentStates: s.target.element.currentStates, animationFinished: s.animationFinished}));
assert.deepEqual(target[0].value, target[1].value);
assert.deepEqual(target[0].shape, target[1].shape);
assert.deepEqual(target[0].hoverStyle, target[1].hoverStyle);
assert.equal(hoverFirstDiff.mismatchedChannels, 0);
assert.equal(hoverRepeatedDiff.mismatchedChannels, 0);
const counterexample = differingPixels.find(p => p.x === 1247 && p.y === 134);
assert(counterexample);
assert.deepEqual(counterexample.hoverActual, [0, 0, 0, 0]);
assert.deepEqual(counterexample.hoverReference, [0, 0, 0, 0]);
assert.deepEqual(counterexample.actual, counterexample.mainActual);
assert.deepEqual(counterexample.reference, counterexample.mainReference);
const lastPixel = result.pixels.find(p => p.label === 'statistics-hover-0');
assert.deepEqual(lastPixel.original.actualRgbaBase64, original.actualRgbaBase64);
assert.deepEqual(lastPixel.original.referenceRgbaBase64, original.referenceRgbaBase64);
assert.deepEqual(lastPixel.layers, layers.layers);
assert.equal(result.status, 'FAIL');
assert.deepEqual(layers.observerEffect, {actualChanged: 0, referenceChanged: 0, afterPair: 82});
const report = {status: 'OFFLINE_EVIDENCE_REPRODUCED_INPUT_BASELINE_FAIL',
    limits: ['No browser/Canvas executed. No network/process launch. Source and original evidence are unchanged.',
        'Pixel center mapping is nominal category ownership; at shared/outer borders it does not identify which draw call caused coverage.',
        'Only the target rectangle shape was captured. Other rectangles are mapped by grid indices, not asserted to have identical per-element paths.',
        'Input row labels use the same-run colors.csv after SHA verification, matching the frozen test names passed to metricHeat.plot(names, 1). Only the first row name is serialized in frame; later row names are fixture-order mapping, not new DOM observations. H5 contents are not decoded.',
        'This is one paired observation, not an event-controlled causal experiment. The pre-hover statistics-normal record has counters but no saved per-layer RGBA.'],
    inputDirectory: input, inputSha256, sourceSha256: original.sourceSha256, fixtureSha256: original.inputSha256,
    mode: original.mode, capture: {size: original.size, dpr, crop, time: original.time, laterLayerTime: layers.layers.time,
        referenceInput: original.referenceInput, actualInput: original.actualInput},
    geometry: {grid, rowSize, columnSize, columnNames, metricNames,
        columnEdges: Array.from({length: 4}, (_, i) => grid.left + i * columnSize),
        rowEdges: Array.from({length: rowCount + 1}, (_, i) => grid.top + i * rowSize)},
    composite: compositeDiff, mainFirst: mainFirstDiff, mainRepeated: mainRepeatedDiff,
    hoverFirst: hoverFirstDiff, hoverRepeated: hoverRepeatedDiff, repeatedReads,
    observerEffect: layers.observerEffect, target, targetChecks: layers.targetChecks,
    differingPixels, perRow, sourceOver, indicator, strictCounterexample: counterexample,
    states: {actualDisplayListLength: scenes[0].displayOrder.length, referenceDisplayListLength: scenes[1].displayOrder.length,
        note: 'Display list entries contain id/z/z2/zlevel/inHover only. A list length delta cannot identify draw operations or prove causal order.'},
    conclusions: {
        supported: ['The measured whole crop differs in 82 channels with max difference 12; the main layer differs in 83 channels with max 12.',
            'The hover layer is identical byte-for-byte across scenes, for both first and repeated reads.',
            '35 differing pixels / 80 channels have transparent hover and each measured composite equals its own main read at those locations.',
            'The remaining pixel has identical translucent hover over different opaque main pixels; one main channel difference is absent from the measured composite.',
            'The visible indicator path is hundreds of CSS pixels left of this crop. Direct indicator-glyph coverage is inconsistent with the saved geometry.',
            'The actual and reference event paths and indicator/highByOuter state differ, but association alone is not causal proof.'],
        notEstablished: ['Which specific main-layer draw call, painter lifecycle, or browser raster/readback operation created the differing border pixels.',
            'Whether equivalent mouse events eliminate the difference; no pointer-mode run was executed here.',
            'Whether indicator-state changes cause a main-layer redraw/rasterization change; a control keeping other state/history identical is missing.',
            'Exact Canvas recomposition from 8-bit getImageData alone, including original premultiplied internal storage and sampling quantization.']},
    summary: {composite: compactDiff(compositeDiff), mainFirst: compactDiff(mainFirstDiff), mainRepeated: compactDiff(mainRepeatedDiff),
        hoverFirst: compactDiff(hoverFirstDiff), hoverRepeated: compactDiff(hoverRepeatedDiff), uniqueDifferencePixels: differingPixels.length}};
for (const name of inputNames) assert.equal(sha(fs.readFileSync(path.join(input, name))), inputSha256[name], 'Input drifted during review');
fs.writeFileSync(path.join(output, 'rgba-review.json'), JSON.stringify(report, null, 2) + '\n');
const rowTable = perRow.map(r => `| ${r.row} | ${r.metric} | ${r.nominalY.join('–')} | ${r.pixels} | ${r.changedChannels} |`).join('\n');
const md = `# Heat 统计区原始 RGBA 离线复核\n\n本报告只分析 ${input} 中本次新原件；未运行浏览器或 Canvas，未连接远端。输入基线仍为 **FAIL**。\n\n` +
    `## 直接测量结果\n\n双方裁剪均为 52×116×4 = 24,128 字节。原始合成图 **82 通道 / 最大差值 12**；main 首次及重复读取均为 **83 / 12**；hover 两次均完全相同。合成差异共 36 个像素。\n\n` +
    `main 两侧各有一个重复读取差异：**(1264,52), R: 213→212**；位置和变化相同，不是两侧 83 通道差异的来源。原件保存的 observerEffect 为 actualChanged=0、referenceChanged=0、afterPair=82。\n\n` +
    `## 精确行、列映射\n\n坐标为图内 CSS/device 像素，DPR=1；不是网页 client 坐标。统计 grid 为 x=[1248,1296)、y=[53,165)，三列名义边界 1248/1264/1280/1296，行高16。像素中心给出名义归属；边缘像素同时列出相邻格，不能据此断言是哪一条绘制指令造成覆盖。\n\n` +
    `| 行索引 | metric | 名义 y 区间 | 差异像素 | 差异通道 |\n|---|---|---|---:|---:|\n${rowTable}\n\n` +
    `行名按已校验CSV及冻结测试的 metricHeat.plot(names,1) 顺序标注；layers只直接保存首行ramp，其他行名是夹具顺序映射，不是新增DOM测量。全部差异坐标、RGBA 和 main/hover 对应字节保存在 rgba-review.json 的 differingPixels；82/83通道完整列表分别在 composite/mainFirst/mainRepeated。\n\n` +
    `## 严格反例与 source-over 边界\n\n**(1247,134)** 位于 mixed 行 min 格左侧外边缘。actual=[229,234,239,195]，reference=[228,234,239,207]；两侧 hover=[0,0,0,0]，合成值与各自 main 首次、重复读取一致。这直接否定“只有目标 hover 层不同”的解释。\n\n` +
    `35个差异像素（80通道）的 hover 完全透明，合成字节与各自 main 实测相同。唯一另一像素 **(1263,70)**：main 为 [230,236,241,255] / [231,237,242,255]，共同 hover=[16,16,16,64]；实测合成为 [176,181,185,255] / [177,182,185,255]。该点从3通道变为2通道，恰好对应83→82。\n\n` +
    `JSON 附带单点、8位非预乘RGBA读出值的 source-over 舍入公式，仅检查数值是否相容。它没有调用 Canvas，没有恢复浏览器内部预乘值，也不是新的像素判据。结论始终以保存的实测合成字节为准。\n\n` +
    `## 指示器与事件：事实和缺证\n\nactual 指示器圆路径边界 x=[752.64584375,758.64584375]、y=[176,182]，crop 为 x=[1246,1298)、y=[51,167)。文字锚点约(755.64584375,191)，字体12px；实际文字 glyph bounds 和阴影栅格边界未采集，因此不伪造精确范围。圆路径与本次差异区相隔约487px，保存几何不支持“指示器本身直接覆盖统计格”解释。\n\n` +
    `目标 ramp avg 的 shape、原值49.995、normalized值、hoverStyle、emphasis/inHover 和整个 hover 层相同。actual 是鼠标事件，highByOuter=0，indicator可见；reference 是 dispatchAction-highlight，highByOuter=1，indicator隐藏。main 其他行边缘不同与事件路径不等价同时存在，但这一次对照不能证明事件路径是原因，也不能排除重绘路径或量化影响。\n\n` +
    `最短后续证据是保持同一来源、输入和首配置，采集等价鼠标路径候选的原始合成与图层，同时保留本次 highlight 基线；必须另有执行授权。本离线任务没有执行该候选。现有 normal 记录只保存零差异计数，没有 hover 前逐层 RGBA，不能用来重建变化发生的时刻。\n\n` +
    `## 重现\n\n\`node ${__filename} ${input} ${output}\`\n\n该命令只读上述四个输入，并更新本目录的 JSON、报告和 SHA256SUMS。SHA256SUMS 包含脚本、原件和输出散列。源码、输入原件及冻结依赖声明不写入。\n`;
fs.writeFileSync(path.join(output, 'REPORT.md'), md);
const artifactNames = ['rgba-review.json', 'REPORT.md'];
const hashes = [`${sha(fs.readFileSync(__filename))}  ${__filename}`, ...inputNames.map(n => `${inputSha256[n]}  ${path.join(input, n)}`),
    ...artifactNames.map(n => `${sha(fs.readFileSync(path.join(output, n)))}  ${path.join(output, n)}`)].join('\n') + '\n';
fs.writeFileSync(path.join(output, 'SHA256SUMS'), hashes);
const bytes = fs.statSync(__filename).size + [...artifactNames, 'SHA256SUMS'].reduce((n, p) => n + fs.statSync(path.join(output, p)).size, 0);
assert(bytes < 1024 * 1024, 'Output exceeds 1 MiB budget');
console.log(JSON.stringify({status: report.status, inputSha256, summary: report.summary,
    perRow: perRow.map(({row, metric, pixels, changedChannels}) => ({row, metric, pixels, changedChannels})),
    sourceOver: {transparentPixels: transparent.length, transparentChannels: sourceOver.transparentHoverDifferenceChannels,
        nontransparentPixels: nontransparent.length, mainOnly: onlyMain, compositeOnly: onlyComposite},
    outputBytes: bytes, outputs: artifactNames.concat('SHA256SUMS')}, null, 2));
