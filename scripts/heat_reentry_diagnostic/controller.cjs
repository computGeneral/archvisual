'use strict';
// Shared manual/automatic controller, reachable only through the authenticated
// remote_cdp preload and the inherited absolute-deadline supervisor. Imports
// alone do not connect, launch, serve, or write anything.
const fs = require('node:fs/promises'), path = require('node:path'), crypto = require('node:crypto');
const {installFixture} = require('./page_fixture.cjs');
const MODE = 'statistic-same-max-reentry-diagnostic';
const BUNDLE_SHA = '42f8329d989b6f6539dd2b15bbdf0d82025762ac112fbb60dc57b27d7bcf3946';
const CONTINUABLE = Object.freeze(['LEAVE_NEUTRAL_KNOWN_FALSE_CONDITIONS', 'SAME_MAX_REENTRY_RESTORATION']);
const ACTIONS = Object.freeze([
    {stage: 'before-chart', command: 'mouse.move', x: 10, y: 10, steps: 1},
    {stage: 'first-entry', command: 'mouse.move', x: 1290, y: 100, steps: 1},
    {stage: 'leave', command: 'mouse.move', x: 10, y: 10, steps: 1},
    {stage: 'same-max-reentry', command: 'mouse.move', x: 1290, y: 100, steps: 1},
    {stage: 'down', command: 'mouse.down', button: 'left'},
    {stage: 'up-browser-generates-click', command: 'mouse.up', button: 'left'}].map(Object.freeze));
