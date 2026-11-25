// OUTPUT ONLY. Does not launch browser or import production. Expected is independently specified.
// This is a fixture predicate draft, not evidence any browser transition passed.
"use strict";
function validate(expected, before, after) {
 const keys = ["statistic","row","rawValue","normalizedValue","formattedLabel","requireNeutralBefore"];
 if (!expected || typeof expected !== "object" || Array.isArray(expected) ||
     Object.keys(expected).length !== keys.length ||
     !keys.every(k => Object.hasOwn(expected,k)) ||
     !Object.keys(expected).every(k => keys.includes(k)) ||
     !["min","avg","max"].includes(expected.statistic) ||
     !["ramp","zero","constant","missing_metric","signed","mixed","fraction"].includes(expected.row) ||
     !Number.isFinite(expected.rawValue) || !Number.isFinite(expected.normalizedValue) ||
     typeof expected.formattedLabel !== "string" || typeof expected.requireNeutralBefore !== "boolean")
   return ["INVALID_EXPECTED"];
 if (!before || typeof before !== "object" || Array.isArray(before) ||
     !after || typeof after !== "object" || Array.isArray(after)) return ["INVALID_OBSERVATION"];
 const fail = [];
 if (after.uniqueTarget !== true) fail.push("NONUNIQUE_TARGET");
 for (const k of ["statistic","row","rawValue","normalizedValue","formattedLabel"])
   if (!Object.is(after[k], expected[k])) fail.push("MISMATCH_"+k);
 if (after.referenceInput !== "zrender-mousemove") fail.push("WRONG_REFERENCE_PATH");
 if (after.actualInput !== "page.mouse") fail.push("WRONG_ACTUAL_PATH");
 if (after.externalHighlight !== false) fail.push("EXTERNAL_HIGHLIGHT");
 if (after.targetHit !== true) fail.push("WRONG_HIT");
 if (after.eventTargetHit !== true || after.targetHovered !== true) fail.push("EVENT_TARGET_OR_HOVER_MISSING");
 if (after.wholeCanvasMismatch !== 0) fail.push("PIXEL_DIFFERENCE_OR_MISSING_OBSERVATION");
 if (after.actualObserverChange !== 0 || after.referenceObserverChange !== 0) fail.push("OBSERVER_EFFECT");
 if (expected.requireNeutralBefore && !(before.hover === false && before.indicatorVisible === false && before.staleTarget === false))
   fail.push("UNCLEARED_POINTER_STATE");
 if (after.referenceCacheBytes !== 0 || after.referenceReuse !== 0) fail.push("REFERENCE_CACHE");
 return fail;
}
module.exports = {validate};
