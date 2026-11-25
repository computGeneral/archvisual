#!/usr/bin/env node
'use strict';
// New-controller pure rejection fixtures. No ECharts execution, Playwright,
// browser, HTTP server, child process, network, or old three-sequence rerun.
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), crypto = require('node:crypto');
const vm = require('node:vm');
const c = require('./controller.cjs');
const {installFixture} = require('./page_fixture.cjs');
const {assertNeutral} = require('../heat_minmax_diagnostic/sampler/collector.cjs');
const tests = [];
function test(name, fn) { tests.push({name, fn}); }
const clone = value => JSON.parse(JSON.stringify(value));
function baseState() {
    function el(name, oid) { return {oid, role: name, attached: true, equalsInitialMin: name === 'min',
        equalsInitialMax: name === 'max', equalsCurrentMin: name === 'min', equalsCurrentMax: name === 'max',
        hover: name === 'max', hoverState: name === 'max' ? 2 : 0, inHover: false,
        currentStates: name === 'max' ? ['emphasis'] : [], external: false}; }
    const min = el('min', 3), max = el('max', 4);
    return {chartOid: 1, zrOid: 2, min, max, geometry: {x: 2, y: 39, width: 1316, height: 848, dpr: 1},
        dom_roles: {outside: {oid: 11, nodeName: 'DIV', id: 'outside', role: 'outside'},
            'chart-host': {oid: 12, nodeName: 'DIV', id: 'chart', role: 'chart-host'},
            'owned-body': {oid: 13, nodeName: 'BODY', id: null, role: 'owned-body'},
            'owned-html': {oid: 14, nodeName: 'HTML', id: null, role: 'owned-html'}},
        statistic: {seriesId: 'heat-statistics', seriesIndex: 2, dataIndex: 1, value: [2, 0, 1, 100, -1, 0], row: 'ramp'},
        cache: {oid: 7, x: 1288, y: 61, target: max, topTarget: max}, downTarget: null, upTarget: null,
        downPoint: null, hit: null, hover: true, indicatorVisible: true, staleTarget: true,
        externalHighlight: false, indicator: {symbolOid: 5, labelOid: 6, symbolInvisible: false,
            labelInvisible: false, symbolIgnore: false, labelIgnore: false, text: '1.0000'},
        displayListCount: 8, hoverLayerThreshold: 3000, errors: []};
}
const b64 = Buffer.alloc(4463872).toString('base64');
const frame = () => ({width: 1316, height: 848, encoding: 'base64-rgba-u8', data: b64,
    layers: [{oid: 10, domIndex: 0, zIndex: 0, id: 'zr_0', width: 1316, height: 848, x: 2, y: 39,
        cssWidth: 1316, cssHeight: 848, transform: 'none', opacity: '1', mixBlendMode: 'normal', filter: 'none',
        visibility: 'visible', display: 'block'}]});
