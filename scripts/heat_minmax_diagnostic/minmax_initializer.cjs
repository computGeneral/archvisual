'use strict';
// Initialization only. No launch, imports of production, comparisons, or input generation.
function requireApproved(s) {
    if (s.viewport_approved !== true || s.viewport?.width !== 1500 || s.viewport?.height !== 900 ||
        s.original_chart_size?.[0] !== 1316 || s.original_chart_size?.[1] !== 848 ||
        s.max_canvas_pixels !== 1115968 || s.expected_hover_layer !== true)
        throw Error('ORIGINAL_SCENE_CONTRACT');
    if (s.mode !== 'statistic-minmax-pointer' || s.dpr !== 1 || s.row_height !== 16 || s.column_width !== 1)
        throw Error('SCENE_CONTRACT');
}
function evidenceForecast(width, height, s, outputBefore) {
    requireApproved(s);
    if (![width, height].every(n => Number.isSafeInteger(n) && n > 0) || width * height > s.max_canvas_pixels)
        throw Error('ACTUAL_CANVAS_BUDGET');
    // Three records, four complete RGBA composites each. Reserve 128KiB for
    // every sample's non-pixel scene/transition/action data, plus 256KiB journal.
    if (width !== 1316 || height !== 848) throw Error('ORIGINAL_CHART_GEOMETRY');
    const rawBase64Bytes = 4 * 4 * Math.ceil(width * height * 4 / 3);
    const rgbaBase64Bytes = 3 * rawBase64Bytes;
    const samplerForecast = rgbaBase64Bytes + s.sampler_metadata_forecast_bytes;
    if (!Number.isSafeInteger(outputBefore) || outputBefore < 0 || outputBefore > 512 * 1024)
        throw Error('PREEXISTING_OUTPUT_BUDGET');
    if (s.sampler_metadata_forecast_bytes !== 3*128*1024+256*1024 ||
        s.max_raw_bytes !== 24*1024*1024 || rawBase64Bytes+128*1024 > s.max_raw_bytes ||
        s.sampler_budget_bytes !== 80*1024*1024 || s.controller_failure_reserve_bytes !== 32*1024*1024 ||
        s.supervisor_reserve_bytes !== 16*1024*1024 || samplerForecast > s.sampler_budget_bytes ||
        s.sampler_budget_bytes + s.controller_failure_reserve_bytes + s.supervisor_reserve_bytes !== s.total_output_budget_bytes ||
        s.total_output_budget_bytes !== 128 * 1024 * 1024) throw Error('EVIDENCE_RESERVE');
    return {width, height, pixels: width * height, rawBase64Bytes, rgbaBase64Bytes, samplerForecast,
        perRawCap: s.max_raw_bytes, samplerMetadataRemaining: s.sampler_budget_bytes-rgbaBase64Bytes,
        samplerCap: s.sampler_budget_bytes, controllerReserve: s.controller_failure_reserve_bytes,
        supervisorReserve: s.supervisor_reserve_bytes, outputBefore,
        note: 'Sink/controller enforce serialized write admission; supervisors check retained bytes at boundaries, not streaming-log prevention. Unknown growth is FAIL.'};
}

