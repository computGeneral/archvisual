'use strict';
// Passed to an already-owned Playwright page; this module never opens a browser.
function observePage({op, arg, ramp}) {
    const host = document.querySelector('.heat-host[data-panel="1"] .heat-canvas');
    if (!host || !window.pixelReference) throw Error('PREPARED_STATISTICS_REFERENCE_REQUIRED');
    const charts = [heatTestChart(host), pixelReference.chart];
    const doms = [host.querySelector('.heat-axes'), pixelReference.dom];
    const frame = heatTestFrame(host), record = heatTestRecord(host);
    const passive = window.__heatMinmaxPassiveObservation;
    if (!passive) throw Error('PASSIVE_OBSERVER_REQUIRED');
    if (!frame || devicePixelRatio !== 1 || frame.bandHeight !== 16 || frame.normal !== true ||
        frame.firstRow !== 0 || frame.rows[0].name !== 'ramp') throw Error('CONFIGURATION');
    const shapes = c => c.getViewOfComponentModel(c.getModel().getComponent('visualMap'))._shapes;
    const hover = e => !!(e.__inHover || e.hoverState === 2 || (e.currentStates || []).includes('emphasis'));
    function shape(el) {
        if (!el) return null;
        const b = el.getBoundingRect().clone(); b.applyTransform(el.getComputedTransform());
        return {id: el.id, invisible: !!el.invisible, ignore: !!el.ignore, text: el.style?.text ?? null,
            rect: {x: b.x, y: b.y, width: b.width, height: b.height}};
    }
    function indicator(c) { const s = shapes(c); return {symbol: shape(s.indicator), label: shape(s.indicatorLabel)}; }
    function neutral(c) {
        const sh = shapes(c);
        if (!sh.indicator || !sh.indicatorLabel) throw Error('INDICATOR_OBSERVATION_MISSING');
        return {hover: c.getZr().storage.getDisplayList().some(hover),
            indicatorVisible: sh.indicator.invisible !== true || sh.indicatorLabel.invisible !== true,
            staleTarget: !!c.getZr().handler._hovered?.target, indicator: indicator(c)};
    }
    function target(c, t) {
        const values = c.getOption().series[2].data;
        const indices = values.map((v, i) => v[0] === t.statisticIndex && v[1] === 0 ? i : -1).filter(i => i >= 0);
        if (indices.length !== 1) throw Error('UNIQUE_STAT_TARGET');
        const index = indices[0], el = c.getModel().getSeriesByIndex(2).getData().getItemGraphicEl(index);
        if (!el) throw Error('TARGET_ELEMENT');
        return {el, value: values[index], point: c.convertToPixel({seriesIndex: 2}, [t.statisticIndex, 0])};
    }
    const dispatch = (c, p) => {
        const z = c.getZr();
        z.handler.dispatch('mousemove', {type: 'mousemove', zrX: p[0], zrY: p[1], zrByTouch: false,
            button: 0, buttons: 0, which: 0, preventDefault() {}, stopPropagation() {}});
        z.flush();
    };
    if (op === 'config') {
        if (!record?.reference?.renderer) throw Error('EXISTING_NO_CACHE_REFERENCE_REQUIRED');
        if (!Array.isArray(ramp) || ramp.length !== 10000 || !window.pixelExpected ||
            pixelExpected.ramp?.length !== ramp.length || frame.rows[0].values.length !== ramp.length ||
            !ramp.every((v, i) => v === pixelExpected.ramp[i] && v === frame.rows[0].values[i])) throw Error('PAGE_RAMP_INPUT');
        for (const c of charts) {
            const o = c.getOption(), vm = o.visualMap[0];
            if (o.series[0].data.length || o.series[1].data.length || o.yAxis[1].data[0] !== 'ramp' ||
                vm.precision !== 4 || vm.min !== 0 || vm.max !== 1 || vm.dimension !== 2) throw Error('STATISTICS_REFERENCE_CONFIGURATION');
        }
        return {kind: 'configuration', dpr: 1, rowHeight: 16, normal: true, row: 'ramp', sampleCount: ramp.length};
    }
    if (op === 'neutral') {
        const observation = {kind: 'neutral', errors: [], time: performance.now()};
        for (const [i, side] of ['actual', 'reference'].entries()) {
            try { observation[side] = neutral(charts[i]); }
            catch (e) { observation[side] = null; observation.errors.push({stage: 'neutral', side, name: e.name, message: e.message, stack: e.stack}); }
        }
        try {
            observation.passive = passive.snapshot('neutral');
            if (observation.passive.error) observation.errors.push({stage: 'passive', error: observation.passive.error});
        } catch (e) { observation.errors.push({stage: 'passive', name: e.name, message: e.message, stack: e.stack}); }
        return observation;
    }
    if (op === 'leave') {
        passive.checkpoint('after-actual-leave-before-reference');
        dispatch(charts[1], [-100, -100]);
        passive.checkpoint('after-reference-leave');
        return true;
    }
    if (op === 'point') { const t = target(charts[0], arg.target), b = host.getBoundingClientRect(); return {x: b.x + t.point[0], y: b.y + t.point[1]}; }
    if (op === 'enter') {
        const c = charts[1], t = target(c, arg.target);
        if (t.el.__highByOuter || c.getZr().handler.findHover(...t.point).target !== t.el) throw Error('REFERENCE_HIT');
        dispatch(c, t.point); return true;
    }
    if (op !== 'raw') throw Error('UNKNOWN_OPERATION');
    const errors = [];
    function attempt(stage, side, fn) {
        try { return fn(); } catch (e) { errors.push({stage, side, name: e.name, message: e.message, stack: e.stack}); return null; }
    }
    charts.forEach((c, i) => attempt('flush', i, () => c.getZr().flush()));
    const sizes = charts.map(c => [c.getWidth(), c.getHeight()]);
    function pixels(side) {
        const [w, h] = sizes[side];
        if (!Number.isSafeInteger(w) || !Number.isSafeInteger(h) || w <= 0 || h <= 0 || w * h > 1115968) throw Error('PIXEL_SIZE');
        const layers = Array.from(doms[side].querySelectorAll('canvas'));
        if (!layers.length || layers.some(l => l.width !== w || l.height !== h)) throw Error('CANVAS_LAYERS');
        const c = document.createElement('canvas'); c.width = w; c.height = h;
        const x = c.getContext('2d', {willReadFrequently: true});
        for (const l of layers) x.drawImage(l, 0, 0);
        const bytes = x.getImageData(0, 0, w, h).data;
        let str = ''; for (let i = 0; i < bytes.length; i += 8192) str += String.fromCharCode(...bytes.subarray(i, i + 8192));
        return btoa(str);
    }
    // Freeze both original composites before querying indicator/target details.
    const before = [0, 1].map(i => attempt('rgba-before', i, () => pixels(i)));
    const scenes = charts.map((c, side) => attempt('scene', side, () => {
        const t = target(c, arg.target), p = arg.previous ? target(c, arg.previous) : null;
        return {value: t.value, point: t.point, uniqueTarget: true, hit: c.getZr().handler.findHover(...t.point).target === t.el,
            eventTargetHit: c.getZr().handler._hovered?.target === t.el, targetHovered: hover(t.el),
            external: !!t.el.__highByOuter, indicator: indicator(c),
            previousTarget: p ? {value: p.value, hover: hover(p.el), external: !!p.el.__highByOuter} : null,
            layers: Array.from(doms[side].querySelectorAll('canvas')).map(l => ({width: l.width, height: l.height, id: l.getAttribute('data-zr-dom-id')})),
            currentState: neutral(c)};
    }));
    const passiveObservation = attempt('passive', null, () => passive.snapshot('raw:' + arg.target.statistic));
    if (passiveObservation?.error) errors.push({stage: 'passive', error: passiveObservation.error});
    const after = [0, 1].map(i => attempt('rgba-after', i, () => pixels(i)));
    const cache = attempt('reference-cache', null, () => record.reference.renderer.bitmapStats());
    return {kind: 'raw', scope: 'whole-statistics-chart-canvas', target: arg.target, previousTarget: arg.previous,
        sizes, pixels: {before, after}, scenes, cache, errors, passive: passiveObservation, time: performance.now()};
}
module.exports = {observePage};