const CHECKPOINTS = ['first-entry', 'leave', 'same-max-reentry'];
const sha = bytes => crypto.createHash('sha256').update(bytes).digest('hex');
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
function requireTrue(condition, code) { if (!condition) throw Error(code); }
function info(e) { return {name: String(e.name), message: String(e.message), stack: String(e.stack)}; }
function bounded(deadlineEpochMs, now = () => Date.now()) {
    return async function run(stage, thunk, minimumMs = 1) {
        const remaining = deadlineEpochMs - now();
        requireTrue(Number.isSafeInteger(deadlineEpochMs) && remaining >= minimumMs, 'DEADLINE_BEFORE:' + stage);
        let timer;
        try { return await Promise.race([Promise.resolve().then(() => {
            requireTrue(deadlineEpochMs - now() >= minimumMs, 'DEADLINE_BEFORE_THUNK:' + stage); return thunk();
        }), new Promise((_, reject) => {
            timer = setTimeout(() => reject(Error('DEADLINE_WAIT:' + stage + ':REMOTE_ACTION_NOT_CANCELLED')), remaining);
        })]); } finally { clearTimeout(timer); }
    };
}
function requireScenario(s) {
    requireTrue(s?.mode === MODE && same(s.viewport, {width: 1500, height: 900}) &&
        same(s.original_chart_size, [1316, 848]) && s.max_canvas_pixels === 1115968 &&
        s.bundle_sha256 === BUNDLE_SHA && same(s.approved_continuation_classes, CONTINUABLE) &&
        s.max_raw_bytes === 24 * 1024 ** 2 && s.sampler_budget_bytes === 80 * 1024 ** 2 &&
        s.controller_failure_reserve_bytes === 32 * 1024 ** 2 &&
        s.total_output_budget_bytes === 128 * 1024 ** 2, 'SCENARIO_CONTRACT');
}
function decodeFrame(frame) {
    requireTrue(frame?.width === 1316 && frame.height === 848 && frame.encoding === 'base64-rgba-u8' &&
        typeof frame.data === 'string' && frame.data.length === 5951832 && Array.isArray(frame.layers) && frame.layers.length > 0,
    'RGBA_LAYOUT');
    const bytes = Buffer.from(frame.data, 'base64');
    requireTrue(bytes.length === 4463872 && bytes.toString('base64') === frame.data, 'RGBA_ENCODING');
    return bytes;
}
function rgbaDiff(left, right) {
    const a = decodeFrame(left), b = decodeFrame(right); let channels = 0, maximum = 0;
    for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) {
        channels++; maximum = Math.max(maximum, Math.abs(a[i] - b[i]));
    }
    return {different_channels: channels, maximum_channel_difference: maximum, tolerance: 0, scope: 'whole-chart-rgba-all-channels'};
}
function validateStateIdentity(s, initial) {
    for (const value of [s, initial]) {
        const ids = [value?.chartOid, value?.zrOid, value?.min?.oid, value?.max?.oid,
            value?.indicator?.symbolOid, value?.indicator?.labelOid];
        requireTrue(ids.every(x => Number.isSafeInteger(x) && x > 0) && new Set(ids).size === ids.length, 'INSTANCE_IDENTITY_UNKNOWN_OR_ALIASED');
    }
    requireTrue(s && initial && s.chartOid === initial.chartOid && s.zrOid === initial.zrOid &&
        same(s.geometry, {x: 2, y: 39, width: 1316, height: 848, dpr: 1}) && same(s.dom_roles, initial.dom_roles), 'STATE_IDENTITY');
    requireTrue(same(s.statistic, {seriesId: 'heat-statistics', seriesIndex: 2, dataIndex: 1,
        value: [2, 0, 1, 100, -1, 0], row: 'ramp'}), 'STATISTIC_ROLE_OR_VALUE');
    for (const name of ['min', 'max']) {
        const e = s[name], p = initial[name], isMax = name === 'max';
        requireTrue(e?.oid === p?.oid && Number.isSafeInteger(e?.oid) && e.role === name && e.attached === true &&
            e.equalsInitialMin === !isMax && e.equalsInitialMax === isMax &&
            e.equalsCurrentMin === !isMax && e.equalsCurrentMax === isMax && typeof e.hover === 'boolean', 'OBJECT_IDENTITY:' + name);
    }
    requireTrue(s.indicator?.symbolOid === initial.indicator?.symbolOid && s.indicator?.labelOid === initial.indicator?.labelOid &&
        typeof s.hover === 'boolean' && typeof s.indicatorVisible === 'boolean' && typeof s.staleTarget === 'boolean' &&
        s.externalHighlight === false && Array.isArray(s.errors) && !s.errors.length, 'STATE_UNKNOWN_OR_EXTERNAL');
}
function targetIsMax(e, initial) {
    return !!e && e.oid === initial.max.oid && e.role === 'max' && e.attached === true &&
        e.equalsInitialMax === true && e.equalsCurrentMax === true;
}
function validateMaxHit(s, initial) {
    requireTrue(targetIsMax(s.cache?.target, initial) && targetIsMax(s.cache?.topTarget, initial) &&
        targetIsMax(s.hit?.target, initial) && targetIsMax(s.hit?.topTarget, initial) &&
        s.cache.x === 1288 && s.cache.y === 61, 'MAX_HIT_OR_CACHE_UNKNOWN');
}
function validateEvents(events, stage, initial) {
    requireTrue(Array.isArray(events) && events.length <= 512, 'EVENTS_LAYOUT');
    const native = events.filter(e => e.channel === 'dom');
    requireTrue(native.every(e => e.native?.isTrusted === true && e.type === e.native.type), 'UNTRUSTED_DOM_EVENT');
    requireTrue(events.every((e, i) => e.index === i && ACTIONS.some(a => a.stage === e.action) &&
        ['dom', 'zrender', 'echarts'].includes(e.channel)), 'EVENT_INDEX_OR_ACTION');
    requireTrue(new Set(native.map(e => e.native.oid)).size === native.length, 'DUPLICATE_DOM_EVENT_IDENTITY');
    const domRoles = new Map();
    function requireDomRole(target, role) {
        const expected = {'outside': ['DIV', 'outside'], 'chart-host': ['DIV', 'chart'],
            'owned-body': ['BODY', null], 'owned-html': ['HTML', null], 'chart-canvas': ['CANVAS', null]}[role];
        requireTrue(target && target.role === role && Number.isSafeInteger(target.oid) && target.oid > 0 &&
            expected && target.nodeName === expected[0] && target.id === expected[1], 'NATIVE_DOM_ROLE');
        if (role !== 'chart-canvas') requireTrue(same(initial?.dom_roles?.[role], target), 'UNREGISTERED_BLANK_DOM_IDENTITY');
        requireTrue(!domRoles.has(role) || domRoles.get(role) === target.oid, 'NATIVE_DOM_IDENTITY_CHANGED');
        domRoles.set(role, target.oid);
        requireTrue(new Set(domRoles.values()).size === domRoles.size, 'NATIVE_DOM_ROLE_ALIAS');
    }
    for (const e of native) {
        requireTrue(['pointerover', 'pointerout', 'pointermove', 'pointerdown', 'pointerup',
            'mouseover', 'mouseout', 'mousemove', 'mousedown', 'mouseup', 'click'].includes(e.type) &&
            Number.isSafeInteger(e.native.oid) && e.native.oid > 0, 'UNKNOWN_NATIVE_EVENT');
        const outside = ['before-chart', 'leave'].includes(e.action);
        requireTrue(e.native.clientX === (outside ? 10 : 1290) && e.native.clientY === (outside ? 10 : 100), 'UNPLANNED_NATIVE_COORDINATES');
        const destination = outside ? 'outside' : 'chart-canvas', source = outside ? 'chart-canvas' : 'outside';
        if (e.type.endsWith('out')) {
            requireTrue(e.action !== 'down' && e.action !== 'up-browser-generates-click', 'UNPLANNED_NATIVE_OUT');
            if (e.action === 'before-chart') {
                requireTrue(['chart-host', 'owned-body', 'owned-html'].includes(e.native.target?.role), 'UNREGISTERED_BLANK_SOURCE');
                requireDomRole(e.native.target, e.native.target.role);
            } else requireDomRole(e.native.target, source);
            requireDomRole(e.native.relatedTarget, destination);
        } else if (e.type.endsWith('over')) {
            requireTrue(e.action !== 'down' && e.action !== 'up-browser-generates-click', 'UNPLANNED_NATIVE_OVER');
            requireDomRole(e.native.target, destination);
            if (e.action !== 'before-chart') requireDomRole(e.native.relatedTarget, source);
            else if (e.native.relatedTarget !== null) {
                requireTrue(['chart-host', 'owned-body', 'owned-html'].includes(e.native.relatedTarget?.role), 'UNREGISTERED_BLANK_SOURCE');
                requireDomRole(e.native.relatedTarget, e.native.relatedTarget.role);
            }
        } else {
            requireDomRole(e.native.target, destination);
            requireTrue(e.native.relatedTarget === null, 'UNPLANNED_RELATED_TARGET');
        }
        if (e.type.endsWith('down')) requireTrue(e.action === 'down' && e.native.button === 0 && e.native.buttons === 1, 'UNPLANNED_NATIVE_DOWN');
        if (e.type.endsWith('up')) requireTrue(e.action === 'up-browser-generates-click' && e.native.button === 0 && e.native.buttons === 0, 'UNPLANNED_NATIVE_UP');
        if (e.type === 'click') requireTrue(e.action === 'up-browser-generates-click', 'UNPLANNED_NATIVE_CLICK');
    }
    const chartMoves = native.filter(e => e.type === 'mousemove' && ['first-entry', 'same-max-reentry'].includes(e.action));
    if (chartMoves.length) requireTrue(chartMoves.every(e => e.native.target?.role === 'chart-canvas' &&
        e.native.target?.oid === chartMoves[0].native.target?.oid), 'DOM_CANVAS_IDENTITY_CHANGED');
    const relevant = native.filter(e => e.action === stage);
    const expected = stage === 'down' ? 'mousedown' : stage === 'up-browser-generates-click' ? 'mouseup' : 'mousemove';
    const x = stage === 'before-chart' || stage === 'leave' ? 10 : 1290;
    const y = stage === 'before-chart' || stage === 'leave' ? 10 : 100;
    const targetRole = stage === 'before-chart' || stage === 'leave' ? 'outside' : 'chart-canvas';
    const matches = relevant.filter(e => e.type === expected && e.native?.clientX === x && e.native?.clientY === y && e.native?.target?.role === targetRole);
    requireTrue(matches.length === 1, 'MISSING_OR_DUPLICATE_NATIVE_ACTION:' + stage);
    if (stage === 'before-chart') return;
    const zr = events.filter(e => e.channel === 'zrender' && e.action === stage);
    for (const e of zr) {
        requireTrue(e.native?.isTrusted === true && native.some(n => same(n.native, e.native)), 'ZR_NATIVE_LINK');
        if (e.type !== 'globalout') requireTrue(targetIsMax(e.target, initial), 'ZR_TARGET_IDENTITY');
    }
    if (stage === 'leave') {
        requireTrue(relevant.some(e => e.type === 'mouseout' && e.native.target?.role === 'chart-canvas' &&
            e.native.relatedTarget?.role === 'outside'), 'NO_TRUE_DOM_LEAVE');
        requireTrue(zr.some(e => e.type === 'mouseout') && zr.some(e => e.type === 'globalout'), 'NO_ZR_LEAVE');
        requireTrue(same(zr.map(e => e.type), ['mouseout', 'globalout']), 'ZR_LEAVE_ORDER');
    } else {
        requireTrue(zr.some(e => e.type === expected), 'MISSING_ZR_ACTION:' + stage);
        if (stage === 'first-entry') requireTrue(zr.some(e => e.type === 'mouseover'), 'MISSING_FIRST_ZR_MOUSEOVER');
        if (stage === 'first-entry') requireTrue(same(zr.map(e => e.type), ['mousemove', 'mouseover']), 'ZR_ENTRY_ORDER');
        if (stage === 'same-max-reentry') requireTrue(same(zr.map(e => e.type), ['mousemove']) ||
            same(zr.map(e => e.type), ['mousemove', 'mouseover']), 'ZR_REENTRY_ORDER');
        if (stage === 'down') requireTrue(same(zr.map(e => e.type), ['mousedown']), 'ZR_DOWN_ORDER');
        if (stage === 'up-browser-generates-click') requireTrue(same(zr.map(e => e.type), ['mouseup', 'click']), 'ZR_UP_CLICK_ORDER');
        if (stage === 'first-entry' || stage === 'same-max-reentry')
            requireTrue(relevant.some(e => e.type === 'mouseover' && e.native.target?.role === 'chart-canvas'), 'NO_TRUE_DOM_REENTRY');
    }
    if (stage === 'up-browser-generates-click') {
        const up = matches[0], click = relevant.filter(e => e.type === 'click');
        requireTrue(click.length === 1 && click[0].index > up.index && click[0].native.button === 0 &&
            click[0].native.target?.oid === up.native.target?.oid && click[0].native.clientX === 1290 && click[0].native.clientY === 100,
        'NATIVE_CLICK_CHAIN');
        requireTrue(zr.filter(e => e.type === 'click').length === 1, 'ZR_CLICK_COUNT');
    }
}
function validateRaw(record, initial) {
    requireTrue(record?.schema === 'archvisual.heat-reentry-raw.v1' && ['left', 'right'].includes(record.side) &&
        CHECKPOINTS.includes(record.checkpoint) && Array.isArray(record.errors) && !record.errors.length, 'RAW_CONTRACT');
    validateStateIdentity(record.state_before, initial); validateStateIdentity(record.observed, initial);
    validateStateIdentity(record.state_after, initial);
    const withoutHit = {...record.observed, hit: null};
    requireTrue(same(record.state_before, record.state_after) && same(record.state_before, withoutHit), 'OBSERVER_STATE_CHANGE');
    requireTrue(same(record.rgba_before.layers, record.rgba_after.layers), 'OBSERVER_LAYER_CHANGE');
    const stable = rgbaDiff(record.rgba_before, record.rgba_after);
    requireTrue(stable.different_channels === 0, 'OBSERVER_RGBA_UNSTABLE');
    validateEvents(record.events, record.checkpoint, initial);
    requireTrue(targetIsMax(record.observed.hit?.target, initial) && targetIsMax(record.observed.hit?.topTarget, initial), 'READONLY_MAX_HIT_UNKNOWN');
    if (record.checkpoint !== 'leave') validateMaxHit(record.observed, initial);
    else {
        for (const key of ['target', 'topTarget']) requireTrue(record.observed.cache[key] === null ||
            targetIsMax(record.observed.cache[key], initial), 'LEAVE_CACHE_UNKNOWN');
    }
    return stable;
}
function stateRestored(s) {
    return s.max.hover === true && s.indicatorVisible === true && s.indicator.text === '1.0000';
}
function classify(record, firstEntry) {
    const s = record.observed;
    if (record.checkpoint === 'first-entry') { requireTrue(stateRestored(s), 'FIRST_ENTRY_INDEPENDENT_STATE'); return null; }
    if (record.checkpoint === 'leave') {
        const conditions = Object.fromEntries(['hover', 'indicatorVisible', 'staleTarget'].map(k => [k, s[k]]));
        return Object.values(conditions).some(v => v !== false) ? {class: CONTINUABLE[0], side: record.side, conditions} : null;
    }
    requireTrue(firstEntry?.checkpoint === 'first-entry' && firstEntry.side === record.side, 'FIRST_ENTRY_REFERENCE_MISSING');
    const diff = rgbaDiff(firstEntry.rgba_after, record.rgba_after);
    return !stateRestored(s) || diff.different_channels ? {class: CONTINUABLE[1], side: record.side,
        max_hover: s.max.hover, indicator_visible: s.indicatorVisible, indicator_text: s.indicator.text, restoration_pixels: diff} : null;
}
function requireContinuation(failure, proof) {
    requireTrue(CONTINUABLE.includes(failure?.class) && proof?.persisted === true && proof.stable === true &&
        proof.trusted === true && proof.identity === true, 'FAILURE_NOT_CONTINUABLE');
}
function validateClick(final, initial) {
    validateStateIdentity(final.state, initial); validateMaxHit(final.state, initial);
    validateEvents(final.events, 'down', initial); validateEvents(final.events, 'up-browser-generates-click', initial);
    requireTrue(targetIsMax(final.state.downTarget, initial) && targetIsMax(final.state.upTarget, initial) &&
        final.state.downPoint === null, 'CLICK_DOWN_UP_IDENTITY');
    requireTrue(Array.isArray(final.clicks) && final.clicks.length === 1, 'STAT_CLICK_COUNT');
    const c = final.clicks[0];
    requireTrue(c.seriesId === 'heat-statistics' && c.seriesIndex === 2 && c.dataIndex === 1 && c.row === 'ramp' &&
        same(c.value, [2, 0, 1, 100, -1, 0]) && targetIsMax(c.target, initial) && c.native?.isTrusted === true &&
        final.events.some(e => e.channel === 'dom' && e.type === 'click' && same(e.native, c.native)), 'STAT_CLICK_ROLE');
    const callbacks = final.events.filter(e => e.channel === 'echarts');
    requireTrue(callbacks.length === 1 && callbacks[0].type === 'click' && callbacks[0].action === 'up-browser-generates-click', 'ECHARTS_CLICK_EVENT');
    const {index, action, channel, type, ...callback} = callbacks[0];
    requireTrue(same(callback, c), 'ECHARTS_CLICK_RECORD_BINDING');
}
function validateHistory(current, previous, {allowClick = false, final = false} = {}) {
    requireTrue(Array.isArray(current?.events) && Array.isArray(current?.clicks) &&
        (allowClick ? current.clicks.length === 1 : current.clicks.length === 0), 'UNPLANNED_CLICK_HISTORY');
    if (previous) requireTrue(current.events.length >= previous.events.length &&
        same(current.events.slice(0, previous.events.length), previous.events), 'EVENT_HISTORY_NOT_PREFIX');
    if (final) requireTrue(previous && same(current.events, previous.events) && same(current.clicks, previous.clicks) &&
        same(current.state, previous.state) && same(current.errors, previous.errors), 'FINAL_EVENT_OR_STATE_CHANGED');
}
function validateDown(observation, initial) {
    validateStateIdentity(observation.state, initial); validateMaxHit(observation.state, initial);
    validateEvents(observation.events, 'down', initial);
    requireTrue(targetIsMax(observation.state.downTarget, initial) && same(observation.state.downPoint, [1288, 61]), 'DOWN_COORDINATE_IDENTITY');
}
function pairNeutral(left, right, assertNeutral) {
    requireTrue(left?.checkpoint === 'leave' && left.side === 'left' && right?.checkpoint === 'leave' && right.side === 'right', 'NEUTRAL_PAIR_INCOMPLETE');
    const observation = {errors: [], actual: left.observed, reference: right.observed};
    try { assertNeutral(observation); return {called: 1, mapping: {actual: 'left', reference: 'right'}, error: null}; }
    catch (e) { return {called: 1, mapping: {actual: 'left', reference: 'right'}, error: info(e),
        scope: 'Original assertion first exception only; independent side conditions saved separately'}; }
}
async function main({env = process.env, args = process.argv.slice(2)} = {}) {
    const [base, output] = args, now = Date.now(), end = Number(env.HEAT_MINMAX_BODY_DEADLINE_MS);
    requireTrue(Number.isSafeInteger(end) && end > now + 2000 && end <= now + 90000, 'INHERITED_BODY_DEADLINE');
    requireTrue(base === 'http://127.0.0.1:18180' && path.isAbsolute(output || '') && env.HEAT_POINTER_RUN &&
        output === path.join(env.HEAT_POINTER_RUN, 'browser') && env.NODE_OPTIONS === '--require ' +
        path.resolve(__dirname, '../heat_minmax_diagnostic/remote_cdp.cjs'), 'OWNED_SUPERVISOR_REQUIRED');
    const guard = bounded(end - 2000), finalGuard = bounded(end);
    const preparation = env.HEAT_MINMAX_PREPARATION;
    requireTrue(path.isAbsolute(preparation || ''), 'PREPARATION_PATH');
    const scenarioBytes = await guard('read-scenario', () => fs.readFile(path.join(preparation, 'SCENARIO.json')));
    const s = JSON.parse(scenarioBytes); requireScenario(s);
    const manifestBytes = await guard('read-manifest', () => fs.readFile(path.join(preparation, 'manifest.json')));
    const manifest = JSON.parse(manifestBytes), repo = path.resolve(__dirname, '../..');
    requireTrue(manifest.sources?.['dataviewer/static/js/echarts.min.js'] === BUNDLE_SHA, 'MANIFEST_BUNDLE');
    const sourcePins = {};
    for (const name of ['scripts/heat_reentry_diagnostic/controller.cjs', 'scripts/heat_reentry_diagnostic/page_fixture.cjs',
        'scripts/heat_minmax_diagnostic/sampler/collector.cjs', 'dataviewer/static/js/echarts.min.js']) {
        const bytes = await guard('source-pin:' + name, () => fs.readFile(path.join(repo, name)));
        const expected = name.startsWith('scripts/') ? manifest.maintained_source_pins?.[path.join(repo, name)] : manifest.sources[name];
        requireTrue(expected === sha(bytes), 'SOURCE_PIN:' + name); sourcePins[name] = sha(bytes);
    }
    const outputBefore = Number(env.HEAT_MINMAX_OUTPUT_BYTES_BEFORE);
    requireTrue(Number.isSafeInteger(outputBefore) && outputBefore >= 0 && outputBefore < 16 * 1024 ** 2, 'OUTPUT_BEFORE');
    await guard('create-output', () => fs.mkdir(output, {mode: 0o700}));
    requireTrue(await guard('output-realpath', () => fs.realpath(output)) === output, 'OUTPUT_SYMLINK');
    await guard('create-evidence', () => fs.mkdir(path.join(output, 'evidence'), {mode: 0o700}));
    let rawWritten = 0, otherWritten = 0;
    const refs = [], rawReferences = [], metadataReferences = [], pageErrors = [], result = {schema: 'archvisual.heat-reentry-result.v1', mode: MODE, acquisition_complete: false,
        diagnostic_failures: [], fatal_error: null, refs, raw_refs: rawReferences, metadata_refs: metadataReferences,
        sides: {}, pair_neutral: null, pixel_comparisons: [], page_errors: pageErrors,
        source_pins: sourcePins, scenario_sha256: sha(scenarioBytes), manifest_sha256: sha(manifestBytes),
        pixel_tolerance: 0, expected: {row: 'ramp', seriesIndex: 2, dataIndex: 1, statisticIndex: 2, raw: 100, normalized: 1, label: '1.0000'},
        started_epoch_ms: now, body_deadline_epoch_ms: end, cancellation_proven: false,
        cleanup: 'EXTERNAL_ABSOLUTE_299_SUPERVISOR_REQUIRED', formal_neutral_pass: false, not_full_gate: true};
    async function save(name, value, raw = false) {
        const bytes = Buffer.from(JSON.stringify(value));
        requireTrue(bytes.length <= (raw ? s.max_raw_bytes : 1024 ** 2), 'ARTIFACT_SIZE:' + name);
        requireTrue(rawWritten + (raw ? bytes.length : 0) <= s.sampler_budget_bytes - 1024 ** 2 &&
            otherWritten + (raw ? 0 : bytes.length) <= s.controller_failure_reserve_bytes &&
            outputBefore + rawWritten + otherWritten + bytes.length + 16 * 1024 ** 2 <= s.total_output_budget_bytes, 'EVIDENCE_BUDGET');
        await finalGuard('save:' + name, () => fs.writeFile(path.join(output, name), bytes, {flag: 'wx', mode: 0o600}));
        if (raw) rawWritten += bytes.length; else otherWritten += bytes.length;
        const ref = {path: name, sha256: sha(bytes), bytes: bytes.length}; refs.push(ref);
        (raw ? rawReferences : metadataReferences).push(ref); return ref;
    }
    const rawRefs = {};
    async function load(ref) {
        const bytes = await guard('read-raw:' + ref.path, () => fs.readFile(path.join(output, ref.path)));
        requireTrue(bytes.length === ref.bytes && sha(bytes) === ref.sha256, 'RAW_REF_DRIFT'); return JSON.parse(bytes);
    }
    async function settle(page, stage) {
        await guard('two-frames:' + stage, () => page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))), 100);
        await guard('fixed-wait:' + stage, () => page.waitForTimeout(50), 50);
    }
    try {
        const {chromium} = require('playwright');
        const browser = await guard('connect-authenticated-owned-browser', () => chromium.launch(), 12000);
        for (const side of ['left', 'right']) {
            const page = await guard('new-page:' + side, () => browser.newPage({viewport: s.viewport, deviceScaleFactor: 1}), 2000);
            page.on('pageerror', e => pageErrors.push({side, ...info(e)}));
            await guard('open-blank:' + side, () => page.goto(base + '/blank', {waitUntil: 'load', timeout: 10000}), 12000);
            const installed = await guard('install-observers:' + side, () => page.evaluate(installFixture, {side}));
            const sideRecord = {side, installed, initial: null, actions: [], refs: [], final: null};
            result.sides[side] = sideRecord;
            let previousObservation = null;
            for (const action of ACTIONS) {
                requireTrue(!pageErrors.length, 'PAGE_ERROR');
                await guard('set-stage:' + side + ':' + action.stage, () => page.evaluate(stage => window.__heatReentry.setAction(stage), action.stage));
                const journal = {action, started_epoch_ms: Date.now(), completed_epoch_ms: null}; sideRecord.actions.push(journal);
                await guard('real-input:' + side + ':' + action.stage, () => action.command === 'mouse.move' ?
                    page.mouse.move(action.x, action.y, {steps: 1}) : action.command === 'mouse.down' ?
                        page.mouse.down({button: 'left'}) : page.mouse.up({button: 'left'}), 1000);
                await settle(page, action.stage); journal.completed_epoch_ms = Date.now();
                if (action.stage === 'before-chart') {
                    sideRecord.initial = await guard('initialize:' + side, () => page.evaluate(() => window.__heatReentry.initialize()));
                    await settle(page, 'initialize');
                    await save('initial-' + side + '.json', sideRecord.initial); continue;
                }
                if (CHECKPOINTS.includes(action.stage)) {
                    const raw = await guard('capture:' + side + ':' + action.stage, () => page.evaluate(stage => window.__heatReentry.capture(stage), action.stage), 1000);
                    const ref = await save('evidence/' + side + '-' + action.stage + '.json', raw, true);
                    sideRecord.refs.push(ref); rawRefs[side + ':' + action.stage] = ref;
                    const initial = sideRecord.initial.state;
                    validateEvents(raw.events, 'before-chart', initial);
                    validateRaw(raw, initial);
                    validateHistory(raw, previousObservation); previousObservation = {events: raw.events, clicks: raw.clicks};
                    const first = action.stage === 'same-max-reentry' ? await load(rawRefs[side + ':first-entry']) : null;
                    const failure = classify(raw, first);
                    if (failure) {
                        requireContinuation(failure, {persisted: true, stable: true, trusted: true, identity: true});
                        result.diagnostic_failures.push({...failure, ref});
                    }
                    await save('judgment-' + side + '-' + action.stage + '.json', {side, checkpoint: action.stage,
                        ref, continued_failure: failure, stable_rgba: true, known_identity: true, trusted_native_events: true});
                } else {
                    const observation = await guard('click-state:' + side + ':' + action.stage, () => page.evaluate(() => window.__heatReentry.snapshot()));
                    await save('action-' + side + '-' + action.stage + '.json', observation);
                    validateStateIdentity(observation.state, sideRecord.initial.state);
                    validateEvents(observation.events, action.stage, sideRecord.initial.state);
                    validateHistory(observation, previousObservation, {allowClick: action.stage === 'up-browser-generates-click'});
                    previousObservation = observation;
                    if (action.stage === 'down') validateDown(observation, sideRecord.initial.state);
                    if (action.stage === 'up-browser-generates-click') validateClick(observation, sideRecord.initial.state);
                }
            }
            requireTrue(!pageErrors.length, 'PAGE_ERROR');
            sideRecord.final = await guard('finish-observation:' + side, () => page.evaluate(() => window.__heatReentry.finish()));
            validateHistory(sideRecord.final, previousObservation, {allowClick: true, final: true});
            validateClick(sideRecord.final, sideRecord.initial.state);
            const sideRef = await save('side-' + side + '.json', sideRecord);
            result.sides[side] = {ref: sideRef, actions: sideRecord.actions, refs: sideRecord.refs};
            await guard('close-owned-context:' + side, () => page.context().close(), 1000);
        }
        const {assertNeutral} = require('../heat_minmax_diagnostic/sampler/collector.cjs');
        result.pair_neutral = pairNeutral(await load(rawRefs['left:leave']), await load(rawRefs['right:leave']), assertNeutral);
        for (const checkpoint of CHECKPOINTS) {
            const left = await load(rawRefs['left:' + checkpoint]), right = await load(rawRefs['right:' + checkpoint]);
            const diff = rgbaDiff(left.rgba_after, right.rgba_after);
            const comparison = {checkpoint, left: rawRefs['left:' + checkpoint], right: rawRefs['right:' + checkpoint], ...diff};
            result.pixel_comparisons.push(comparison);
            if (diff.different_channels) result.diagnostic_failures.push({class: 'PAIR_PIXEL_MISMATCH_AFTER_ALL_ACTIONS', ...comparison});
        }
        result.acquisition_complete = true;
    } catch (e) { result.fatal_error = info(e); }
    result.ended_epoch_ms = Date.now(); result.raw_bytes = rawWritten; result.metadata_bytes_before_result = otherWritten;
    result.status = result.fatal_error ? 'DIAGNOSTIC_FATAL_INCOMPLETE' : result.diagnostic_failures.length || result.pair_neutral?.error ?
        'DIAGNOSTIC_COMPLETE_WITH_FAILURES' : 'ISOLATED_DIAGNOSTIC_CONSISTENT_NOT_FULL_GATE';
    const rawExit = result.acquisition_complete && !result.fatal_error && !result.diagnostic_failures.length && !result.pair_neutral?.error ? 0 : 1;
    result.raw_exit = rawExit;
    // Freeze a copy: the result's ref cannot recursively refer to itself.
    await save('result.json', {...result, refs: refs.slice(), raw_refs: rawReferences.slice(), metadata_refs: metadataReferences.slice()});
    return rawExit;
}
module.exports = {MODE, BUNDLE_SHA, CONTINUABLE, ACTIONS, CHECKPOINTS, bounded, requireScenario,
    decodeFrame, rgbaDiff, validateStateIdentity, validateEvents, validateRaw, classify,
    requireContinuation, validateHistory, validateDown, validateClick, pairNeutral, main};
if (require.main === module) main().then(code => process.exit(code), e => {
    console.error(JSON.stringify({status: 'FATAL_CONTROLLER', error: info(e), cleanup: 'OUTER_SUPERVISOR_REQUIRED'}));
    process.exit(1);
});
