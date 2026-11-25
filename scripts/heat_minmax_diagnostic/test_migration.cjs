'use strict';
// Only new source/data separation checks. No Playwright or production import.
const fs = require('node:fs/promises'), path = require('node:path');
const assert = require('node:assert/strict');
async function main() {
    const evidence = process.argv[2];
    assert(path.isAbsolute(evidence));
    process.env.HEAT_MINMAX_SAMPLER_EVIDENCE = evidence;
    const {budget, verifyInputs} = require('./sampler/support.cjs');
    const fixed = await verifyInputs(budget(Date.now() + 10000));
    assert.equal(fixed.provenance.path, path.join(evidence, 'INPUT_PROVENANCE.json'));
    assert.equal(fixed.ramp.length, 10000);
    assert(fixed.ramp.every((value, i) => value === i % 101));
    require('./minmax_controller.cjs');
    require('./sampler/existing_page_sampler.cjs');
    require('./sampler/collector.cjs');
    assert(!Object.keys(require.cache).some(file => /node_modules|heat_test_support/.test(file)));
    delete process.env.HEAT_MINMAX_SAMPLER_EVIDENCE;
    await assert.rejects(() => verifyInputs(budget(Date.now()+1000)), /SAMPLER_EVIDENCE_REQUIRED/);
    process.env.HEAT_MINMAX_SAMPLER_EVIDENCE = '.';
    await assert.rejects(() => verifyInputs(budget(Date.now()+1000)), /SAMPLER_EVIDENCE_REQUIRED/);
    process.env.HEAT_MINMAX_SAMPLER_EVIDENCE = evidence;
    await assert.rejects(() => verifyInputs(budget(Date.now()+1000), async () => Buffer.from('{}')), /PROVENANCE_HASH/);
    console.log(JSON.stringify({status:'PASS', checks:5, scope:'maintained-module loading and unchanged data path; no browser',
        provenance:fixed.provenance}));
}
main().catch(error => {console.error(error); process.exitCode=1;});
