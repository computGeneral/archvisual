'use strict';
// Serialized into an already-owned page. No imports, browser creation, event
// dispatch, handler wrapping, drawing, cache writes, timers or product setters.
function installPassiveObservation() {
    const key = '__heatMinmaxPassiveObservation';
    if (Object.prototype.hasOwnProperty.call(window, key)) throw Error('PASSIVE_ALREADY_INSTALLED');
    // Leave 16KiB of the 64KiB payload for separators, envelope and first error.
    const MAX_RECORDS = 256, MAX_TRACE_BYTES = 40 * 1024, MAX_STATE_BYTES = 8 * 1024, MAX_PAYLOAD_BYTES = 64 * 1024;
    const host = document.querySelector('.heat-host[data-panel="1"] .heat-canvas');
    if (!host || !window.pixelReference) throw Error('PASSIVE_PREPARED_PAGE_REQUIRED');
    const charts = [heatTestChart(host), window.pixelReference.chart];
    const doms = [host.querySelector('.heat-axes'), window.pixelReference.dom];
    const zrs = charts.map(c => c.getZr()), handlers = zrs.map(z => z.handler), proxies = handlers.map(h => h.proxy);
    const ids = new WeakMap(), records = [], removers = [], encoder = new TextEncoder();
    let nextId = 0, sequence = 0, traceBytes = 0, failure = null, stopped = false;
    const size = value => encoder.encode(JSON.stringify(value)).length;
    const finite = n => Number.isFinite(n) ? n : null;
    function text(value, limit = 96) {
        if (value == null) return null;
        if (!['string', 'number', 'boolean'].includes(typeof value)) throw Error('PASSIVE_SCALAR_TYPE');
        const s = String(value);
        if (s.length > limit) throw Error('PASSIVE_STRING_LIMIT');
        return s;
    }
    function oid(value) {
        if (value == null) return null;
        if (!['object', 'function'].includes(typeof value)) throw Error('PASSIVE_OBJECT_TYPE');
        if (!ids.has(value)) {
            if (nextId >= 1024) throw Error('PASSIVE_IDENTITY_LIMIT');
            ids.set(value, ++nextId);
        }
        return ids.get(value);
    }
    function fail(stage, error) {
        if (failure) return;
        // Listener errors must never escape into ECharts Eventful.trigger.
        // Keep the first refusal sticky; later snapshots cannot turn it into PASS.
        failure = {stage, sequence, name: 'UninspectableThrownValue', message: 'Error details unavailable',
            stack: null, thrownType: typeof error, errorTextTruncated: false, extractionRefused: []};
        // No coercion of thrown objects. Even message/name/stack getters may
        // themselves throw; fixed fallback facts must survive without propagation.
        for (const [field, limit] of [['name', 96], ['message', 256], ['stack', 512]]) {
            try {
                const value = field === 'message' && typeof error === 'string' ? error : error?.[field];
                if (value == null) continue;
                if (!['string', 'number', 'boolean'].includes(typeof value)) {
                    failure.extractionRefused.push(field + ':nonprimitive'); continue;
                }
                const s = String(value);
                failure[field] = s.slice(0, limit);
                failure.errorTextTruncated ||= s.length > limit;
            } catch (_) { failure.extractionRefused.push(field + ':getter-threw'); }
        }
    }
    function safe(stage, fn) {
        try { return fn(); } catch (error) { fail(stage, error); return null; }
    }
    function targets(c) {
        const values = c.getOption().series[2].data;
        if (!Array.isArray(values) || values.length > 1024) throw Error('PASSIVE_SERIES_SIZE');
        return [0, 2].map(x => {
            const indices = values.map((v, i) => v[0] === x && v[1] === 0 ? i : -1).filter(i => i >= 0);
            if (indices.length !== 1) throw Error('PASSIVE_UNIQUE_TARGET');
            const el = c.getModel().getSeriesByIndex(2).getData().getItemGraphicEl(indices[0]);
            if (!el) throw Error('PASSIVE_TARGET_MISSING');
            return el;
        });
    }
    const initial = charts.map(targets);
    initial.forEach(pair => pair.forEach(oid));
    function domIdentity(node) {
        return node == null ? null : {object: oid(node), nodeName: text(node.nodeName), id: text(node.id)};
    }
    function element(el, side, current) {
        if (!el) return null;
        const attached = el.__zr;
        return {object: oid(el), elementId: text(el.id), type: text(el.type),
            zrObject: oid(attached), attachment: attached === zrs[side] ? 'original-zrender' :
                attached == null ? 'no-zrender' : 'other-zrender',
            equalsInitial: initial[side].map(t => t === el), equalsCurrent: current.map(t => t === el),
            hoverState: finite(el.hoverState), inHover: el.__inHover === true,
            invisible: typeof el.invisible === 'boolean' ? el.invisible : null,
            ignore: typeof el.ignore === 'boolean' ? el.ignore : null};
    }
    function state() {
        if (heatTestChart(host) !== charts[0] || window.pixelReference.chart !== charts[1] ||
            host.querySelector('.heat-axes') !== doms[0] || window.pixelReference.dom !== doms[1])
            throw Error('PASSIVE_PAGE_IDENTITY_CHANGED');
        const sides = charts.map((chart, i) => {
            const zr = chart.getZr(), handler = zr.handler;
            if (zr !== zrs[i] || handler !== handlers[i] || handler.proxy !== proxies[i]) throw Error('PASSIVE_HANDLER_IDENTITY_CHANGED');
            const current = targets(chart), cache = handler._hovered, b = doms[i].getBoundingClientRect();
            return {chart: oid(chart), zr: oid(zr), handler: oid(handler), proxy: oid(handler.proxy),
                initial: initial[i].map(oid), current: current.map(t => element(t, i, current)),
                cache: cache ? {object: oid(cache), x: finite(cache.x), y: finite(cache.y),
                    target: element(cache.target, i, current), topTarget: element(cache.topTarget, i, current)} : null,
                pointerCapturing: typeof handler.proxy.__pointerCapturing === 'boolean' ? handler.proxy.__pointerCapturing : null,
                bounds: {x: finite(b.x), y: finite(b.y), width: finite(b.width), height: finite(b.height)}};
        });
        return {sides, leavePoint: {x: 10, y: 10, domHit: domIdentity(document.elementFromPoint(10, 10))}};
    }
    function append(record) {
        if (stopped || failure) return;
        const bytes = size(record);
        if (records.length >= MAX_RECORDS || traceBytes + bytes > MAX_TRACE_BYTES)
            throw Error('PASSIVE_TRACE_LIMIT');
        records.push(record); traceBytes += bytes;
    }
    function listen(source, side, type) {
        return function(event) {
            if (stopped || failure) return;
            safe(source + ':' + side + ':' + type, () => {
                const native = event?.event || event, cache = zrs[side].handler._hovered;
                append({sequence: ++sequence, source, side, type, time: performance.now(),
                    eventObject: oid(native), eventTime: finite(native?.timeStamp),
                    clientX: finite(native?.clientX), clientY: finite(native?.clientY),
                    zrX: finite(native?.zrX), zrY: finite(native?.zrY),
                    trusted: typeof native?.isTrusted === 'boolean' ? native.isTrusted : null,
                    pointerType: text(native?.pointerType), zrEventControl: text(native?.zrEventControl),
                    eventTarget: oid(event?.target), relatedTarget: domIdentity(native?.relatedTarget || native?.toElement),
                    cache: cache ? {object: oid(cache), x: finite(cache.x), y: finite(cache.y),
                        target: oid(cache.target), topTarget: oid(cache.topTarget)} : null,
                    pointerCapturing: typeof proxies[side].__pointerCapturing === 'boolean' ? proxies[side].__pointerCapturing : null});
            });
        };
    }
    function checkpoint(label) {
        if (stopped || failure) return;
        safe('checkpoint:' + label, () => {
            const current = state();
            if (size(current) > MAX_STATE_BYTES) throw Error('PASSIVE_STATE_LIMIT');
            append({sequence: ++sequence, source: 'checkpoint', label: text(label), time: performance.now(), state: current});
        });
    }
    function snapshot(label) {
        if (stopped && !failure) fail('snapshot-after-dispose', Error('PASSIVE_OBSERVER_STOPPED'));
        const boundedLabel = safe('snapshot-label', () => text(label));
        let current = safe('snapshot:' + boundedLabel, state), stateRejection = null;
        if (current && size(current) > MAX_STATE_BYTES) {
            stateRejection = {reason: 'PASSIVE_STATE_LIMIT', encodedBytes: size(current), limit: MAX_STATE_BYTES};
            fail('snapshot-state-size', Error('PASSIVE_STATE_LIMIT')); current = null;
        }
        const payload = {schema: 'heat-minmax-passive.v1', label: boundedLabel, status: failure ? 'REFUSED' : 'CAPTURED_NOT_VALIDATED',
            observationPoint: 'listener callbacks, not Handler entry/exit or complete DOM event trace',
            targetOrder: ['min', 'max'], time: performance.now(), records: records.slice(),
            recordCount: records.length, traceBytes, lastSequence: sequence, state: current, stateRejection,
            error: failure, stopped, limits: {records: MAX_RECORDS, traceBytes: MAX_TRACE_BYTES,
                stateBytes: MAX_STATE_BYTES, payloadBytes: MAX_PAYLOAD_BYTES}};
        if (size(payload) > MAX_PAYLOAD_BYTES) {
            const encodedBytes = size(payload);
            fail('snapshot-size', Error('PASSIVE_PAYLOAD_LIMIT'));
            // Complete earlier records and the first error take priority. Only
            // this not-yet-admitted state is refused, explicitly; never PASS.
            payload.state = null;
            payload.stateRejection = {reason: 'PASSIVE_PAYLOAD_LIMIT', encodedBytes, limit: MAX_PAYLOAD_BYTES};
            payload.error = failure; payload.status = 'REFUSED';
        }
        return payload;
    }
    function dispose() {
        stopped = true;
        for (const remove of removers.splice(0)) safe('remove-own-listener', remove);
    }
    try {
        for (let side = 0; side < 2; side++) {
            for (const type of ['pointermove', 'pointerout', 'pointerleave', 'mousemove', 'mouseout', 'mouseleave']) {
                const fn = listen('dom-capture-passive', side, type);
                const options = {capture: true, passive: true};
                doms[side].addEventListener(type, fn, options);
                removers.push(() => doms[side].removeEventListener(type, fn, options));
            }
            for (const [source, emitter, types] of [
                ['zrender-proxy-listener', proxies[side], ['mousemove', 'mouseout']],
                ['zrender-listener', zrs[side], ['mousemove', 'mouseout', 'mouseover', 'globalout']]
            ]) for (const type of types) {
                if (typeof emitter?.on !== 'function' || typeof emitter?.off !== 'function') throw Error('PASSIVE_EVENT_API');
                const fn = listen(source, side, type);
                emitter.on(type, fn); removers.push(() => emitter.off(type, fn));
            }
        }
    } catch (error) { fail('install', error); dispose(); }
    window[key] = {snapshot, checkpoint, dispose};
    return {schema: 'heat-minmax-passive.v1', installed: !stopped, error: failure,
        passiveDomListeners: true, handlerWrapped: false, businessActionsAdded: false,
        limits: {records: MAX_RECORDS, traceBytes: MAX_TRACE_BYTES, stateBytes: MAX_STATE_BYTES, payloadBytes: MAX_PAYLOAD_BYTES}};
}
module.exports = {installPassiveObservation};
