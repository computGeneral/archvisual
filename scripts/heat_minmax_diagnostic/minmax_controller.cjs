'use strict';
// Linux controller. Runtime imports are lazy; requiring this file starts nothing.
const fs = require('node:fs/promises'), path = require('node:path'), crypto = require('node:crypto');
const {initialize, requireApproved} = require('./minmax_initializer.cjs');
const sha = b => crypto.createHash('sha256').update(b).digest('hex');
async function verifyBundle(s, guard) {
    const root = s.sampler_root;
    const bytes = await guard.run('read-sampler-bundle', () => fs.readFile(path.join(root, 'BUNDLE.json')));
    if (sha(bytes) !== s.sampler_bundle_sha256) throw Error('SAMPLER_BUNDLE_DRIFT');
    const bundle = JSON.parse(bytes);
    if (Object.keys(bundle.files).length !== 180 || bundle.resource_change?.pixel_cap !== s.max_canvas_pixels ||
        bundle.resource_change?.per_artifact_cap !== s.max_raw_bytes) throw Error('SAMPLER_MEMBERS_OR_RESOURCE_CAPS');
    for (const [name, item] of Object.entries(bundle.files)) {
        if (path.isAbsolute(name) || name.split('/').includes('..')) throw Error('UNSAFE_BUNDLE_MEMBER');
        const b = await guard.run('read-sampler-member', () => fs.readFile(path.join(root, name)));
        if (sha(b) !== item.sha256 || b.length !== item.bytes) throw Error('SAMPLER_MEMBER_DRIFT:' + name);
    }
}
function deadline(env, now = Date.now()) {
    const end = Number(env.HEAT_MINMAX_BODY_DEADLINE_MS);
    if (!Number.isSafeInteger(end) || end <= now + 2000 || end > now + 90000) throw Error('INHERITED_BODY_DEADLINE');
    return {body: end, sampling: end - 2000};
}
async function main({env = process.env, args = process.argv.slice(2)} = {}) {
    const s = JSON.parse(await fs.readFile(path.join(env.HEAT_MINMAX_PREPARATION, 'SCENARIO.json')));
    requireApproved(s);
    if (env.HEAT_MINMAX_SAMPLER_EVIDENCE !== s.sampler_root) throw Error('SAMPLER_EVIDENCE_PATH'); // No dependency import, Playwright connect, or mkdir before admission.
    const times = deadline(env);
    const [base, output] = args;
    if (base !== 'http://127.0.0.1:18180' || !env.HEAT_POINTER_RUN ||
        output !== path.join(env.HEAT_POINTER_RUN, 'browser') || !path.isAbsolute(output) ||
        env.NODE_OPTIONS !== '--require ' + path.join(__dirname, 'remote_cdp.cjs')) throw Error('OWNED_SUPERVISOR_REQUIRED');
    // The outer supervisor authenticates the whole input closure before this
    // child. Check the pinned sampler bytes again before requiring its modules.
    const {budget, errorInfo} = require('./sampler/support.cjs');
    const guard = budget(times.sampling), finalGuard = budget(times.body);
    await verifyBundle(s, guard);
    const {verifyInputs} = require('./sampler/support.cjs');
    const inputs = await verifyInputs(guard);
    const scenarioSha256 = sha(await guard.run('read-scenario', () => fs.readFile(path.join(env.HEAT_MINMAX_PREPARATION, 'SCENARIO.json'))));
    await guard.run('create-browser-output', () => fs.mkdir(output, {mode: 0o700}));
    await guard.run('check-physical-output', async () => {
        if (await fs.realpath(output) !== output) throw Error('PHYSICAL_OUTPUT_REQUIRED');
    });
    const journal = [], pageErrors = [];
    const result = {status: 'FAIL', mode: s.mode, scope: s.scope, scenarioSha256,
        samplerBundleSha256: s.sampler_bundle_sha256, expectedProvenance: inputs.provenance,
        deadlines: times, notFullGate: true, pixelTolerance: 0, pageErrors,
        cancellationProven: false, cleanup: 'OUTER_299_SECOND_SUPERVISOR_REQUIRED'};
    let sampler, initial, persisted = 0;
    const save = async (name, value) => {
        const bytes = Buffer.from(JSON.stringify(value));
        // Includes failure context; never truncates raw arrays or weakens a failure.
        if (persisted + bytes.length > s.controller_failure_reserve_bytes) throw Error('CONTROLLER_FAILURE_RESERVE');
        persisted += bytes.length;
        await finalGuard.run('persist-controller:' + name, () => fs.writeFile(path.join(output, name), bytes, {flag: 'wx', mode: 0o600}));
    };
    try {
        const {chromium} = require('playwright'); // preload authenticates dedicated CDP only
        const {observeHeat} = require('../heat_test_support.cjs');
        const browser = await guard.run('connect-owned-browser', () => chromium.launch());
        const page = await guard.run('create-owned-page', () => browser.newPage({viewport: s.viewport, deviceScaleFactor: 1}));
        page.on('pageerror', e => {pageErrors.push(String(e));});
        initial = await initialize(page, {scenario: s, guard, inputs, observeHeat,
            outputBefore: Number(env.HEAT_MINMAX_OUTPUT_BYTES_BEFORE), journal});
        await save('initializer.json', {...initial, journal, scenarioSha256});
        if (pageErrors.length) throw Error('PAGE_ERROR_DURING_INITIALIZATION');
        const evidence = path.join(output, 'evidence');
        await guard.run('create-evidence-output', () => fs.mkdir(evidence, {mode: 0o700}));
        const created = await require('./sampler/existing_page_sampler.cjs').create(page,
            {output: evidence, deadlineEpochMs: times.sampling, maxEvidenceBytes: s.sampler_budget_bytes});
        sampler = created.sampler;
        const observation = await require('./sampler/collector.cjs').collect(sampler,
            {deadlineEpochMs: times.sampling, sink: created.sink});
        if (pageErrors.length) throw Error('PAGE_ERROR_DURING_OBSERVATION');
        result.observation = observation;
        result.sampler = sampler.failureContext();
        result.status = 'MINMAX_OBSERVATIONS_COMPLETE_NOT_FULL_GATE';
    } catch (error) {
        result.error = errorInfo(error);
        result.observationFailureReceipt = error.observationFailureReceipt || null;
        result.sampler = sampler?.failureContext() || null;
        // Keep one full context, including any unconfirmed raw write, rather
        // than duplicating its RGBA in both the collector and controller error.
        result.failure = error.observationFailure ? {...error.observationFailure,
            sampler: {contextRef: 'result.json#/sampler'}} : null;
        result.initializer = {initial, journal};
        // Initializer failure still retains its stage before outer cleanup.
        if (!initial) await save('initializer.json', {status: 'FAIL', journal, error: errorInfo(error), scenarioSha256});
    }
    result.endedEpochMs = Date.now();
    await save('result.json', result);
    // No Browser.close after expiry. All own pages/processes remain under the
    // existing remote supervisor; EOF/strict cleanup also runs on child failure.
    return result.status === 'MINMAX_OBSERVATIONS_COMPLETE_NOT_FULL_GATE' ? 0 : 1;
}
module.exports = {main, deadline, verifyBundle};
if (require.main === module) main().then(code => process.exit(code), e => {
    console.error(JSON.stringify({status: 'FAIL', name: e.name, message: e.message, stack: e.stack,
        note: 'No retry; outer supervisor must clean up; missing receipt is failure'})); process.exit(1);
});
