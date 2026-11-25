'use strict';
// Pure data only: never launches a browser, reads production or invents observations.
const {validate}=require('./predicate.cjs');
const object=x=>x!==null && typeof x==='object' && !Array.isArray(x);
function evaluate(record) {
 if(!object(record)) return {status:'REJECT',errors:['INVALID_RECORD']};
 if(record.expectedSemantics==='UNKNOWN_MISSING')
   return {status:'NOT_EVALUATED',errors:['MISSING_SEMANTICS_UNRESOLVED']};
 if(record.expectedSemantics!=='PINNED_KNOWN' || !object(record.expectedProvenance) ||
    typeof record.expectedProvenance.path!=='string' || !record.expectedProvenance.path || !/^[a-f0-9]{64}$/.test(record.expectedProvenance.sha256||''))
   return {status:'REJECT',errors:['EXPECTED_PROVENANCE_MISSING']};
 const errors=[];
 if(!object(record.actual)||!object(record.reference)) return {status:'REJECT',errors:['SCENES_MISSING']};
 // Do not AND/OR-collapse two scenes: each must independently prove neutral state and values.
 for(const [name,scene] of [['actual',record.actual],['reference',record.reference]]) {
  const bad=validate(record.expected,scene.before,scene.after);
  errors.push(...bad.map(e=>name+':'+e));
 }
 // The whole-canvas comparison is stricter than the former crop, not a measured outside-crop count.
 const pair=record.pair;
 if(!object(pair) || pair.scope!=='whole-statistics-chart-canvas' || pair.wholeCanvasMismatch!==0 ||
    pair.bitmapDimensionsEqual!==true || pair.indicatorBoundsWithinCanvas!==true)
   errors.push('PAIR_PIXELS_MISSING_OR_DIFFERENT');
 if(!object(record.evidence) || !Array.isArray(record.evidence.refs) || record.evidence.refs.length===0 ||
    !record.evidence.refs.every(x=>object(x)&&typeof x.path==='string'&&x.path.length>0&&/^[a-f0-9]{64}$/.test(x.sha256||'')))
   errors.push('RAW_EVIDENCE_REFS_MISSING');
 return {status:errors.length?'REJECT':'OBSERVATION_DATA_CONSISTENT_ONLY',errors,
         limitation:'References are not opened or authenticated here; caller must verify bytes/source and ordered sampling. Not browser PASS.'};
}
module.exports={evaluate};