function native(type, oid, where = 'max') {
    return {oid, type, isTrusted: true, clientX: where === 'max' ? 1290 : 10,
        clientY: where === 'max' ? 100 : 10, button: type === 'mousemove' ? 0 : 0,
        buttons: type === 'mousedown' ? 1 : 0,
        target: {oid: where === 'max' ? 10 : 11, nodeName: where === 'max' ? 'CANVAS' : 'DIV',
            id: where === 'max' ? null : 'outside', role: where === 'max' ? 'chart-canvas' : 'outside'}, relatedTarget: null};
}
function events(stage, initial) {
    const values = [], add = x => values.push({index: values.length, action: stage, ...x});
    const where = ['before-chart', 'leave'].includes(stage) ? 'outside' : 'max';
    if (stage === 'leave') {
        const out = native('mouseout', 20); out.clientX = 10; out.clientY = 10;
        out.relatedTarget = native('mousemove', 21, 'outside').target;
        add({channel: 'dom', type: 'mouseout', native: out});
        add({channel: 'zrender', type: 'mouseout', native: out, target: initial.max});
        add({channel: 'zrender', type: 'globalout', native: out, target: null});
    }
    if (stage === 'first-entry' || stage === 'same-max-reentry') {
        const over = native('mouseover', 22); over.relatedTarget = native('mousemove', 21, 'outside').target;
        add({channel: 'dom', type: 'mouseover', native: over});
    }
    const type = stage === 'down' ? 'mousedown' : stage === 'up-browser-generates-click' ? 'mouseup' : 'mousemove';
    const dom = native(type, 23, where); add({channel: 'dom', type, native: dom});
    if (!['before-chart', 'leave'].includes(stage)) add({channel: 'zrender', type, native: dom, target: initial.max});
    if (stage === 'first-entry') add({channel: 'zrender', type: 'mouseover', native: dom, target: initial.max});
    if (stage === 'up-browser-generates-click') {
        const click = native('click', 24); add({channel: 'dom', type: 'click', native: click});
        add({channel: 'zrender', type: 'click', native: click, target: initial.max});
    }
    const seen = new Set();
    for (const e of values) if (e.native && !seen.has(e.native)) {
        seen.add(e.native); e.native.oid += c.ACTIONS.findIndex(a => a.stage === stage) * 100;
    }
    return values;
}
function raw(checkpoint = 'first-entry', side = 'left') {
    const s = baseState();
    if (checkpoint === 'leave') { s.hover = false; s.max.hover = false; s.max.hoverState = 0;
        s.max.currentStates = []; s.indicatorVisible = false; s.indicator.symbolInvisible = true; s.indicator.labelInvisible = true; }
    return {schema: 'archvisual.heat-reentry-raw.v1', side, checkpoint, state_before: clone(s), state_after: clone(s),
        observed: {...clone(s), hit: {target: clone(s.max), topTarget: clone(s.max)}},
        rgba_before: frame(), rgba_after: frame(), events: events(checkpoint, s), clicks: [], errors: []};
}
test('trusted first entry independently validates', () => { const r = raw(); c.validateRaw(r, baseState()); assert.equal(c.classify(r), null); });
for (const stage of c.CHECKPOINTS) {
    test(stage + ' rejects untrusted DOM', () => { const r = raw(stage); r.events.find(e => e.channel === 'dom').native.isTrusted = false;
        assert.throws(() => c.validateRaw(r, baseState()), /UNTRUSTED_DOM_EVENT/); });
    test(stage + ' rejects target replacement', () => { const r = raw(stage); r.state_before.max.oid = 99;
        assert.throws(() => c.validateRaw(r, baseState()), /OBJECT_IDENTITY/); });
    test(stage + ' rejects unknown observer errors', () => { const r = raw(stage); r.errors.push('missing');
        assert.throws(() => c.validateRaw(r, baseState()), /RAW_CONTRACT/); });
}
test('native callback needs actual DOM object link', () => { const r = raw(); r.events.find(e => e.channel === 'zrender').native = {...native('mousemove', 999)};
    assert.throws(() => c.validateRaw(r, baseState()), /ZR_NATIVE_LINK/); });
test('real mouseout must cross into owned outside', () => { const r = raw('leave'); r.events[0].native.relatedTarget = {role: 'OTHER'};
    assert.throws(() => c.validateRaw(r, baseState()), /NATIVE_DOM_ROLE/); });
test('missing globalout rejects', () => { const r = raw('leave'); r.events.splice(2, 1); r.events.forEach((e, i) => e.index = i);
    assert.throws(() => c.validateRaw(r, baseState()), /NO_ZR_LEAVE/); });
test('unknown cache target rejects before known-neutral exception', () => { const r = raw('leave');
    for (const s of [r.state_before, r.state_after, r.observed]) s.cache.target = {role: 'UNKNOWN', oid: 999};
    assert.throws(() => c.validateRaw(r, baseState()), /LEAVE_CACHE_UNKNOWN/); });
test('no neutral coercion from undefined', () => { const r = raw('leave'); r.observed.staleTarget = undefined;
    assert.throws(() => c.validateRaw(r, baseState()), /STATE_UNKNOWN/); });
test('observer state change stops', () => { const r = raw(); r.state_after.cache.oid = 77;
    assert.throws(() => c.validateRaw(r, baseState()), /OBSERVER_STATE_CHANGE/); });
test('observer layer change stops', () => { const r = raw(); r.rgba_after.layers[0].oid = 77;
    assert.throws(() => c.validateRaw(r, baseState()), /OBSERVER_LAYER_CHANGE/); });
test('single channel instability stops with zero tolerance', () => { const r = raw(), b = Buffer.alloc(4463872); b[3] = 1;
    r.rgba_after.data = b.toString('base64'); assert.throws(() => c.validateRaw(r, baseState()), /OBSERVER_RGBA_UNSTABLE/); });
