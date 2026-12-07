'use strict';
// Offline inspection only: source bytes and already-recorded JSON. No bundle
// execution, browser, SSH, service, network, or production-file writes.
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
if (process.argv.length !== 5 || !process.argv.slice(2).every(p => path.isAbsolute(p)))
    throw Error('Usage: node review_source.cjs <absolute-ArchVisual-source-directory> <absolute-original-browser-directory> <absolute-new-output-directory>');
const sourceRoot = path.resolve(process.argv[2]);
const evidence = path.resolve(process.argv[3]);
const output = path.resolve(process.argv[4]);
if (!output.split(path.sep).includes('__output__') || output === evidence || output.startsWith(evidence + path.sep))
    throw Error('Separate __output__ directory required');
const baselinePins = require('./ARCHIVE.provenance.json').baseline_input_sha256;
for (const [name, expected] of Object.entries(baselinePins)) {
    const actual = crypto.createHash('sha256').update(fs.readFileSync(path.join(evidence, name))).digest('hex');
    if (actual !== expected) throw Error('Fixed historical input: ' + name);
}
fs.mkdirSync(output, {mode: 0o700});
const read = file => JSON.parse(fs.readFileSync(path.join(evidence, file)));
const layers = read('statistic-hover-layers.json');
const original = read('statistic-hover-original.json');
const result = read('result.json');
const bundlePath = path.join(sourceRoot, 'dataviewer/static/js/echarts.min.js');
const bytes = fs.readFileSync(bundlePath), source = bytes.toString('utf8');
const digest = b => crypto.createHash('sha256').update(b).digest('hex');
const slices = [
    ['handler mousemove', '.prototype.mousemove=function', 0, 520],
    ['handler mouseout/dispatch', '.prototype.mouseout=function', 0, 500],
    ['outside viewport', 'function Ze(', 0, 95],
    ['element attr', '.prototype.attr=function', 0, 230],
    ['element useStates', '.prototype.useStates=function', 0, 1050],
    ['element markRedraw', '.prototype.markRedraw=function', 0, 285],
    ['ZR refresh/flush', '.prototype.refresh=function', 0, 560],
    ['ZR refreshHover', '.prototype.refreshHover=function', 0, 300],
    ['visible geometry predicate', '.prototype.shouldBePainted=function', 0, 540],
    ['style mutation', '.prototype.setStyle=function', 0, 290],
    ['style target in hover', '.prototype.useStyle=function', 0, 160],
    ['native versus outer emphasis', 'function Ll(', 0, 285],
    ['action highlight', '.prototype.highlight=function', 0, 265],
    ['action data dispatch', 'function Rg(', 0, 610],
    ['normal/hover style selection', 'function pv(', 0, 75],
    ['brush batching predicate', 'd=e instanceof ks&&e.autoBatch', 0, 370],
    ['default ECharts painter options', 'var o="canvas",a="auto",s=!1;', 280000, 560],
    ['native emphasis listeners', '.on("mouseover"', 290000, 780],
    ['pending state application', 'Jv=function', 0, 190],
    ['canvas refresh', '.prototype.refresh=function', 405000, 490],
    ['hover painter', '.prototype._paintHoverList=function', 0, 320],
    ['main painter selection', '.prototype._doPaintList=function', 0, 720],
    ['main painter preserves hover cells', 'var x=function(e){var n={inHover:!1', 408000, 405],
    ['dirty layer flags', '.prototype._updateLayerStatus=function', 0, 1100],
    ['heatmap rect construction', 'T=new Ws({shape:{x:k[0]-o/2', 720000, 160],
    ['indicator mutation', '_showIndicator=function', 0, 1120],
    ['visualMap event subscription', '_enableHoverLinkFromSeries=function', 0, 350],
    ['visualMap value/indicator', '_hoverLinkFromSeriesMouseOver=function', 0, 440]
].map(([name, needle, from, length]) => {
    const offset = source.indexOf(needle, from);
    if (offset < 0) throw Error('Missing source anchor: ' + name);
    return {name, byteOffsetZeroBased: Buffer.byteLength(source.slice(0, offset)),
        characterOffsetZeroBased: offset, line: source.slice(0, offset).split('\n').length,
        excerpt: source.slice(offset, offset + length)};
});
function diff(a, b) {
    a = Buffer.from(a, 'base64'); b = Buffer.from(b, 'base64');
    if (a.length !== b.length) throw Error('Saved layer dimensions differ');
    let channels = 0, max = 0;
    for (let i = 0; i < a.length; ++i) if (a[i] !== b[i]) {
        ++channels; max = Math.max(max, Math.abs(a[i] - b[i]));
    }
    return {channels, max};
}
const scenes = layers.layers.scenes;
const fields = ['shape', 'path', 'style', 'hoverStyle', 'normalStyle', 'emphasis',
    'emphasisStyle', 'clips', 'currentStates', 'hoverState', 'inHover', 'invisible', 'z', 'z2', 'zlevel'];
