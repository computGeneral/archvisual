'use strict';
const {observePage} = require('./page_observation.cjs');
const {installPassiveObservation} = require('./passive_observation.cjs');
const {budget, verifyInputs, evidenceSink, derive, EXPECTED, errorInfo, isDeepStrictEqual} = require('./support.cjs');
async function create(page, {output, deadlineEpochMs, maxEvidenceBytes}) {
    const guard = budget(deadlineEpochMs);
    const inputs = await verifyInputs(guard); // Before the first browser command.
    const files = await evidenceSink(output, guard, maxEvidenceBytes);
    const journal = [], actions = [];
    let lastRaw = null, lastRawRef = null, configurationRef = null, unconfirmedPersistence = null;
    async function save(value) {
        try {
            const ref = await files.save(value);
            journal.push({kind: value.kind || 'collector-record', ref});
            return ref;
        } catch (e) {
            unconfirmedPersistence = {value, attempt: e.artifactAttempt || null,
                state: e.artifactAttempt ? 'COMPLETION_UNKNOWN' : 'NO_WRITE_ATTEMPT', error: errorInfo(e)};
            throw e;
        }
    }
    async function action(name, thunk) {
        const event = {operation: name, startedEpochMs: Date.now(), status: 'REQUESTED'};
        actions.push(event);
        try {
            const value = await guard.run(name, thunk);
            event.status = 'RETURNED'; event.endedEpochMs = Date.now(); return value;
        } catch (e) { event.status = 'FAILED_OR_UNKNOWN_COMPLETION'; event.error = errorInfo(e); throw e; }
    }
    const call = (op, arg = {}) => action('page:' + op, () => page.evaluate(observePage,
        {op, arg, ramp: op === 'config' ? inputs.ramp : undefined}));
    const sampler = {
        deadlineEpochMs,
        failureContext: () => ({journal: journal.slice(), actions: actions.slice(), unconfirmedPersistence, expectedProvenance: inputs.provenance,
            remoteCancellationProven: false, cleanup: 'OUTER_SUPERVISOR_REQUIRED'}),
        assertConfiguration: async () => {
            const passiveInstallation = await action('page:install-passive-observer', () => page.evaluate(installPassiveObservation));
            if (!passiveInstallation.installed || passiveInstallation.error) {
                await save({kind: 'configuration', passiveInstallation});
                throw Error('PASSIVE_INSTALLATION_REFUSED');
            }
            const data = await call('config'); data.passiveInstallation = passiveInstallation;
            configurationRef = await save(data); return data;
        },
        leaveBoth: async () => {
            await action('mouse:leave', () => page.mouse.move(10, 10));
            await call('leave');
            await action('settle:leave', () => page.waitForTimeout(50));
        },
        observeNeutral: async () => {
            const data = await call('neutral'); const ref = await save(data);
            return {...data, evidenceRef: ref};
        },
        enterBoth: async target => {
            const p = await call('point', {target});
            await action('mouse:enter', () => page.mouse.move(p.x, p.y));
            await call('enter', {target});
            await action('settle:enter', () => page.waitForTimeout(50));
        },
        expectedFromPinnedInputs: async target => {
            guard.check();
            if (!EXPECTED[target.statistic]) throw Error('UNSUPPORTED_STATISTIC');
            return {...EXPECTED[target.statistic], requireNeutralBefore: true};
        },
        collectRaw: async target => {
            const raw = await call('raw', {target, previous: lastRaw?.target || null});
            raw.actions = actions.slice();
            const rawRef = await save(raw); // Always retain raw before any semantic/pixel rejection.
            const data = derive(raw, lastRaw, EXPECTED[target.statistic]);
            const result = {...data, target, rawRef, previousRawRef: lastRawRef, configurationRef,
                expectedSemantics: 'PINNED_KNOWN', expectedProvenance: inputs.provenance,
                evidence: {refs: [configurationRef, rawRef, ...(lastRawRef ? [lastRawRef] : [])]}};
            lastRaw = raw; lastRawRef = rawRef;
            return result;
        },
        verifyRawReferences: async record => {
            const pinned = await verifyInputs(guard);
            if (!isDeepStrictEqual(record.expectedProvenance, pinned.provenance)) throw Error('EXPECTED_PROVENANCE_BINDING');
            const required = [record.configurationRef, record.rawRef,
                ...(record.previousRawRef ? [record.previousRawRef] : []), ...(record.neutralRef ? [record.neutralRef] : [])];
            if (!isDeepStrictEqual(record.evidence?.refs, required)) throw Error('EVIDENCE_REF_BINDING');
            for (const ref of required) await files.read(ref);
            const config = await files.read(record.configurationRef);
            if (config.kind !== 'configuration') throw Error('CONFIGURATION_REF');
            const raw = await files.read(record.rawRef);
            const previous = record.previousRawRef ? await files.read(record.previousRawRef) : null;
            const fixed = {...EXPECTED[record.target.statistic], requireNeutralBefore: record.expected.requireNeutralBefore};
            if (!isDeepStrictEqual(record.target, raw.target) || !isDeepStrictEqual(fixed, record.expected) ||
                !isDeepStrictEqual(raw.previousTarget, previous?.target || null)) throw Error('EXPECTED_OR_TARGET_BINDING');
            const rebuilt = derive(raw, previous, fixed);
            if (fixed.requireNeutralBefore) {
                const neutral = await files.read(record.neutralRef);
                if (neutral.kind !== 'neutral' || !Array.isArray(neutral.errors) || neutral.errors.length) throw Error('NEUTRAL_REF');
                rebuilt.actual.before = neutral.actual; rebuilt.reference.before = neutral.reference;
            } else if (record.neutralRef) throw Error('UNEXPECTED_NEUTRAL_RESET');
            for (const key of ['actual', 'reference', 'transition', 'pair'])
                if (!isDeepStrictEqual(record[key], rebuilt[key])) throw Error('RAW_RECORD_BINDING:' + key);
            return true;
        }
    };
    return {sampler, sink: save};
}
module.exports = {create};