test('first entry cannot use reentry exception', () => { const r = raw(); r.observed.max.hover = false;
    assert.throws(() => c.classify(r), /FIRST_ENTRY_INDEPENDENT_STATE/); });
test('known stale cache remains a recorded neutral failure', () => { const r = raw('leave'); c.validateRaw(r, baseState());
    assert.deepEqual(c.classify(r), {class: c.CONTINUABLE[0], side: 'left', conditions: {hover: false, indicatorVisible: false, staleTarget: true}}); });
test('known reentry state restoration fails despite symmetric pixels', () => { const r = raw('same-max-reentry'); r.observed.max.hover = false;
    assert.equal(c.classify(r, raw()).class, c.CONTINUABLE[1]); });
test('reentry full canvas one-channel drift remains failure', () => { const r = raw('same-max-reentry'), b = Buffer.alloc(4463872); b[100] = 1;
    r.rgba_after.data = b.toString('base64'); const failure = c.classify(r, raw());
    assert.equal(failure.class, c.CONTINUABLE[1]); assert.equal(failure.restoration_pixels.different_channels, 1); });
test('restoration requires same-side first record', () => assert.throws(() => c.classify(raw('same-max-reentry'), raw('first-entry', 'right')), /FIRST_ENTRY_REFERENCE/));
for (const key of ['persisted', 'stable', 'trusted', 'identity']) test('continuation rejects missing ' + key, () => {
    const proof = {persisted: true, stable: true, trusted: true, identity: true}; delete proof[key];
    assert.throws(() => c.requireContinuation({class: c.CONTINUABLE[0]}, proof), /NOT_CONTINUABLE/);
});
test('only exact two behavior failures may continue', () => {
    const proof = {persisted: true, stable: true, trusted: true, identity: true};
    c.CONTINUABLE.forEach(cls => c.requireContinuation({class: cls}, proof));
    ['DEADLINE', 'UNKNOWN_TARGET', 'PAIR_PIXEL_MISMATCH_AFTER_ALL_ACTIONS', '', null].forEach(cls =>
        assert.throws(() => c.requireContinuation({class: cls}, proof), /NOT_CONTINUABLE/));
});
test('no default second side or premature formal neutral call', () => {
    let called = 0;
    assert.throws(() => c.pairNeutral(raw('leave'), null, () => called++), /PAIR_INCOMPLETE/); assert.equal(called, 0);
});
test('original assertion called once and preserves first exception', () => {
    let called = 0; const verdict = c.pairNeutral(raw('leave'), raw('leave', 'right'), x => { called++; assertNeutral(x); });
    assert.equal(called, 1); assert.equal(verdict.error.message, 'NEUTRAL_UNVERIFIED:actual');
    assert.deepEqual(verdict.mapping, {actual: 'left', reference: 'right'});
});
test('original neutral predicate still checks reference after actual succeeds', () => {
    const left = raw('leave'); left.observed.staleTarget = false;
    assert.equal(c.pairNeutral(left, raw('leave', 'right'), assertNeutral).error.message, 'NEUTRAL_UNVERIFIED:reference');
});
test('expired thunk performs no new action', async () => { let called = 0;
    await assert.rejects(c.bounded(99, () => 100)('move', () => { called++; }), /DEADLINE_BEFORE/); assert.equal(called, 0);
});
test('insufficient minimum reserve performs no new action', async () => { let called = 0;
    await assert.rejects(c.bounded(101, () => 100)('move', () => { called++; }, 10), /DEADLINE_BEFORE/); assert.equal(called, 0);
});
test('allowed thunk runs exactly once', async () => { let called = 0;
    assert.equal(await c.bounded(Date.now() + 1000)('read', () => ++called), 1); assert.equal(called, 1);
});
test('raw byte format refuses truncation', () => assert.throws(() => c.decodeFrame({...frame(), data: b64.slice(4)}), /RGBA_LAYOUT/));
test('canvas geometry cannot shrink for budget', () => assert.throws(() => c.decodeFrame({...frame(), width: 500}), /RGBA_LAYOUT/));
test('down-up native click linkage rejects other target', () => {
    const initial = baseState(), down = events('down', initial), up = events('up-browser-generates-click', initial);
    const list = down.concat(up).map((e, i) => ({...e, index: i}));
    list.find(e => e.channel === 'dom' && e.type === 'click').native.target.oid = 100;
    assert.throws(() => c.validateEvents(list, 'up-browser-generates-click', initial), /NATIVE_DOM_IDENTITY_CHANGED/);
});
function clickObservation() {
    const initial = baseState(), state = baseState();
    state.hit = {target: state.max, topTarget: state.max};
    state.downTarget = state.max; state.upTarget = state.max; state.downPoint = null;
    const list = events('down', initial).concat(events('up-browser-generates-click', initial)).map((e, i) => ({...e, index: i}));
    const click = list.find(e => e.channel === 'dom' && e.type === 'click');
    const record = {seriesId: 'heat-statistics', seriesIndex: 2, dataIndex: 1,
        value: [2, 0, 1, 100, -1, 0], row: 'ramp', target: state.max, native: click.native};
    list.push({index: list.length, action: 'up-browser-generates-click', channel: 'echarts', type: 'click', ...record});
    return {state, events: list, clicks: [record]};
}
test('real bundle click clears downPoint before callback', () => c.validateClick(clickObservation(), baseState()));
test('final click rejects stale downPoint', () => { const o = clickObservation(); o.state.downPoint = [1288, 61];
    assert.throws(() => c.validateClick(o, baseState()), /CLICK_DOWN_UP_IDENTITY/); });
