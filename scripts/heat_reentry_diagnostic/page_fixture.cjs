'use strict';
// This function is serialized into a fresh owned blank page. It installs only
// this two-cell library fixture, never the product or the formal reference.
function installFixture({side}) {
    if (!['left', 'right'].includes(side) || window.__heatReentry) throw Error('FIXTURE_IDENTITY');
    const ec = window.echarts;
    if (ec?.version !== '5.5.0' || ec?.zrender?.version !== '5.5.0') throw Error('BUNDLE_VERSION');
    const outside = document.querySelector('#outside'), host = document.querySelector('#chart');
    if (!outside || !host || host.children.length || window.devicePixelRatio !== 1 ||
        window.innerWidth !== 1500 || window.innerHeight !== 900) throw Error('BLANK_PAGE_GEOMETRY');
    const events = [], clicks = [], errors = [], objects = new WeakMap();
    let nextId = 1, action = 'before-chart', chart, zr, original, active = true, observerStopped = false;
    const oid = value => {
        if (value == null) return null;
        if (typeof value !== 'object' && typeof value !== 'function') throw Error('OBJECT_EXPECTED');
        if (!objects.has(value)) objects.set(value, nextId++);
        return objects.get(value);
    };
    const hover = e => !!(e?.__inHover || e?.hoverState === 2 || e?.currentStates?.includes('emphasis'));
    const data = () => chart.getModel().getSeriesByIndex(2).getData();
    const role = e => !e ? null : e === original?.min ? 'min' : e === original?.max ? 'max' : 'UNKNOWN';
    function element(e) {
        return !e ? null : {oid: oid(e), role: role(e), attached: e.__zr === zr,
            equalsInitialMin: e === original.min, equalsInitialMax: e === original.max,
            equalsCurrentMin: e === data().getItemGraphicEl(0), equalsCurrentMax: e === data().getItemGraphicEl(1),
            hover: hover(e), hoverState: e.hoverState ?? null, inHover: !!e.__inHover,
            currentStates: Array.from(e.currentStates || []), external: !!e.__highByOuter};
    }
    function domTarget(e) {
        if (!e) return null;
        return {oid: oid(e), nodeName: e.nodeName || null, id: e.id || null,
            role: e === outside ? 'outside' : e === host ? 'chart-host' :
                e === document.body ? 'owned-body' : e === document.documentElement ? 'owned-html' :
                e instanceof HTMLCanvasElement && host.contains(e) ? 'chart-canvas' : 'OTHER'};
    }
    function nativeEvent(e) {
        return e ? {oid: oid(e), type: e.type, isTrusted: e.isTrusted === true,
            clientX: e.clientX ?? null, clientY: e.clientY ?? null,
            offsetX: e.offsetX ?? null, offsetY: e.offsetY ?? null,
            button: e.button ?? null, buttons: e.buttons ?? null,
            target: domTarget(e.target), relatedTarget: domTarget(e.relatedTarget)} : null;
    }
    function append(value) {
        if (events.length >= 512) throw Error('EVENT_BUDGET');
        events.push({index: events.length, action, ...value});
    }
    function passive(fn) {
        return e => { if (!active || observerStopped) return; try { fn(e); } catch (error) {
            observerStopped = true;
            const record = {action, message: 'OBSERVER_CAPTURE_FAILED', name: null, stack: null};
            // Hostile getters/toString cannot escape a passive listener. Keep
            // one bounded primitive record and stop observing, never dispatch.
            for (const key of ['message', 'name', 'stack']) try {
                const value = error?.[key]; if (typeof value === 'string') record[key] = value.slice(0, 2048);
            } catch (_) { /* Preserve the primitive fallback; no coercion. */ }
            errors.push(record);
        } };
    }
    const domRoles = {outside: domTarget(outside), 'chart-host': domTarget(host),
        'owned-body': domTarget(document.body), 'owned-html': domTarget(document.documentElement)};
    const domTypes = ['pointerover', 'pointerout', 'pointermove', 'pointerdown', 'pointerup',
        'mouseover', 'mouseout', 'mousemove', 'mousedown', 'mouseup', 'click'];
    const domHandler = passive(e => append({channel: 'dom', type: e.type, native: nativeEvent(e)}));
    domTypes.forEach(type => document.addEventListener(type, domHandler, {capture: true, passive: true}));
    function geometry() {
        const r = host.getBoundingClientRect(), out = outside.getBoundingClientRect();
        if (r.x !== 2 || r.y !== 39 || r.width !== 1316 || r.height !== 848 ||
            !(out.x <= 10 && out.y <= 10 && out.right > 10 && out.bottom > 10)) throw Error('FIXED_GEOMETRY');
        return {x: r.x, y: r.y, width: r.width, height: r.height, dpr: devicePixelRatio};
    }
    function state(findHit = false) {
        if (!chart || chart.isDisposed() || data().getItemGraphicEl(0) !== original.min ||
            data().getItemGraphicEl(1) !== original.max || original.min.__zr !== zr || original.max.__zr !== zr)
            throw Error('TARGET_IDENTITY_CHANGED');
        const sh = chart.getViewOfComponentModel(chart.getModel().getComponent('visualMap'))._shapes;
        if (!sh?.indicator || !sh?.indicatorLabel) throw Error('INDICATOR_INTERFACE');
        const h = zr.handler._hovered, displayList = zr.storage.getDisplayList();
        const hit = findHit ? zr.handler.findHover(1288, 61) : null;
        return {chartOid: oid(chart), zrOid: oid(zr), min: element(original.min), max: element(original.max),
            dom_roles: domRoles,
            statistic: {seriesId: chart.getModel().getSeriesByIndex(2).id, seriesIndex: 2, dataIndex: 1,
                value: Array.from(data().getRawDataItem(1)), row: chart.getOption().yAxis[1].data[0]},
            geometry: geometry(), cache: {oid: oid(h), x: h?.x ?? null, y: h?.y ?? null,
                target: element(h?.target), topTarget: element(h?.topTarget)},
            downTarget: element(zr.handler._downEl), upTarget: element(zr.handler._upEl),
            downPoint: zr.handler._downPoint ? Array.from(zr.handler._downPoint) : null,
            hit: hit ? {target: element(hit.target), topTarget: element(hit.topTarget)} : null,
            hover: displayList.some(hover), indicatorVisible: sh.indicator.invisible !== true || sh.indicatorLabel.invisible !== true,
            staleTarget: !!h?.target, externalHighlight: displayList.some(e => !!e.__highByOuter),
            indicator: {symbolOid: oid(sh.indicator), labelOid: oid(sh.indicatorLabel),
                symbolInvisible: sh.indicator.invisible === true, labelInvisible: sh.indicatorLabel.invisible === true,
                symbolIgnore: !!sh.indicator.ignore, labelIgnore: !!sh.indicatorLabel.ignore,
                text: sh.indicatorLabel.style?.text ?? null},
            displayListCount: displayList.length, hoverLayerThreshold: chart.getModel().get('hoverLayerThreshold') ?? null,
            errors: errors.slice()};
    }
    function option() {
        return {animation: false, tooltip: {show: false},
            grid: [{left: 140, top: 53, width: 1000, height: 16}, {left: 1248, top: 53, width: 48, height: 16}],
            xAxis: [{type: 'category', data: [], show: false},
                {type: 'category', gridIndex: 1, data: ['min', 'avg', 'max'], show: false}],
            yAxis: [{type: 'category', data: ['ramp'], inverse: true, show: false},
                {type: 'category', gridIndex: 1, data: ['ramp'], inverse: true, show: false}],
            visualMap: {type: 'continuous', min: 0, max: 1, dimension: 2, seriesIndex: [0, 2],
                calculable: false, orient: 'horizontal', left: 140, top: 77, padding: 0,
                itemWidth: 12, itemHeight: 130, precision: 4,
                inRange: {color: ['#2166ac', '#f7f7f7', '#fdae61', '#b2182b']}},
            series: ['heat-values', 'heat-missing', 'heat-statistics', 'heat-statistics-missing'].map((id, i) => ({
                id, type: 'heatmap', xAxisIndex: i >= 2 ? 1 : 0, yAxisIndex: i >= 2 ? 1 : 0,
                data: i === 2 ? [[0, 0, 0, 0, -1, 0], [2, 0, 1, 100, -1, 0]] : [], progressive: 0,
                itemStyle: {borderColor: '#e2e8ee', borderWidth: 1},
                emphasis: {itemStyle: {borderColor: '#111', borderWidth: 2}}
            }))};
    }
    function initialize() {
        if (chart || action !== 'before-chart') throw Error('INITIALIZATION_ORDER');
        if (observerStopped || errors.length) throw Error('OBSERVER_FAILED_BEFORE_INITIALIZE');
        geometry(); chart = ec.init(host, null, {renderer: 'canvas', width: 1316, height: 848, devicePixelRatio: 1});
        chart.setOption(option()); zr = chart.getZr();
        original = {min: data().getItemGraphicEl(0), max: data().getItemGraphicEl(1)};
        if (!original.min || !original.max || original.min === original.max) throw Error('TARGETS_MISSING');
        for (const [name, x, index] of [['min', 1256, 0], ['max', 1288, 2]]) {
            const p = chart.convertToPixel({seriesIndex: 2}, [index, 0]);
            const hit = zr.handler.findHover(x, 61);
            if (p[0] !== x || p[1] !== 61 || hit.target !== original[name] || hit.topTarget !== original[name])
                throw Error('FIXED_TARGET:' + name);
        }
        const rect = chart.getModel().getComponent('grid', 1).coordinateSystem.getRect();
        if (rect.x !== 1248 || rect.y !== 53 || rect.width !== 48 || rect.height !== 16) throw Error('GRID_GEOMETRY');
        for (const type of ['mousemove', 'mouseover', 'mouseout', 'globalout', 'mousedown', 'mouseup', 'click'])
            zr.on(type, passive(e => append({channel: 'zrender', type, target: element(e.target),
                native: nativeEvent(e.event), state: state()})));
        chart.on('click', passive(e => {
            const click = {seriesId: e.seriesId, seriesIndex: e.seriesIndex, dataIndex: e.dataIndex,
                value: Array.from(e.value || []), row: chart.getOption().yAxis[1].data[e.value?.[1]],
                target: element(data().getItemGraphicEl(e.dataIndex)), native: nativeEvent(e.event?.event)};
            clicks.push(click); append({channel: 'echarts', type: 'click', ...click});
        }));
        return {side, renderer: 'canvas', versions: {echarts: ec.version, zrender: ec.zrender.version},
            option: option(), state: state(true), nativeInput: 'REAL_DOM_ONLY_NOT_FORMAL_REFERENCE'};
    }
    function composite() {
        geometry();
        const canvases = Array.from(host.querySelectorAll('canvas'));
        if (!canvases.length) throw Error('NO_CANVAS');
        const parent = canvases[0].parentElement;
        const layers = canvases.map((c, index) => {
            const r = c.getBoundingClientRect(), css = getComputedStyle(c), z = css.zIndex === 'auto' ? 0 : Number(css.zIndex);
            if (c.parentElement !== parent || c.width !== 1316 || c.height !== 848 || r.x !== 2 || r.y !== 39 ||
                r.width !== 1316 || r.height !== 848 || css.transform !== 'none' || css.opacity !== '1' ||
                css.mixBlendMode !== 'normal' || css.filter !== 'none' || css.visibility !== 'visible' ||
                css.display === 'none' || !Number.isFinite(z)) throw Error('UNSUPPORTED_CANVAS_LAYER');
            return {oid: oid(c), domIndex: index, zIndex: z, id: c.getAttribute('data-zr-dom-id'),
                width: c.width, height: c.height, x: r.x, y: r.y, cssWidth: r.width, cssHeight: r.height,
                transform: css.transform, opacity: css.opacity, mixBlendMode: css.mixBlendMode, filter: css.filter,
                visibility: css.visibility, display: css.display};
        });
        for (let p = parent; p; p = p.parentElement) {
            const css = getComputedStyle(p);
            if (css.transform !== 'none' || css.opacity !== '1' || css.filter !== 'none' || css.mixBlendMode !== 'normal' ||
                css.visibility !== 'visible' || css.display === 'none') throw Error('UNSUPPORTED_CANVAS_ANCESTOR');
        }
        const order = layers.slice().sort((a, b) => a.zIndex - b.zIndex || a.domIndex - b.domIndex);
        const canvas = document.createElement('canvas'); canvas.width = 1316; canvas.height = 848;
        const context = canvas.getContext('2d');
        if (!context) throw Error('COMPOSITE_CONTEXT');
        order.forEach(l => context.drawImage(canvases[l.domIndex], 0, 0));
        const bytes = context.getImageData(0, 0, 1316, 848).data;
        let binary = '';
        for (let i = 0; i < bytes.length; i += 32768) binary += String.fromCharCode(...bytes.subarray(i, i + 32768));
        return {width: 1316, height: 848, encoding: 'base64-rgba-u8', data: btoa(binary), layers: order};
    }
    const api = {setAction(next) { if (!active || !['before-chart', 'first-entry', 'leave', 'same-max-reentry', 'down', 'up-browser-generates-click'].includes(next))
                throw Error('ACTION'); action = next; },
        observerStatus() { return {stopped: observerStopped, event_count: events.length, errors: errors.slice(), dom_roles: domRoles}; },
        initialize, capture(checkpoint) {
            if (checkpoint !== action || !['first-entry', 'leave', 'same-max-reentry'].includes(checkpoint)) throw Error('CHECKPOINT_ORDER');
            const stateBefore = state(), before = composite(), observed = state(true), after = composite(), stateAfter = state();
            return {schema: 'archvisual.heat-reentry-raw.v1', side, checkpoint, state_before: stateBefore,
                observed, state_after: stateAfter, rgba_before: before, rgba_after: after,
                events: events.slice(), clicks: clicks.slice(), errors: errors.slice()};
        }, snapshot() { return {side, action, state: state(true), events: events.slice(), clicks: clicks.slice(), errors: errors.slice()}; },
        finish() { const record = api.snapshot(); active = false;
            domTypes.forEach(type => document.removeEventListener(type, domHandler, {capture: true}));
            return record; }};
    window.__heatReentry = api;
    return {side, geometry: geometry(), nativeObserversInstalled: true};
}
module.exports = {installFixture};