const review = {
    scope: 'Offline source review of recorded run_20261112_01; no new browser verification',
    evidenceDirectory: evidence,
    evidenceSha256: Object.fromEntries(['statistic-hover-layers.json', 'statistic-hover-original.json', 'result.json']
        .map(p => [p, digest(fs.readFileSync(path.join(evidence, p)))])),
    sourceSha256MatchesCapture: Object.fromEntries(Object.entries(layers.sourceSha256)
        .map(([p, expected]) => [p, {expected, current: digest(fs.readFileSync(path.join(sourceRoot, p))),
            matches: expected === digest(fs.readFileSync(path.join(sourceRoot, p)))}])),
    bundleSha256: digest(bytes),
    result: {status: result.status, failure: result.failure, input: result.diagnostic},
    original: {channels: original.mismatchedChannels, max: original.maxDifference,
        crop: original.crop, dpr: original.dpr, totalChannels: original.totalChannels},
    layerDifferences: scenes[0].layers.map(a => ({key: a.key,
        ...diff(a.rgbaBase64, scenes[1].layers.find(b => b.key === a.key).rgbaBase64)})),
    captureError: layers.captureError || null, observerEffect: layers.observerEffect,
    targetFieldEquality: Object.fromEntries(fields.map(p => [p,
        JSON.stringify(scenes[0].target.element[p]) === JSON.stringify(scenes[1].target.element[p])])),
    frame: layers.frame,
    scenes: scenes.map(s => ({targetValue: s.target.value, targetId: s.target.element.id,
        highByOuter: s.target.element.highByOuter, indicatorInvisible: s.indicator.invisible,
        indicatorLabelInvisible: s.indicatorLabel.invisible, indicatorLabel: s.indicatorLabel.style.text,
        expectedIndicatorLabel: s.expectedIndicatorLabel, animationFinished: s.animationFinished,
        displayCount: s.displayOrder.length, targetIndex: s.displayOrder.findIndex(e => e.id === s.target.element.id),
        statisticsOrder: s.displayOrder.filter(e => e.z === 2).map(({z, z2, zlevel, inHover}) => ({z,z2,zlevel,inHover})),
        layers: s.layers.map(({key, start, end, draw, repeatedReadDifferences, context}) =>
            ({key,start,end,draw,repeatedReadDifferences,context}))})),
    sourceSlices: slices,
    limitations: ['No pre/post-main-paint history, painter dirty flags, draw-call trace, or runtime useDirtyRect snapshot was collected.',
        'Saved source-layer reads happen after the original composite; repeated main-layer reads differ by one channel on each side.',
        'Pointer candidate has not been executed by this review. Baseline targetChecks.pointerEvents is vacuously true by diagnostic-mode branch.']
};
const dest = path.join(output, 'source-and-evidence.json');
fs.writeFileSync(dest, JSON.stringify(review, null, 2) + '\n');
console.log(JSON.stringify({output: dest, bytes: fs.statSync(dest).size,
    original: review.original, layerDifferences: review.layerDifferences,
    sourcesMatch: Object.values(review.sourceSha256MatchesCapture).every(v => v.matches),
    targetFieldsEqual: Object.values(review.targetFieldEquality).every(Boolean)}));