test('down snapshot independently records fixed coordinates', () => { const o = clickObservation(); o.state.downPoint = [1288, 61];
    c.validateDown(o, baseState()); o.state.downPoint = null;
    assert.throws(() => c.validateDown(o, baseState()), /DOWN_COORDINATE_IDENTITY/); });
test('unexpected additional click is fatal', () => { const o = clickObservation(); const last = clone(o.events.at(-2));
    last.channel = 'dom';
    last.index = o.events.length; last.native.oid += 100; o.events.push(last);
    assert.throws(() => c.validateClick(o, baseState()), /NATIVE_CLICK_CHAIN/); });
test('actual hit record must have distinct target/topTarget keys', () => { const r = raw(); r.observed.hit = r.observed.max;
    assert.throws(() => c.validateRaw(r, baseState()), /READONLY_MAX_HIT_UNKNOWN/); });
test('first entry requires native-linked ZRender mouseover', () => { const r = raw(); r.events = r.events.filter(e => !(e.channel === 'zrender' && e.type === 'mouseover'));
    r.events.forEach((e, i) => e.index = i); assert.throws(() => c.validateRaw(r, baseState()), /MISSING_FIRST_ZR_MOUSEOVER/); });
test('relatedTarget must retain the owned outside DOM identity', () => { const r = raw(); r.events.find(e => e.type === 'mouseover' && e.channel === 'dom').native.relatedTarget.role = 'OTHER';
    assert.throws(() => c.validateRaw(r, baseState()), /NATIVE_DOM_ROLE/); });
test('down requires a held left button', () => { const o = clickObservation();
    o.events.find(e => e.channel === 'dom' && e.type === 'mousedown').native.buttons = 0;
    assert.throws(() => c.validateClick(o, baseState()), /UNPLANNED_NATIVE_DOWN/); });
test('up must release the left button', () => { const o = clickObservation();
    o.events.find(e => e.channel === 'dom' && e.type === 'mouseup').native.buttons = 1;
    assert.throws(() => c.validateClick(o, baseState()), /UNPLANNED_NATIVE_UP/); });
test('statistical role comes from actual series data', () => { const r = raw(); r.observed.statistic.value[3] = 99;
    assert.throws(() => c.validateRaw(r, baseState()), /STATISTIC_ROLE_OR_VALUE/); });
test('first-entry event order is verified', () => { const r = raw(); const a = r.events.findIndex(e => e.channel === 'zrender');
    [r.events[a], r.events[a + 1]] = [r.events[a + 1], r.events[a]]; r.events.forEach((e, i) => e.index = i);
    assert.throws(() => c.validateRaw(r, baseState()), /ZR_ENTRY_ORDER/); });
function blankEntry(sourceRole) {
    const s = baseState(), out = native('mouseout', 101, 'outside');
    out.target = clone(s.dom_roles[sourceRole]); out.relatedTarget = clone(s.dom_roles.outside);
    const over = native('mouseover', 102, 'outside'); over.relatedTarget = clone(s.dom_roles[sourceRole]);
    return [{channel: 'dom', type: 'mouseout', native: out}, {channel: 'dom', type: 'mouseover', native: over},
        {channel: 'dom', type: 'mousemove', native: native('mousemove', 103, 'outside')}].map((e, index) => ({...e, index, action: 'before-chart'}));
}
for (const role of ['chart-host', 'owned-body', 'owned-html']) test('pre-chart positioning preserves known ' + role + ' leave', () =>
    c.validateEvents(blankEntry(role), 'before-chart', baseState()));
