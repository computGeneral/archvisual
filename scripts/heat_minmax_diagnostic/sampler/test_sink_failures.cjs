'use strict';
// Supplemental isolated evidence-I/O fixtures; does not repeat the 44-case suite.
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const {budget, verifyInputs, evidenceSink, hash} = require('./support.cjs');
const {collect} = require('./collector.cjs');
const output = process.argv[2], results = [];
assert(output && path.isAbsolute(output));
async function dir(name) {const p = path.join(output, name); await fs.mkdir(p); return p;}
async function test(name, fn) {
    try {await fn(); results.push({name, status: 'PASS'});}
    catch (e) {results.push({name, status: 'FAIL', error: e.stack});}
}
(async () => {
    await test('expired-provenance-zero-file-reads', async () => {
        let reads = 0;
        await assert.rejects(verifyInputs(budget(0), async () => {reads++; return Buffer.alloc(0);}), /DEADLINE/);
        assert.equal(reads, 0);
    });
    await test('outer-evidence-budget-required', async () => {
        const p = await dir('budget-required');
        await assert.rejects(evidenceSink(p, budget(Date.now() + 10000)), /OUTPUT_BUDGET/);
        assert.deepEqual(await fs.readdir(p), []);
    });
    await test('exclusive-write-collision-preserves-file-and-attempt', async () => {
        const p = await dir('exclusive'), filename = path.join(p, 'sample-0.json');
        await fs.writeFile(filename, 'existing fixture', {flag: 'wx'});
        const sink = await evidenceSink(p, budget(Date.now() + 10000), 10000); let failure;
        try {await sink.save({kind: 'fixture'});} catch (e) {failure = e;}
        assert.equal(failure.code, 'EEXIST'); assert.equal(failure.artifactAttempt.path, filename);
        assert.equal(failure.artifactAttempt.completion, 'NOT_CONFIRMED');
        assert.equal(await fs.readFile(filename, 'utf8'), 'existing fixture');
    });
    await test('write-completes-but-deadline-return-is-unknown', async () => {
        const p = await dir('completed-unknown'); let expired = false, calls = 0;
        const guard = {check() {if (expired) throw Error('DEADLINE');}, async run(op, thunk) {
            this.check(); calls++; const value = await thunk();
            if (op === 'write-evidence') {expired = true; throw Error('DEADLINE');}
            return value;
        }};
        const sink = await evidenceSink(p, guard, 10000); let failure;
        try {await sink.save({kind: 'fixture'});} catch (e) {failure = e;}
        const attempt = failure.artifactAttempt;
        assert.equal(attempt.completion, 'NOT_CONFIRMED');
        assert.equal(hash(await fs.readFile(attempt.path)), attempt.sha256);
        const prior = calls; await assert.rejects(sink.save({kind: 'second'}), /DEADLINE/);
        assert.equal(calls, prior); assert.deepEqual(await fs.readdir(p), ['sample-0.json']);
    });
    await test('failure-report-unknown-write-attempt-survives-original-error', async () => {
        const p = await dir('failure-report'), filename = path.join(p, 'failure.json');
        const deadlineEpochMs = Date.now() + 10000;
        const sampler = {deadlineEpochMs, assertConfiguration: async () => {throw Error('ORIGINAL_OBSERVATION_FAILURE');},
            failureContext: () => ({journal: [], remoteCancellationProven: false})};
        const sink = async value => {
            const bytes = Buffer.from(JSON.stringify(value)); await fs.writeFile(filename, bytes, {flag: 'wx'});
            const e = Error('CALL_DEADLINE'); e.artifactAttempt = {path: filename, sha256: hash(bytes), bytes: bytes.length, completion: 'NOT_CONFIRMED'}; throw e;
        };
        let failure; try {await collect(sampler, {deadlineEpochMs, sink});} catch (e) {failure = e;}
        assert.equal(failure.message, 'ORIGINAL_OBSERVATION_FAILURE');
        assert.equal(failure.observationFailureReceipt.persisted, false);
        const attempt = failure.observationFailureReceipt.error.artifactAttempt;
        assert.equal(attempt.path, filename); assert.equal(attempt.sha256, hash(await fs.readFile(filename)));
        assert.equal(failure.observationFailure.error.message, 'ORIGINAL_OBSERVATION_FAILURE');
    });
    const result = {status: results.every(r => r.status === 'PASS') ? 'PASS_OUTPUT_ONLY_SUPPLEMENT' : 'FAIL',
        cases: results.length, results, browser: 'NOT_RUN', production: 'NOT_IMPORTED', native: 'NOT_RUN',
        limits: 'Synthetic deadline/owned-output I/O only. No real browser or process-cleanup acceptance.'};
    console.log(JSON.stringify(result, null, 2));
    if (result.status === 'FAIL') process.exitCode = 1;
})().catch(e => {console.error(e.stack); process.exitCode = 1;});
