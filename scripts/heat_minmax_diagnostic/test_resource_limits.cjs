'use strict';
// Resource-only fixtures. No browser, production imports, or legacy 44+5 tests.
const assert=require('node:assert/strict'),fs=require('node:fs/promises'),path=require('node:path');
const {evidenceForecast,requireApproved}=require('./minmax_initializer.cjs');
const {derive,evidenceSink,budget}=require('./sampler/support.cjs');
const {observePage}=require('./sampler/page_observation.cjs');
const s=require('./fixtures/original_viewport.json');
const cases=[];
async function test(name,fn){await fn();cases.push({name,status:'PASS'});}
function raw(w,h){
    const bytes=Buffer.alloc(w*h*4).toString('base64');
    const shape={invisible:false,ignore:false,rect:{x:0,y:0,width:1,height:1}};
    const scene={layers:[{width:w,height:h}],indicator:{symbol:shape,label:{...shape,text:'0.0000'}},
        value:[0,0,0,0,-1,0],uniqueTarget:true,external:false,hit:true,eventTargetHit:true,targetHovered:true};
    return {kind:'raw',errors:[],scope:'whole-statistics-chart-canvas',sizes:[[w,h],[w,h]],
        pixels:{before:[bytes,bytes],after:[bytes,bytes]},target:{statisticIndex:0,statistic:'min'},
        scenes:[scene,scene],cache:{cacheBytes:0,reuse:0}};
}
(async()=>{
    await test('original-geometry-forecast-fits-80-32-16',()=>{
        const f=evidenceForecast(1316,848,s,512*1024);
        assert.equal(f.pixels,1115968);assert.equal(f.rgbaBase64Bytes,71421984);
        assert.equal(f.rawBase64Bytes,23807328);assert.equal(f.samplerMetadataRemaining,12464096);
        assert(f.rawBase64Bytes+128*1024<24*1024*1024);
        assert(f.samplerForecast<80*1024*1024);assert.equal(f.samplerCap+f.controllerReserve+f.supervisorReserve,128*1024*1024);
    });
    await test('small-viewport-is-not-an-alternative',()=>assert.throws(()=>requireApproved({...s,viewport:{width:500,height:300}}),/ORIGINAL_SCENE/));
    await test('shrunk-geometry-rejected-even-under-cap',()=>assert.throws(()=>evidenceForecast(1315,848,s,0),/ORIGINAL_CHART/));
    await test('above-original-pixel-cap-rejected',()=>assert.throws(()=>evidenceForecast(1317,848,s,0),/CANVAS_BUDGET/));
    await test('old-10MiB-budget-rejected',()=>assert.throws(()=>evidenceForecast(1316,848,{...s,total_output_budget_bytes:10*1024*1024},0),/EVIDENCE_RESERVE/));
    await test('borrowed-controller-reserve-rejected',()=>assert.throws(()=>evidenceForecast(1316,848,{...s,sampler_budget_bytes:96*1024*1024,controller_failure_reserve_bytes:16*1024*1024},0),/EVIDENCE_RESERVE/));
    await test('preexisting-bytes-exhaustion-rejected',()=>assert.throws(()=>evidenceForecast(1316,848,s,512*1024+1),/PREEXISTING/));
    await test('raw-cap-cannot-be-increased',()=>assert.throws(()=>evidenceForecast(1316,848,{...s,max_raw_bytes:25*1024*1024},0),/EVIDENCE_RESERVE/));
    await test('resource-cap-in-derive-covers-exact-original-size',()=>{
        const v=derive(raw(1316,848),null,{formattedLabel:'0.0000'});
        assert.equal(v.pair.wholeCanvasMismatch,0);assert.equal(v.actual.after.actualObserverChange,0);
    });
    await test('derive-denies-one-pixel-over-cap-before-decoding',()=>assert.throws(()=>derive({kind:'raw',errors:[],scope:'whole-statistics-chart-canvas',sizes:[[1115969,1],[1115969,1]]},null,{}),/CANVAS_SIZE/));
    await test('both-pixel-guards-use-identical-exact-bound',()=>{
        assert(String(observePage).includes('w * h > 1115968'));
        assert(!String(observePage).includes('w * h > 1000000'));
    });
    // Admission uses actual JSON serialization; mock only the final filesystem
    // write, so no 24MiB artifact is emitted and no stored bytes are truncated.
    const originalWrite=fs.writeFile;let writes=0;
    const output=path.resolve(process.argv[2]);await fs.mkdir(output,{mode:0o700});
    try {
        fs.writeFile=async()=>{++writes;};
        const make=n=>{const v={kind:'raw',padding:''};v.padding='x'.repeat(n-Buffer.byteLength(JSON.stringify(v)));return v;};
        await test('serialized-raw-exact-24MiB-admitted',async()=>{
            const sink=await evidenceSink(output,budget(Date.now()+5000),s.sampler_budget_bytes);
            const n=writes;await sink.save(make(s.max_raw_bytes));assert.equal(writes,n+1);
        });
        await test('serialized-raw-24MiB-plus-one-denied-before-write',async()=>{
            const sink=await evidenceSink(output,budget(Date.now()+5000),s.sampler_budget_bytes);
            const n=writes;await assert.rejects(sink.save(make(s.max_raw_bytes+1)),/OUTPUT_BUDGET/);assert.equal(writes,n);
        });
        await test('sink-total-reservation-denies-before-write',async()=>{
            const a={kind:'metadata',text:'x'},n=Buffer.byteLength(JSON.stringify(a));
            const sink=await evidenceSink(output,budget(Date.now()+5000),n);
            await sink.save(a);const count=writes;await assert.rejects(sink.save(a),/OUTPUT_BUDGET/);assert.equal(writes,count);
        });
    } finally {fs.writeFile=originalWrite;}
    console.log(JSON.stringify({status:'PASS_RESOURCE_ONLY_OFFLINE',cases,realBrowser:false,productionImports:false,
        largeArtifactWrites:'MOCKED_ADMISSION_ONLY',old44Plus5Rerun:false}));
})().catch(e=>{console.error(e.stack);console.log(JSON.stringify({status:'FAIL',cases}));process.exitCode=1;});