test('pre-chart positioning rejects unknown root identity', () => { const e = blankEntry('owned-body'); e[0].native.target.oid = 333;
    assert.throws(() => c.validateEvents(e, 'before-chart', baseState()), /UNREGISTERED_BLANK_DOM_IDENTITY/); });
test('blank root exception ends when chart exists', () => { const e = blankEntry('owned-body'); e.forEach(x => x.action = 'leave');
    assert.throws(() => c.validateEvents(e, 'leave', baseState()), /NATIVE_DOM_ROLE/); });
test('microtask deadline check stops expired thunk', async () => {
    let read = 0, invoked = 0; const clock = () => ++read === 1 ? 90 : 101;
    await assert.rejects(c.bounded(100, clock)('move', () => invoked++), /DEADLINE_BEFORE_THUNK/); assert.equal(invoked, 0);
});
function fakeBlankPage() {
    const handlers = {}, outside = {nodeName: 'DIV', id: 'outside', getBoundingClientRect: () => ({x: 0, y: 0, right: 32, bottom: 32})};
    const host = {nodeName: 'DIV', id: 'chart', children: [], contains: () => false,
        getBoundingClientRect: () => ({x: 2, y: 39, width: 1316, height: 848})};
    const document = {body: {nodeName: 'BODY'}, documentElement: {nodeName: 'HTML'},
        querySelector: selector => selector === '#outside' ? outside : host,
        addEventListener: (type, listener) => { handlers[type] = listener; }, removeEventListener() {}};
    const window = {echarts: {version: '5.5.0', zrender: {version: '5.5.0'}}, devicePixelRatio: 1, innerWidth: 1500, innerHeight: 900};
    const context = vm.createContext({window, document, devicePixelRatio: 1, HTMLCanvasElement: class {}});
    new vm.Script('(' + installFixture.toString() + ')({side:"left"})').runInContext(context, {timeout: 100});
    return {window, handlers, outside};
}
test('passive observer catches hostile error getters and records once', () => {
    const f = fakeBlankPage(), bad = {};
    for (const key of ['message', 'name', 'stack']) Object.defineProperty(bad, key, {get() { throw Symbol('no coercion'); }});
    const event = {}; Object.defineProperty(event, 'type', {get() { throw bad; }});
    assert.doesNotThrow(() => f.handlers.mousemove(event));
    assert.doesNotThrow(() => f.handlers.mousemove(event));
    const status = f.window.__heatReentry.observerStatus();
    assert.equal(status.stopped, true); assert.equal(status.errors.length, 1); assert.equal(status.errors[0].message, 'OBSERVER_CAPTURE_FAILED');
});
test('passive event limit becomes one sticky bounded error', () => {
    const f = fakeBlankPage();
    for (let i = 0; i < 1024; i++) f.handlers.mousemove({type: 'mousemove', target: f.outside, isTrusted: true, clientX: 10, clientY: 10});
    const s = f.window.__heatReentry.observerStatus();
    assert.equal(s.event_count, 512); assert.equal(s.errors.length, 1); assert.equal(s.stopped, true);
    assert.equal(s.errors[0].message, 'EVENT_BUDGET'); assert.ok(s.errors[0].stack.length <= 2048);
    assert.throws(() => f.window.__heatReentry.initialize(), /OBSERVER_FAILED_BEFORE_INITIALIZE/);
});
for (const value of [null, 0, -1, undefined]) test('chart identity refuses ' + String(value), () => {
    const s = baseState(); s.chartOid = value;
    assert.throws(() => c.validateStateIdentity(s, s), /INSTANCE_IDENTITY_UNKNOWN_OR_ALIASED/);
});
test('distinct graphic instances cannot share identity', () => { const s = baseState(); s.indicator.labelOid = s.max.oid;
    assert.throws(() => c.validateStateIdentity(s, s), /INSTANCE_IDENTITY_UNKNOWN_OR_ALIASED/); });
test('event history must be an unchanged prefix', () => { const previous = {events: [{index: 0, type: 'move'}], clicks: []};
    c.validateHistory({...previous, events: [...previous.events, {index: 1, type: 'leave'}]}, previous);
    assert.throws(() => c.validateHistory({events: [{index: 0, type: 'replace'}], clicks: []}, previous), /EVENT_HISTORY_NOT_PREFIX/); });
