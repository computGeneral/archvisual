'use strict';
// Diagnostic helpers. No browser launch, production imports or environment setup.
const fs = require('node:fs/promises');
const path = require('node:path');
const crypto = require('node:crypto');
const {isDeepStrictEqual} = require('node:util');
const hash = b => crypto.createHash('sha256').update(b).digest('hex');
const PROVENANCE_SHA = '43aa36d57019009e0cf89b1e9e91b393e84690ef64b117cc49a8fcf48f893624';
const SCOPE = 'whole-statistics-chart-canvas';
const EXPECTED = Object.freeze({
    min: Object.freeze({statistic: 'min', row: 'ramp', rawValue: 0, normalizedValue: 0, formattedLabel: '0.0000'}),
    max: Object.freeze({statistic: 'max', row: 'ramp', rawValue: 100, normalizedValue: 1, formattedLabel: '1.0000'})
});
const errorInfo = e => ({name: e.name, message: e.message, code: e.code, stack: e.stack, artifactAttempt: e.artifactAttempt});
function budget(deadline, clock = Date.now) {
    let expired = false;
    function check() {
        if (expired || !Number.isFinite(deadline) || clock() >= deadline) {
            expired = true;
            throw Error('DEADLINE_NO_NEW_ACTION');
        }
    }
    async function run(operation, thunk) {
        check();
        if (typeof thunk !== 'function') throw Error('THUNK_REQUIRED');
        let timer;
        try {
            // Check again in the microtask immediately before invoking the action.
            const action = Promise.resolve().then(() => { check(); return thunk(); });
            const timeout = new Promise((_, reject) => {
                timer = setTimeout(() => { expired = true; reject(Error('CALL_DEADLINE:' + operation)); }, deadline - clock());
            });
            const value = await Promise.race([action, timeout]);
            check();
            return value;
        } finally { clearTimeout(timer); }
        // Timeout never implies cancellation. Outer owned-process cleanup is mandatory.
    }
    return {check, run, deadline};
}
async function verifyInputs(guard, read = p => fs.readFile(p)) {
    const inputRoot = process.env.HEAT_MINMAX_SAMPLER_EVIDENCE;
    if (!inputRoot || !path.isAbsolute(inputRoot)) throw Error('SAMPLER_EVIDENCE_REQUIRED');
    const provenancePath = path.join(inputRoot, 'INPUT_PROVENANCE.json');
    const bytes = await guard.run('read-provenance', () => read(provenancePath));
    if (hash(bytes) !== PROVENANCE_SHA) throw Error('PROVENANCE_HASH');
    const manifest = JSON.parse(bytes);
    const result = await guard.run('read-original-result', () => read(manifest.original_result.path));
    if (hash(result) !== manifest.original_result.sha256) throw Error('ORIGINAL_RESULT_HASH');
    let csv;
    for (const [name, entry] of Object.entries(manifest.files)) {
        for (const filename of [entry.originalPath, path.join(inputRoot, entry.snapshot)]) {
            const b = await guard.run('read-input:' + name, () => read(filename));
            if (b.length !== entry.bytes || hash(b) !== entry.sha256) throw Error('INPUT_HASH:' + filename);
            if (name === 'colors.csv') csv = b.toString('utf8');
        }
    }
    const rows = csv.trimEnd().split('\n').filter(s => s.startsWith('ramp,'));
    if (rows.length !== 1) throw Error('RAMP_INPUT_ROW');
    const ramp = rows[0].split(',').slice(1).map(Number);
    if (ramp.length !== 10000 || !ramp.every((v, i) => v === i % 101)) throw Error('RAMP_INPUT_VALUES');
    return {ramp, provenance: {path: provenancePath, sha256: PROVENANCE_SHA}, manifest};
}
async function evidenceSink(output, guard, maxTotalBytes) {
    guard.check();
    if (!path.isAbsolute(output) || await guard.run('realpath-output', () => fs.realpath(output)) !== output)
        throw Error('PHYSICAL_EXISTING_OUTPUT_REQUIRED');
    if (!Number.isSafeInteger(maxTotalBytes) || maxTotalBytes <= 0) throw Error('OUTPUT_BUDGET');
    let serial = 0, used = 0;
    const artifacts = new Map();
    async function save(value) {
        guard.check();
        const bytes = Buffer.from(JSON.stringify(value));
        if (bytes.length > 24 * 1024 * 1024 || used + bytes.length > maxTotalBytes) throw Error('OUTPUT_BUDGET');
        const file = path.join(output, 'sample-' + serial++ + '.json');
        used += bytes.length; // Failed or timed-out writes still consume the reservation.
        try { await guard.run('write-evidence', () => fs.writeFile(file, bytes, {flag: 'wx', mode: 0o600})); }
        catch (e) { e.artifactAttempt = {path: file, sha256: hash(bytes), bytes: bytes.length, completion: 'NOT_CONFIRMED'}; throw e; }
        const ref = {path: file, sha256: hash(bytes)};
        artifacts.set(file, ref.sha256);
        return ref;
    }
    async function read(ref) {
        if (!ref || artifacts.get(ref.path) !== ref.sha256) throw Error('UNOWNED_EVIDENCE_REF');
        const bytes = await guard.run('read-evidence', () => fs.readFile(ref.path));
        if (hash(bytes) !== ref.sha256) throw Error('EVIDENCE_HASH');
        return JSON.parse(bytes);
    }
    return {save, read};
}
function rgba(text, length) {
    if (typeof text !== 'string') throw Error('RGBA_MISSING');
    const bytes = Buffer.from(text, 'base64');
    if (bytes.length !== length || bytes.toString('base64') !== text) throw Error('RGBA_LENGTH_OR_ENCODING');
    return bytes;
}
function mismatch(a, b) {
    if (a.length !== b.length) throw Error('RGBA_SIZE');
    let n = 0; for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) n++;
    return n;
}
function derive(raw, previous, expected) {
    if (raw.kind !== 'raw' || raw.errors?.length || !Array.isArray(raw.errors)) throw Error('RAW_CAPTURE_ERROR');
    if (raw.scope !== SCOPE || !isDeepStrictEqual(raw.sizes?.[0], raw.sizes?.[1])) throw Error('CANVAS_SCOPE_OR_SIZE');
    const [w, h] = raw.sizes[0];
    if (!Number.isSafeInteger(w) || !Number.isSafeInteger(h) || w <= 0 || h <= 0 || w * h > 1115968) throw Error('CANVAS_SIZE');
    const before = [0, 1].map(i => rgba(raw.pixels?.before?.[i], w * h * 4));
    const after = [0, 1].map(i => rgba(raw.pixels?.after?.[i], w * h * 4));
    const pair = {scope: SCOPE, wholeCanvasMismatch: mismatch(...before), bitmapDimensionsEqual: true,
        indicatorBoundsWithinCanvas: true};
    const observer = [mismatch(before[0], after[0]), mismatch(before[1], after[1])];
    const scenes = {}, transition = {};
    for (const [i, side] of ['actual', 'reference'].entries()) {
        const s = raw.scenes?.[i];
        if (!s || !Array.isArray(s.layers) || !s.layers.length ||
            s.layers.some(l => l.width !== w || l.height !== h)) throw Error('CANVAS_LAYERS');
        const indicator = s.indicator;
        for (const shape of [indicator?.symbol, indicator?.label]) {
            const b = shape?.rect;
            if (!shape || shape.invisible !== false || shape.ignore !== false || !b ||
                ![b.x, b.y, b.width, b.height].every(Number.isFinite) || b.width < 0 || b.height < 0 ||
                b.x < 0 || b.y < 0 || b.x + b.width > w || b.y + b.height > h) throw Error('INDICATOR_BOUNDS_OR_VISIBILITY');
        }
        const value = s.value;
        if (!Array.isArray(value) || value[0] !== raw.target.statisticIndex || value[1] !== 0 || value[4] !== -1 || value[5] !== 0)
            throw Error('TARGET_IDENTITY');
        scenes[side] = {before: {}, after: {statistic: raw.target.statistic, row: 'ramp', rawValue: value[3],
            normalizedValue: value[2], formattedLabel: indicator.label.text, uniqueTarget: s.uniqueTarget,
            referenceInput: 'zrender-mousemove', actualInput: 'page.mouse', externalHighlight: s.external,
            targetHit: s.hit, eventTargetHit: s.eventTargetHit, targetHovered: s.targetHovered, wholeCanvasMismatch: pair.wholeCanvasMismatch,
            actualObserverChange: observer[0], referenceObserverChange: observer[1],
            referenceCacheBytes: raw.cache?.cacheBytes, referenceReuse: raw.cache?.reuse}};
        transition[side] = {scope: 'label-replacement-and-element-state-only',
            oldTargetCleared: previous ? s.previousTarget?.hover === false && s.previousTarget?.external === false : true,
            currentLabelMatchesExpected: indicator.label.text === expected.formattedLabel,
            previousIndicator: previous?.scenes?.[i]?.indicator || null, currentIndicator: indicator,
            oldPixelRemnantsIndependentlyProven: false};
    }
    return {...scenes, pair, transition};
}
module.exports = {budget, verifyInputs, evidenceSink, derive, EXPECTED, SCOPE, hash, errorInfo, isDeepStrictEqual};
