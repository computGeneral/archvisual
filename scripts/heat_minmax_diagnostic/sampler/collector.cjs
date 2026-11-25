'use strict';
const {evaluate} = require('./adapter.cjs');
const {errorInfo} = require('./support.cjs');
const TARGETS = Object.freeze([
    Object.freeze({seriesIndex: 2, statisticIndex: 0, row: 0, statistic: 'min', rawValue: 0, normalizedValue: 0}),
    Object.freeze({seriesIndex: 2, statisticIndex: 2, row: 0, statistic: 'max', rawValue: 100, normalizedValue: 1})
]);
function assertNeutral(observation) {
    if (!Array.isArray(observation?.errors) || observation.errors.length) throw Error('NEUTRAL_CAPTURE_ERROR');
    for (const side of ['actual', 'reference']) {
        const n = observation?.[side];
        if (!n || n.hover !== false || n.indicatorVisible !== false || n.staleTarget !== false)
            throw Error('NEUTRAL_UNVERIFIED:' + side);
    }
}
async function collect(sampler, {deadlineEpochMs, sink}) {
    let stage = 'admission', observation = null;
    const records = [];
    function left() { if (!Number.isFinite(deadlineEpochMs) || Date.now() >= deadlineEpochMs) throw Error('COLLECTOR_DEADLINE'); }
    try {
        if (sampler.deadlineEpochMs !== deadlineEpochMs) throw Error('DEADLINE_IDENTITY');
        left(); stage = 'configuration'; await sampler.assertConfiguration();
        left(); stage = 'initial-leave'; await sampler.leaveBoth();
        stage = 'initial-neutral'; let neutral = observation = await sampler.observeNeutral();
        assertNeutral(neutral); // observeNeutral persisted both sides already.
        for (const [index, target] of [TARGETS[0], TARGETS[1], TARGETS[0]].entries()) {
            left();
            if (index === 2) {
                stage = 'max-leave'; await sampler.leaveBoth();
                stage = 'max-leave-neutral'; neutral = observation = await sampler.observeNeutral();
                assertNeutral(neutral);
            }
            const expected = await sampler.expectedFromPinnedInputs(target);
            const requireNeutralBefore = index !== 1;
            if (expected.statistic !== target.statistic || expected.row !== 'ramp' ||
                expected.rawValue !== target.rawValue || expected.normalizedValue !== target.normalizedValue)
                throw Error('EXPECTED_TARGET');
            left(); stage = 'enter:' + index; await sampler.enterBoth(target);
            stage = 'raw:' + index; const data = await sampler.collectRaw(target);
            const record = {...data, expected: {...expected, requireNeutralBefore}};
            if (requireNeutralBefore) {
                record.actual = {...record.actual, before: neutral.actual};
                record.reference = {...record.reference, before: neutral.reference};
                record.neutralRef = neutral.evidenceRef;
                record.evidence = {refs: [...record.evidence.refs, neutral.evidenceRef]};
            }
            observation = record;
            // Persist both transition states before verifier or transition assertions.
            await sink({kind: 'observation-record', index, target, record});
            stage = 'verify:' + index;
            if (await sampler.verifyRawReferences(record) !== true) throw Error('RAW_BYTES_UNVERIFIED');
            const transitionErrors = [];
            if (index === 1) for (const side of ['actual', 'reference']) {
                const t = record.transition?.[side];
                if (t?.oldTargetCleared !== true || t?.currentLabelMatchesExpected !== true ||
                    t?.scope !== 'label-replacement-and-element-state-only' || t?.oldPixelRemnantsIndependentlyProven !== false)
                    transitionErrors.push('MIN_TO_MAX_STATE:' + side);
            }
            left(); const verdict = evaluate(record);
            await sink({kind: 'verdict', index, verdict, transitionErrors});
            records.push({index, target, verdict});
            if (transitionErrors.length || verdict.status !== 'OBSERVATION_DATA_CONSISTENT_ONLY')
                throw Error('SAMPLE_REJECTED:' + index + ':' + transitionErrors.join(','));
        }
        left(); stage = 'final-leave'; await sampler.leaveBoth();
        stage = 'final-neutral'; const finalNeutral = observation = await sampler.observeNeutral();
        assertNeutral(finalNeutral); left();
        return {status: 'ISOLATED_MIN_MAX_OBSERVATIONS_ONLY', records, finalNeutral,
            limitation: 'Not fullgate, no cancellation/cleanup claim; outer299s/two Mac probes/owned cleanup required'};
    } catch (e) {
        const failure = {kind: 'collector-failure', stage, error: errorInfo(e), observation, records,
            sampler: sampler.failureContext?.(), persistenceStatus: 'PENDING_AT_SERIALIZATION'};
        e.observationFailure = failure;
        try {
            left(); const ref = await sink(failure);
            e.observationFailureReceipt = {ref, persisted: true};
        } catch (saveError) {
            // No deadline extension or new action after expiry. Existing supervisor
            // must preserve this exception during its reserved cleanup interval.
            e.observationFailureReceipt = {persisted: false, error: errorInfo(saveError)};
        }
        throw e;
    }
}
module.exports = {collect, TARGETS, assertNeutral};