test('unexpected pre-click callback stops before more actions', () => assert.throws(() =>
    c.validateHistory({events: [], clicks: [{value: 1}]}, null), /UNPLANNED_CLICK_HISTORY/));
test('final snapshot cannot append extra events', () => { const previous = clickObservation();
    const current = clone(previous); current.events.push({index: current.events.length});
    assert.throws(() => c.validateHistory(current, previous, {allowClick: true, final: true}), /FINAL_EVENT_OR_STATE_CHANGED/); });
test('click record must equal the sole ECharts callback', () => { const o = clickObservation(); o.events.at(-1).row = 'other';
    assert.throws(() => c.validateClick(o, baseState()), /ECHARTS_CLICK_RECORD_BINDING/); });
async function writerFixture(out) {
    // Exercise the actual controller.main/save with fake Playwright objects.
    // It has no transport, DOM, library execution, browser or synthetic-input
    // bypass in production. Every source byte and every saved ref is real.
    if (!path.isAbsolute(out || '') || !out.split(path.sep).includes('__output__') || fs.existsSync(out) ||
        fs.realpathSync(path.dirname(out)) !== path.dirname(out)) throw Error('FRESH_PHYSICAL_WRITER_OUTPUT_REQUIRED');
    fs.mkdirSync(out, {mode: 0o700});
    const prep = path.join(out, 'preparation'), run = path.join(out, 'case');
    fs.mkdirSync(prep); fs.mkdirSync(run);
    const marker = {scope: 'SYNTHETIC_NOT_BROWSER', no_network: true, no_dom: true, no_library_execution: true,
        native_event_fields_are_mock_values_not_browser_evidence: true,
        rgba_are_zero_buffers_not_canvas_observations: true,
        purpose: 'Actual controller writer -> independent Python reader -> outer verdict interface only'};
    fs.writeFileSync(path.join(out, 'SYNTHETIC_NOT_BROWSER.json'), JSON.stringify(marker, null, 2), {flag: 'wx'});
    const digest = value => crypto.createHash('sha256').update(value).digest('hex');
    const repo = path.resolve(__dirname, '../..');
    const sourcePaths = ['scripts/heat_reentry_diagnostic/controller.cjs', 'scripts/heat_reentry_diagnostic/page_fixture.cjs',
        'scripts/heat_minmax_diagnostic/sampler/collector.cjs'];
    const pins = Object.fromEntries(sourcePaths.map(name => [path.join(repo, name), digest(fs.readFileSync(path.join(repo, name)))]));
    const scenario = {mode: c.MODE, viewport: {width: 1500, height: 900}, original_chart_size: [1316, 848],
        max_canvas_pixels: 1115968, bundle_sha256: c.BUNDLE_SHA, approved_continuation_classes: c.CONTINUABLE,
        max_raw_bytes: 24 * 1024 ** 2, sampler_budget_bytes: 80 * 1024 ** 2,
        controller_failure_reserve_bytes: 32 * 1024 ** 2, total_output_budget_bytes: 128 * 1024 ** 2,
        fixture_provenance: marker};
    const scenarioBytes = JSON.stringify(scenario);
    fs.writeFileSync(path.join(prep, 'SCENARIO.json'), scenarioBytes, {flag: 'wx'});
    const manifest = {mode: c.MODE, source_root: repo, sources: {'dataviewer/static/js/echarts.min.js': c.BUNDLE_SHA},
        maintained_source_pins: pins, reentry_sources: Object.fromEntries(sourcePaths.slice(0, 2).map(n => [path.join(repo, n), pins[path.join(repo, n)]])),
        wrappers: {'sampler/collector.cjs': pins[path.join(repo, sourcePaths[2])]}, scenario_sha256: digest(scenarioBytes), fixture_provenance: marker};
    fs.writeFileSync(path.join(prep, 'manifest.json'), JSON.stringify(manifest), {flag: 'wx'});
    // The real runner saves this exact immutable manifest snapshot before the
    // controller. Include that runner-owned metadata in this interface fixture.
    fs.copyFileSync(path.join(prep, 'manifest.json'), path.join(run, 'PREPARATION_MANIFEST.json'), fs.constants.COPYFILE_EXCL);
    const source = installFixture.toString();
    const optionSource = source.slice(source.indexOf('function option() {'), source.indexOf('function initialize() {'));
    const option = new vm.Script(optionSource + ';option()').runInNewContext({}, {timeout: 100});
    let pageCount = 0;
    const invoked = [];
    function fakePage() {
        let side, stage, history = [], clickRecords = [], latest = null;
        const initial = baseState();
        function snapshot() {
            const s = latest || baseState();
            return {side, action: stage, state: clone(s), events: clone(history), clicks: clone(clickRecords), errors: [], fixture_provenance: marker.scope};
        }
        function mouse(command, args) {
            invoked.push({side, stage, command, args});
            const index = c.ACTIONS.findIndex(a => a.stage === stage);
            assert.equal(command, c.ACTIONS[index].command);
            const batch = events(stage, initial);
            history.push(...batch.map(e => ({...e, index: history.length + e.index})));
            latest = baseState(); latest.hit = {target: latest.max, topTarget: latest.max};
            if (stage === 'leave' || stage === 'same-max-reentry') {
                latest.hover = false; latest.max.hover = false; latest.max.hoverState = 0; latest.max.currentStates = [];
                latest.indicatorVisible = false; latest.indicator.symbolInvisible = true; latest.indicator.labelInvisible = true;
            }
            if (stage === 'down' || stage === 'up-browser-generates-click') {
                latest.downTarget = latest.max; latest.upTarget = latest.max;
                latest.downPoint = stage === 'down' ? [1288, 61] : null;
            }
            if (stage === 'up-browser-generates-click') {
                const event = history.find(e => e.channel === 'dom' && e.type === 'click');
                clickRecords = [{seriesId: 'heat-statistics', seriesIndex: 2, dataIndex: 1, value: [2, 0, 1, 100, -1, 0],
                    row: 'ramp', target: latest.max, native: event.native}];
                history.push({index: history.length, action: stage, channel: 'echarts', type: 'click', ...clickRecords[0]});
            }
        }
        return {on() {}, async goto(url) { assert.equal(url, 'http://127.0.0.1:18180/blank'); },
            mouse: {async move(x, y, opts) { mouse('mouse.move', {x, y, ...opts}); },
                async down(args) { mouse('mouse.down', args); }, async up(args) { mouse('mouse.up', args); }},
            async waitForTimeout(ms) { assert.equal(ms, 50); },
            context() { return {async close() {}}; },
            async evaluate(fn, arg) {
                const text = fn.toString();
                if (fn.name === 'installFixture') { side = arg.side; return {side, geometry: initial.geometry, nativeObserversInstalled: true, fixture_provenance: marker.scope}; }
                if (text.includes('.setAction(')) { stage = arg; return; }
                if (text.includes('requestAnimationFrame')) return;
                if (text.includes('.initialize(')) return {side, renderer: 'canvas', versions: {echarts: '5.5.0', zrender: '5.5.0'},
                    option, state: clone(initial), nativeInput: marker.scope, fixture_provenance: marker.scope};
                if (text.includes('.capture(')) {
                    const s = clone(latest); s.hit = null;
                    return {schema: 'archvisual.heat-reentry-raw.v1', side, checkpoint: stage, state_before: s, state_after: clone(s),
                        observed: clone(latest), rgba_before: frame(), rgba_after: frame(), events: clone(history), clicks: [], errors: [], fixture_provenance: marker.scope};
                }
                if (text.includes('.snapshot(') || text.includes('.finish(')) return snapshot();
                throw Error('UNEXPECTED_FAKE_PAGE_OPERATION:' + text);
            }};
    }
    const fakeBrowser = {async newPage(options) { assert.deepEqual(clone(options), {viewport: {width: 1500, height: 900}, deviceScaleFactor: 1}); pageCount++; return fakePage(); }};
    const controllerPath = path.join(__dirname, 'controller.cjs'), moduleObject = {exports: {}};
    const controllerRequire = name => name === 'playwright' ? {chromium: {async launch() { return fakeBrowser; }}} :
        name.startsWith('.') ? require(path.resolve(__dirname, name)) : require(name);
    const context = vm.createContext({require: controllerRequire, module: moduleObject, exports: moduleObject.exports,
        __dirname, __filename: controllerPath, process, Buffer, setTimeout, clearTimeout, console});
    new vm.Script(fs.readFileSync(controllerPath, 'utf8'), {filename: controllerPath}).runInContext(context, {timeout: 100});
    const rawExit = await moduleObject.exports.main({args: ['http://127.0.0.1:18180', path.join(run, 'browser')],
        env: {HEAT_MINMAX_BODY_DEADLINE_MS: String(Date.now() + 30000), HEAT_POINTER_RUN: run,
            HEAT_MINMAX_PREPARATION: prep, HEAT_MINMAX_OUTPUT_BYTES_BEFORE: '0',
            NODE_OPTIONS: '--require ' + path.resolve(__dirname, '../heat_minmax_diagnostic/remote_cdp.cjs')}});
    const result = JSON.parse(fs.readFileSync(path.join(run, 'browser/result.json')));
    const receipt = {scope: marker.scope, controller_raw_exit: rawExit, expected_behavior_raw_exit: 1,
        fixture_passed: rawExit === 1 && result.acquisition_complete === true && result.fatal_error === null &&
            result.diagnostic_failures.length === 4 && pageCount === 2 && invoked.length === 12,
        source_pins: pins, page_count: pageCount, mouse_calls: invoked,
        result_sha256: digest(fs.readFileSync(path.join(run, 'browser/result.json'))),
        raw_refs: result.raw_refs, metadata_refs: result.metadata_refs, raw_result_status: result.status,
        fatal_error: result.fatal_error, real_browser_executed: false};
    fs.writeFileSync(path.join(out, 'WRITER_FIXTURE_RECEIPT.json'), JSON.stringify(receipt, null, 2), {flag: 'wx'});
    console.log(JSON.stringify({scope: marker.scope, fixture_passed: receipt.fixture_passed, controller_raw_exit: rawExit,
        acquisition_complete: result.acquisition_complete, refs: result.refs.length, fatal_error: result.fatal_error}));
    return receipt.fixture_passed ? 0 : 1;
}
async function main() {
    if (process.argv[2] === '--writer-fixture') {
        if (process.argv.length !== 5 || process.argv[3] !== '--output') throw Error('Usage: test_contract.cjs --writer-fixture --output /absolute/new-dir');
        return writerFixture(process.argv[4]);
    }
    const began = Date.now(), rows = [];
    if (process.argv.length !== 4 || process.argv[2] !== '--output' || !path.isAbsolute(process.argv[3]))
        throw Error('Usage: node test_contract.cjs --output /absolute/__output__/fresh-dir');
    const out = process.argv[3]; if (!out.split(path.sep).includes('__output__') || fs.existsSync(out) || fs.realpathSync(path.dirname(out)) !== path.dirname(out))
        throw Error('FRESH_PHYSICAL_OUTPUT_REQUIRED');
    fs.mkdirSync(out, {mode: 0o700});
    for (const t of tests) {
        if (Date.now() - began > 30000) { rows.push({name: t.name, passed: false, error: 'FIXTURE_DEADLINE'}); break; }
        try { await t.fn(); rows.push({name: t.name, passed: true}); }
        catch (e) { rows.push({name: t.name, passed: false, error: {name: e.name, message: e.message, stack: e.stack}}); }
    }
    const pin = p => crypto.createHash('sha256').update(fs.readFileSync(p)).digest('hex');
    const result = {scope: 'PURE_NEW_CONTROLLER_REJECTION_FIXTURES_ONLY', browser_executed: false,
        original_three_sequences_rerun: false, elapsed_ms: Date.now() - began, node: process.version,
        files: Object.fromEntries(['controller.cjs', 'page_fixture.cjs', 'test_contract.cjs'].map(p => [p, pin(path.join(__dirname, p))])),
        formal_collector_sha256: pin(path.resolve(__dirname, '../heat_minmax_diagnostic/sampler/collector.cjs')),
        total: tests.length, passed: rows.filter(r => r.passed).length, rows};
    result.raw_exit = result.passed === tests.length ? 0 : 1;
    const bytes = Buffer.from(JSON.stringify(result, null, 2));
    if (bytes.length > 8 * 1024 ** 2) throw Error('FIXTURE_OUTPUT_BUDGET');
    fs.writeFileSync(path.join(out, 'RESULT.json'), bytes, {flag: 'wx', mode: 0o600});
    console.log(JSON.stringify({raw_exit: result.raw_exit, passed: result.passed, total: result.total, elapsed_ms: result.elapsed_ms}));
    return result.raw_exit;
}
module.exports = {baseState, raw, native, events, tests};
if (require.main === module) main().then(code => process.exitCode = code, error => {
    console.error(JSON.stringify({error: error.message, stack: error.stack})); process.exitCode = 1;
});