async function initialize(page, {scenario, guard, inputs, observeHeat, outputBefore, journal}) {
    requireApproved(scenario); guard.check();
    const step = async (operation, thunk) => {
        const row = {operation, started: Date.now(), status: 'REQUESTED'}; journal.push(row);
        try { const v = await guard.run(operation, thunk); row.status = 'RETURNED'; return v; }
        catch (e) {row.status = 'FAILED_OR_UNKNOWN_COMPLETION'; throw e;}
    };
    const frames = () => step('two-animation-frames', () => page.evaluate(() =>
        new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))));
    await step('install-existing-heat-observer', () => observeHeat(page));
    await step('open-owned-metric-page', () => page.goto('http://127.0.0.1:18180/metricviewer'));
    await step('wait-metric-heat', () => page.waitForFunction(() => window.metricHeat));
    const h5 = inputs.manifest.files['colors.h5'].originalPath;
    await step('load-pinned-original-h5', () => page.evaluate(h5 => requestServerFile(h5, 1, false), h5));
    await step('wait-h5-complete', () => page.waitForFunction(() => !fileLoadBusy && $.active === 0));
    await step('choose-heat', () => page.locator('#metricMode').selectOption('heat'));
    if (!await step('plot-original-metric-order', () => page.evaluate(names => metricHeat.plot(names, 1), scenario.names)))
        throw Error('PLOT_REJECTED');
    await frames();
    await step('install-pinned-ramp-expectation', () => page.evaluate(ramp => {window.pixelExpected = {ramp};}, inputs.ramp));
    const card = page.locator('.heat-host[data-panel="1"] .heat-map').first();
    await step('select-16px', () => card.locator('[name="heatCellSize"]').selectOption('16'));
    await step('select-normalized-color', () => card.locator('[name="heatColor"]').selectOption('row'));
    await frames();
    const p = await step('read-first-sample-point', () => page.evaluate(() => {
        const host = document.querySelector('.heat-host[data-panel="1"] .heat-canvas');
        const f = heatTestFrame(host), b = host.getBoundingClientRect();
        return {x: b.left + f.x[1], y: b.top + f.y[0]};
    }));
    await step('move-to-sample', () => page.mouse.move(p.x, p.y));
    await step('control-down', () => page.keyboard.down('Control'));
    await step('zoom-to-column-floor-once', () => page.mouse.wheel(0, 5000));
    await step('control-up', () => page.keyboard.up('Control'));
    await frames();
    await step('reset-owned-scroll', () => card.locator('.heat-viewport').evaluate(el => {el.scrollLeft = 0; el.scrollTop = 0;}));
    await frames();
    const geometry = await step('build-statistics-only-reference', () => page.evaluate(() => {
        const host = document.querySelector('.heat-host[data-panel="1"] .heat-canvas');
        const c = heatTestChart(host), f = heatTestFrame(host), o = c.getOption();
        if (window.pixelReference) throw Error('FRESH_PAGE_REQUIRED');
        if (devicePixelRatio !== 1 || f.bandHeight !== 16 || f.columnWidth !== 1 ||
            f.normal !== true || f.firstCol !== 0 || f.firstRow !== 0 || f.rows[0].name !== 'ramp')
            throw Error('INITIAL_FRAME_CONTRACT');
        if (o.series[0].data.length || o.series[1].data.length) throw Error('STATISTICS_ONLY_REQUIRED');
        if (f.rows[0].values.length !== pixelExpected.ramp.length ||
            !pixelExpected.ramp.every((v, i) => v === f.rows[0].values[i])) throw Error('PINNED_RAMP_MISMATCH');
        // Deliberately check only the approved min and max. No avg/missing decision.
        for (const [x, raw, norm] of [[0, 0, 0], [2, 100, 1]]) {
            const points = o.series[2].data.filter(v => v[0] === x && v[1] === 0 && v[5] === 0);
            if (points.length !== 1 || points[0][3] !== raw || points[0][2] !== norm) throw Error('MINMAX_INPUT');
        }
        const vm = o.visualMap[0];
        if (vm.precision !== 4 || vm.min !== 0 || vm.max !== 1 || vm.dimension !== 2) throw Error('VISUAL_MAP');
        heatTestFullReference(host); // Existing uncached renderer, no old broad test.
        const dom = document.createElement('div');
        Object.assign(dom.style, {position: 'fixed', left: '-10000px', top: '0',
            width: c.getWidth() + 'px', height: c.getHeight() + 'px'});
        document.body.appendChild(dom);
        const ref = echarts.init(dom, null, {renderer: 'canvas', devicePixelRatio});
        ref.setOption(o); ref.getZr().flush();
        let displayCount = (f.lastCol - f.firstCol) * (f.lastRow - f.firstRow);
        ref.getZr().storage.traverse(e => {if (!e.isGroup) ++displayCount;});
        const hoverLayerThreshold = ref.getModel().get('hoverLayerThreshold');
        const hoverLayer = displayCount > hoverLayerThreshold;
        if (hoverLayer !== f.hoverLayer) throw Error('INDEPENDENT_HOVER_LAYER');
        [2, 3].forEach(i => ref.getModel().getSeriesByIndex(i).getData().eachItemGraphicEl(e => {
            if (e.states.emphasis) e.states.emphasis.hoverLayer = hoverLayer;
        }));
        window.pixelReference = {dom, chart: ref};
        const targetLayers = [c, ref].map(chart => [0, 2].map(x => {
            const data = chart.getModel().getSeriesByIndex(2).getData();
            const values = chart.getOption().series[2].data;
            const i = values.findIndex(v => v[0] === x && v[1] === 0);
            const el = data.getItemGraphicEl(i);
            if (!el?.states?.emphasis || el.states.emphasis.hoverLayer !== hoverLayer) throw Error('TARGET_HOVER_LAYER');
            return {statisticIndex: x, hoverLayer: el.states.emphasis.hoverLayer};
        }));
        return {width: c.getWidth(), height: c.getHeight(), dpr: devicePixelRatio, rowHeight: f.bandHeight,
            columnWidth: f.columnWidth, normal: f.normal, firstCol: f.firstCol, firstRow: f.firstRow,
            rowName: f.rows[0].name, hoverLayer, hoverLayerThreshold, displayCount, targetLayers, visibleColumns: f.lastCol - f.firstCol,
            visibleRows: f.lastRow - f.firstRow, referenceSize: [ref.getWidth(), ref.getHeight()],
            referenceCache: heatTestRecord(host).reference.renderer.bitmapStats()};
    }));
    const forecast = evidenceForecast(geometry.width, geometry.height, scenario, outputBefore);
    if (geometry.hoverLayer !== true) throw Error('ORIGINAL_HOVER_LAYER_REQUIRED');
    if (geometry.referenceSize[0] !== geometry.width || geometry.referenceSize[1] !== geometry.height ||
        geometry.referenceCache.cacheBytes !== 0 || geometry.referenceCache.reuse !== 0) throw Error('REFERENCE_SIZE_OR_CACHE');
    return {status: 'INITIALIZED_NOT_VALIDATED', geometry, forecast, viewport: scenario.viewport,
        dataPath: h5, dataSha256: inputs.manifest.files['colors.h5'].sha256,
        missing: 'NOT_EVALUATED', scope: scenario.scope, comparisons: 0};
}
module.exports = {initialize, requireApproved, evidenceForecast};
