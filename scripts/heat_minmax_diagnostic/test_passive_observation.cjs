'use strict';
// Isolated fake DOM/Eventful/page fixtures. No Playwright, product imports,
// browser, network, real timer waits, backend or native compilation.
const assert = require('node:assert/strict'), vm = require('node:vm');
const fs = require('node:fs/promises'), path = require('node:path');
const {installPassiveObservation} = require('./sampler/passive_observation.cjs');
const {observePage} = require('./sampler/page_observation.cjs');
const {collect, assertNeutral} = require('./sampler/collector.cjs');
const support = require('./sampler/support.cjs');
const results = [];
async function test(name, fn) {
    try { await fn(); results.push({name, status: 'PASS'}); }
    catch (e) { results.push({name, status: 'FAIL', error: {message: e.message, stack: e.stack}}); }
}
class Emitter {
    constructor() { this.listeners = new Map(); }
    on(type, fn) { const a = this.listeners.get(type) || []; a.push(fn); this.listeners.set(type, a); }
    off(type, fn) { assert.equal(typeof fn, 'function'); this.listeners.set(type, (this.listeners.get(type) || []).filter(f => f !== fn)); }
    emit(type, event) { for (const fn of this.listeners.get(type) || []) fn.call(this, event); }
    count() { return [...this.listeners.values()].reduce((n, a) => n + a.length, 0); }
}
class Dom extends Emitter {
    constructor(id) { super(); this.nodeName = 'DIV'; this.id = id; }
    addEventListener(type, fn, options) { assert.equal(options.capture, true); assert.equal(options.passive, true); this.on(type, fn); }
    removeEventListener(type, fn, options) { assert.equal(options.capture, true); this.off(type, fn); }
    getBoundingClientRect() { return {x: 100, y: 100, width: 8, height: 8}; }
    querySelectorAll() { return [{width: 8, height: 8, getAttribute() {return 'zr_0';}}]; }
}
function fixture() {
    const actions = [], doms = [new Dom('actual'), new Dom('reference')];
    const host = {querySelector() {return doms[0];}, getBoundingClientRect() {return doms[0].getBoundingClientRect();}};
    function chart(side) {
        const zr = new Emitter(), proxy = new Emitter();
        const elements = [0, 2].map(x => ({id: 'stat-' + x, type: 'rect', __zr: zr, hoverState: 0,
            __inHover: false, invisible: false, ignore: false, currentStates: []}));
        const values = [[0, 0, 0, 0, -1, 0], [2, 0, 1, 100, -1, 0]];
        function shape(id) {return {id, invisible: true, ignore: false, style: {text: ''}, getComputedTransform() {return [];},
            getBoundingRect() {return {clone() {return {x: 1, y: 1, width: 1, height: 1, applyTransform() {}};}};}};}
        const shapes = {indicator: shape('symbol-' + side), indicatorLabel: shape('label-' + side)};
        function hide() {elements.forEach(e => {e.hoverState = 0;}); shapes.indicator.invisible = shapes.indicatorLabel.invisible = true;}
        function move(x, y, event) {
            hide(); const i = y === 1 ? [1, 3].indexOf(x) : -1;
            const target = elements[i]; zr.handler._hovered = {x, y, target, topTarget: target};
            if (target) {
                target.hoverState = 2; shapes.indicator.invisible = shapes.indicatorLabel.invisible = false;
                shapes.indicatorLabel.style.text = i ? '1.0000' : '0.0000';
            }
            zr.emit('mousemove', {type: 'mousemove', target, event});
        }
        const handler = {_hovered: {x: 0, y: 0}, proxy,
            findHover(x, y) {return {target: elements[y === 1 ? [1, 3].indexOf(x) : -1]};},
            dispatch(type, e) {actions.push(['reference-dispatch', type, e.zrX, e.zrY]); move(e.zrX, e.zrY, e);}};
        zr.handler = handler; zr.flush = () => {actions.push(['flush', side]);};
        zr.storage = {getDisplayList() {return elements;}};
        proxy.on('mousemove', e => move(e.zrX, e.zrY, e));
        proxy.on('mouseout', e => {hide(); zr.emit('mouseout', {target: handler._hovered.target, event: e}); zr.emit('globalout', {event: e});});
        return {zr, proxy, elements, shapes, getZr() {return zr;}, getWidth() {return 8;}, getHeight() {return 8;},
            getOption() {return {series: [{data: []}, {data: []}, {data: values}], yAxis: [{}, {data: ['ramp']}],
                visualMap: [{precision: 4, min: 0, max: 1, dimension: 2}]};},
            getModel() {return {getComponent() {return {};}, getSeriesByIndex() {return {getData() {return {getItemGraphicEl(i) {return elements[i];}};}};}};},
            getViewOfComponentModel() {return {_shapes: shapes};}, convertToPixel(_s, point) {return [point[0] + 1, 1];}};
    }
    const charts = [chart(0), chart(1)], ramp = Array.from({length: 10000}, (_, i) => i % 101);
    let currentChart = charts[0], time = 0, reads = 0;
    const context = vm.createContext({console, TextEncoder, Uint8ClampedArray,
        btoa: s => Buffer.from(s, 'binary').toString('base64'), devicePixelRatio: 1,
        performance: {now: () => ++time}, heatTestChart: () => currentChart,
        heatTestFrame: () => ({bandHeight: 16, normal: true, firstRow: 0, rows: [{name: 'ramp', values: ramp}]}),
        heatTestRecord: () => ({reference: {renderer: {bitmapStats: () => ({cacheBytes: 0, reuse: 0})}}}),
        document: {querySelector: () => host, elementFromPoint: () => doms[0], createElement() {return {getContext() {return {
            drawImage() {}, getImageData() {reads++; return {data: new Uint8ClampedArray(8 * 8 * 4)};}};}};}}});
    context.window = context; context.pixelReference = {chart: charts[1], dom: doms[1]}; context.pixelExpected = {ramp};
    const evaluate = (fn, arg) => {context.__arg = arg; return vm.runInContext('(' + fn.toString() + ')(__arg)', context);};
    const plain = value => JSON.parse(JSON.stringify(value));
    return {charts, doms, context, actions, ramp, evaluate, plain, reads: () => reads,
        replaceChart: c => {currentChart = c;}, install: () => plain(evaluate(installPassiveObservation)),
        observer: () => context.__heatMinmaxPassiveObservation,
        neutral: () => plain(evaluate(observePage, {op: 'neutral', arg: {}})),
        page: {async evaluate(fn, arg) {actions.push(['evaluate', fn.name, arg?.op || 'install']); return plain(evaluate(fn, arg));},
            mouse: {async move(x, y) {
                actions.push(['mouse', x, y]); const event = {clientX: x, clientY: y, zrX: x - 100, zrY: y - 100,
                    isTrusted: true, target: doms[0], relatedTarget: null, pointerType: 'mouse'};
                const type = x === 10 && y === 10 ? 'mouseout' : 'mousemove';
                doms[0].emit(type, event); charts[0].proxy.emit(type, event);
            }}, async waitForTimeout(ms) {actions.push(['wait', ms]);}}};
}
async function main() {
    const output = process.argv[2];
    if (!output || !path.isAbsolute(output)) throw Error('EXPLICIT_ABSOLUTE_NEW_OUTPUT_REQUIRED');
    await fs.mkdir(output, {mode: 0o700});
    await test('self-contained serialized install; no business dispatch/flush', () => {
        const f = fixture(); assert.equal(f.install().installed, true); assert.deepEqual(f.actions, []);
        assert.equal(f.observer().snapshot('initial').error, null);
    });
    await test('duplicate installation rejects without adding callbacks', () => {
        const f = fixture(); f.install(); const count = f.charts[0].zr.count();
        assert.throws(() => f.install(), /PASSIVE_ALREADY_INSTALLED/); assert.equal(f.charts[0].zr.count(), count);
    });
    await test('realistic leave cache remains strict FAIL despite hidden indicator', async () => {
        const f = fixture(); f.install(); await f.page.mouse.move(103, 101); await f.page.mouse.move(10, 10);
        const n = f.neutral(); assert.equal(n.actual.hover, false); assert.equal(n.actual.indicatorVisible, false);
        assert.equal(n.actual.staleTarget, true); assert.throws(() => assertNeutral(n), /NEUTRAL_UNVERIFIED:actual/);
        assert.equal(n.passive.state.sides[0].cache.target.equalsInitial[1], true);
    });
    await test('same graphic ID, different object and series replacement stay distinct', () => {
        const f = fixture(); f.install(); const old = f.charts[0].elements[1];
        f.charts[0].zr.handler._hovered = {target: old}; f.charts[0].elements[1] = {...old};
        const s = f.plain(f.observer().snapshot('replacement')).state.sides[0];
        assert.equal(s.cache.target.elementId, s.current[1].elementId); assert.notEqual(s.cache.target.object, s.current[1].object);
        assert.deepEqual(s.cache.target.equalsInitial, [false, true]); assert.deepEqual(s.cache.target.equalsCurrent, [false, false]);
    });
    await test('detached max remains a cached target and is not silently cleared', () => {
        const f = fixture(); f.install(); const t = f.charts[0].elements[1]; delete t.__zr;
        f.charts[0].zr.handler._hovered = {target: t}; const n = f.neutral();
        assert.equal(n.passive.state.sides[0].cache.target.attachment, 'no-zrender');
        assert.throws(() => assertNeutral(n), /NEUTRAL_UNVERIFIED:actual/);
    });
    await test('other object/other renderer is recorded, not equated to max', () => {
        const f = fixture(); f.install(); f.charts[0].zr.handler._hovered = {target: {id: 'stat-2', __zr: {}}};
        const t = f.plain(f.observer().snapshot('other')).state.sides[0].cache.target;
        assert.equal(t.attachment, 'other-zrender'); assert.deepEqual(t.equalsInitial, [false, false]);
    });
    await test('listener read exception stays sticky and does not interrupt business callback', () => {
        const f = fixture(); f.install(); let called = 0;
        f.charts[0].zr.on('mouseout', () => {called++;});
        const e = {get event() {throw Error('fixture-read-denied');}};
        assert.doesNotThrow(() => f.charts[0].zr.emit('mouseout', e)); assert.equal(called, 1);
        const a = f.observer().snapshot('first'); f.charts[0].zr.emit('mouseout', {});
        const b = f.observer().snapshot('second'); assert.equal(b.error.message, 'fixture-read-denied');
        assert.equal(b.error.sequence, a.error.sequence); assert.equal(b.status, 'REFUSED');
        assert.throws(() => assertNeutral(f.neutral()), /NEUTRAL_CAPTURE_ERROR/);
    });
    await test('original business exception still propagates unchanged', () => {
        const f = fixture(); const error = Error('business'); f.charts[0].zr.on('mouseover', () => {throw error;}); f.install();
        assert.throws(() => f.charts[0].zr.emit('mouseover', {}), e => e === error);
    });
    await test('throwing error getters/coercion cannot escape listener error reporting', () => {
        for (const kind of ['getters', 'coercion']) {
            const f = fixture(); f.install(); let continued = 0, coerced = 0;
            const thrown = kind === 'getters' ? new Proxy({}, {get() {throw Error('error-getter');}}) :
                {name: 'BadValue', message: {toString() {coerced++; throw Error('coercion');}}};
            f.charts[0].zr.on('mouseout', () => {continued++;});
            assert.doesNotThrow(() => f.charts[0].zr.emit('mouseout', {get event() {throw thrown;}}));
            assert.equal(continued, 1); assert.equal(coerced, 0);
            const s = f.observer().snapshot('uninspectable'); assert.equal(s.status, 'REFUSED');
            assert(s.error.extractionRefused.length > 0); assert.throws(() => assertNeutral(f.neutral()), /NEUTRAL_CAPTURE_ERROR/);
        }
    });
    await test('event byte/count cap refuses without rolling over prior events', () => {
        const f = fixture(); f.install(); const e = {target: f.doms[0]};
        for (let i = 0; i < 500; i++) f.doms[0].emit('mousemove', e);
        const a = f.plain(f.observer().snapshot('cap'));
        assert.equal(a.error.message, 'PASSIVE_TRACE_LIMIT'); assert.equal(a.records[0].sequence, 1);
        assert(a.recordCount <= a.limits.records); assert(a.traceBytes <= a.limits.traceBytes);
        f.doms[0].emit('mousemove', e); assert.deepEqual(f.plain(f.observer().snapshot('cap2')).records, a.records);
        assert(Buffer.byteLength(JSON.stringify(a)) <= a.limits.payloadBytes);
    });
    await test('oversized field refuses instead of truncating target identity', () => {
        const f = fixture(); f.install(); f.charts[0].elements[1].id = 'x'.repeat(97);
        const s = f.observer().snapshot('id'); assert.equal(s.status, 'REFUSED'); assert.equal(s.error.message, 'PASSIVE_STRING_LIMIT');
    });
    await test('escaped state over budget preserves complete prior trace and first refusal', () => {
        const f = fixture(); f.install(); f.doms[0].emit('mousemove', {});
        const prior = f.plain(f.observer().snapshot('prior'));
        f.charts[0].zr.emit('mouseout', {get event() {throw Error('first-refusal');}});
        for (const c of f.charts) {
            for (const el of c.elements) {el.id = '\0'.repeat(96); el.type = '\0'.repeat(96);}
            c.zr.handler._hovered = {target: c.elements[0], topTarget: c.elements[1]};
        }
        const s = f.plain(f.observer().snapshot('large-state'));
        assert.equal(s.error.message, 'first-refusal'); assert.equal(s.status, 'REFUSED');
        assert.equal(s.state, null); assert.equal(s.stateRejection.reason, 'PASSIVE_STATE_LIMIT');
        assert.deepEqual(s.records, prior.records); assert(Buffer.byteLength(JSON.stringify(s)) <= s.limits.payloadBytes);
    });
    await test('missing target is captured as refusal, not absent cache success', () => {
        const f = fixture(); f.install(); f.charts[0].elements[1] = null;
        assert.equal(f.observer().snapshot('missing').error.message, 'PASSIVE_TARGET_MISSING');
    });
    await test('chart and handler replacements are rejected', () => {
        for (const kind of ['chart', 'handler']) {
            const f = fixture(); f.install();
            if (kind === 'chart') f.replaceChart({}); else f.charts[0].zr.handler = {...f.charts[0].zr.handler};
            assert.match(f.observer().snapshot('changed').error.message, /PASSIVE_.*IDENTITY_CHANGED/);
        }
    });
    await test('installation refusal removes only its own listeners', () => {
        const f = fixture(), original = f.charts[0].proxy.count(); f.charts[1].proxy.on = null;
        const receipt = f.install(); assert.equal(receipt.installed, false); assert.equal(receipt.error.stage, 'install');
        assert.equal(f.charts[0].proxy.count(), original); assert.equal(f.doms[0].count(), 0);
    });
    await test('dispose leaves business listeners and forbids valid later snapshot', () => {
        const f = fixture(), original = f.charts[0].proxy.count(); f.install(); f.observer().dispose();
        assert.equal(f.charts[0].proxy.count(), original); assert.equal(f.doms[0].count(), 0);
        assert.equal(f.observer().snapshot('stopped').error.message, 'PASSIVE_OBSERVER_STOPPED');
    });
    await test('leave checkpoints retain old action and final snapshot semantics', async () => {
        const f = fixture(); f.install(); await f.page.mouse.move(103, 101);
        f.evaluate(observePage, {op: 'enter', arg: {target: {statisticIndex: 2}}});
        await f.page.mouse.move(10, 10); f.evaluate(observePage, {op: 'leave', arg: {}});
        const n = f.neutral(), checkpoints = n.passive.records.filter(e => e.source === 'checkpoint');
        assert.deepEqual(checkpoints.map(e => e.label), ['after-actual-leave-before-reference', 'after-reference-leave']);
        assert(checkpoints[0].state.sides[0].cache.target); assert(checkpoints[0].state.sides[1].cache.target);
        assert.equal(checkpoints[1].state.sides[1].cache.target, null); assert.equal(n.actual.staleTarget, true);
        assert.deepEqual(f.actions.filter(a => a[0] === 'reference-dispatch'), [
            ['reference-dispatch', 'mousemove', 3, 1], ['reference-dispatch', 'mousemove', -100, -100]]);
    });
    async function createSampler(f, destination, clock) {
        const fixtureInput = Buffer.from(JSON.stringify({fixtureOnly: true, definition: '10000 values of index % 101'}));
        const fixturePath = destination + '.fixture-input.json';
        await fs.writeFile(fixturePath, fixtureInput, {flag: 'wx'});
        const mockedSupport = {...support, verifyInputs: async () => ({ramp: f.ramp,
            provenance: {path: fixturePath, sha256: support.hash(fixtureInput)}}),
            budget: deadline => support.budget(deadline, () => clock.value)};
        const filename = path.join(__dirname, 'sampler/existing_page_sampler.cjs');
        const source = await fs.readFile(filename, 'utf8'); const module = {exports: {}};
        const requireFixture = name => name === './support.cjs' ? mockedSupport :
            name === './page_observation.cjs' ? {observePage} :
                name === './passive_observation.cjs' ? {installPassiveObservation} : (() => {throw Error('UNEXPECTED_IMPORT');})();
        // Keep Node sampler/collector in one realm, as in the real controller.
        // Only the serialized page functions cross the fake browser VM boundary.
        new Function('require', 'module', source)(requireFixture, module);
        await fs.mkdir(destination);
        return module.exports.create(f.page, {output: destination, deadlineEpochMs: clock.deadline, maxEvidenceBytes: 1024 * 1024});
    }
    await test('sampler/collector persists new observations before unchanged original neutral failure', async () => {
        const f = fixture(), dir = path.join(output, 'collector-rejection'), now = Date.now();
        const {sampler, sink} = await createSampler(f, dir, {value: now, deadline: now + 10000});
        await assert.rejects(() => collect(sampler, {deadlineEpochMs: now + 10000, sink}), /NEUTRAL_UNVERIFIED:actual/);
        const journal = sampler.failureContext().journal; assert.equal(journal.length, 10);
        const artifacts = await Promise.all(journal.map(e => fs.readFile(e.ref.path).then(b => {
            assert.equal(support.hash(b), e.ref.sha256); return JSON.parse(b);
        })));
        assert.equal(artifacts[0].passiveInstallation.installed, true);
        for (const i of [1, 2, 5, 8]) assert.equal(artifacts[i].passive.schema, 'heat-minmax-passive.v1');
        assert.equal(artifacts[9].stage, 'max-leave-neutral'); assert.equal(artifacts[9].observation.actual.staleTarget, true);
        assert.deepEqual(f.actions.filter(a => a[0] === 'mouse'), [['mouse', 10, 10], ['mouse', 101, 101], ['mouse', 103, 101], ['mouse', 10, 10]]);
        assert.deepEqual(f.actions.filter(a => a[0] === 'wait'), Array(4).fill(['wait', 50]));
        assert.equal(f.reads(), 8); // Two samples × unchanged four RGBA reads; no neutral pixel read.
        assert.equal(artifacts[8].passive.error, null); assert(artifacts[8].passive.records.some(e => e.source === 'zrender-proxy-listener'));
    });
    await test('expired sampling deadline starts no install evaluate or extra action', async () => {
        const f = fixture(), now = Date.now(), clock = {value: now, deadline: now + 1000};
        const {sampler} = await createSampler(f, path.join(output, 'expired-install'), clock);
        clock.value = clock.deadline;
        await assert.rejects(() => sampler.assertConfiguration(), /DEADLINE_NO_NEW_ACTION/);
        assert.deepEqual(f.actions, []);
    });
    await test('synthetic empty-cache path keeps original 13-artifact success order', async () => {
        const f = fixture(), now = Date.now();
        // A deliberately different mock event outcome, not a claim about actual
        // ZRender mouseout. Exercise artifact compatibility without relaxing it.
        f.charts[0].proxy.on('mouseout', () => {f.charts[0].zr.handler._hovered = {x: -1, y: -1};});
        const {sampler, sink} = await createSampler(f, path.join(output, 'synthetic-success'), {value: now, deadline: now + 10000});
        const result = await collect(sampler, {deadlineEpochMs: now + 10000, sink});
        assert.equal(result.status, 'ISOLATED_MIN_MAX_OBSERVATIONS_ONLY');
        assert.deepEqual(sampler.failureContext().journal.map(e => e.kind), ['configuration', 'neutral', 'raw', 'observation-record', 'verdict',
            'raw', 'observation-record', 'verdict', 'neutral', 'raw', 'observation-record', 'verdict', 'neutral']);
        assert.equal(f.reads(), 12); assert.equal(result.finalNeutral.actual.staleTarget, false);
    });
    assert(!Object.keys(require.cache).some(p => /playwright|dataviewer|heat_test_support/.test(p)));
    const report = {status: results.every(r => r.status === 'PASS') ? 'PASS' : 'FAIL', tests: results.length, results,
        scope: 'Pure mock page/DOM/Eventful and diagnostic collector wiring only. No real event delivery, pixels, browser or product validation.'};
    await fs.writeFile(path.join(output, 'RESULT.json'), JSON.stringify(report, null, 2) + '\n', {flag: 'wx'});
    console.log(JSON.stringify(report)); if (report.status !== 'PASS') process.exitCode = 1;
}
main().catch(e => {console.error(e); process.exitCode = 1;});
