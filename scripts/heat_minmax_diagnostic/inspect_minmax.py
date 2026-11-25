"""Offline receipt and raw RGBA verification. No production imports or processes."""
import base64
import hashlib
import json
import math
from pathlib import Path

from diagnostic_paths import preparation
HERE = preparation()

def require(value, message):
    if not value:
        raise RuntimeError(message)

def read(path):
    return json.loads(Path(path).read_bytes())

def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def same(a,b):
    # Unlike Python equality, booleans must not masquerade as zero/one counters.
    return json.dumps(a,sort_keys=True,allow_nan=False)==json.dumps(b,sort_keys=True,allow_nan=False)

def inspect_candidate(manifest, out, raw_exit):
    result = read(out/'browser/result.json')
    initial = read(out/'browser/initializer.json')
    scenario = read(HERE/'SCENARIO.json')
    require(raw_exit == 0 and result['status'] == 'MINMAX_OBSERVATIONS_COMPLETE_NOT_FULL_GATE', 'Controller failed')
    require(result['mode'] == manifest['mode'] == scenario['mode'] == 'statistic-minmax-pointer', 'Mode mismatch')
    require(result['scenarioSha256'] == initial['scenarioSha256'] == digest(HERE/'SCENARIO.json'), 'Scenario pin')
    require(result['samplerBundleSha256'] == scenario['sampler_bundle_sha256'], 'Sampler pin')
    require(result['pixelTolerance'] == 0 and result['notFullGate'] is True and not result['pageErrors'], 'Result boundary')
    require(result['deadlines']['body'] - result['deadlines']['sampling'] == 2000 and
            result['endedEpochMs'] <= result['deadlines']['body'], 'Body deadline')
    require(initial['status'] == 'INITIALIZED_NOT_VALIDATED' and initial['comparisons'] == 0, 'Initializer is not a test')
    require(initial['viewport'] == scenario['viewport'] == {'width':1500,'height':900} and
            scenario['viewport_approved'] is True, 'Original viewport required')
    geometry = initial['geometry']
    require(geometry['dpr'] == 1 and geometry['rowHeight'] == 16 and geometry['columnWidth'] == 1 and
            geometry['normal'] is True and geometry['firstCol'] == geometry['firstRow'] == 0 and
            geometry['rowName'] == 'ramp', 'Initialization geometry')
    expected_size = [geometry['width'], geometry['height']]
    require(same(expected_size,[1316,848]) and geometry.get('hoverLayer') is True, 'Original chart/layer required')
    require(all(type(n) is int and n>0 for n in expected_size) and same(expected_size,geometry['referenceSize']) and
            0 < expected_size[0] * expected_size[1] <= scenario['max_canvas_pixels'], 'Canvas budget')
    require(type(geometry.get('hoverLayer')) is bool and type(geometry.get('displayCount')) is int and geometry['displayCount']>0 and
            type(geometry.get('hoverLayerThreshold')) in (int,float) and math.isfinite(geometry['hoverLayerThreshold']) and
            geometry['hoverLayer'] is (geometry['displayCount']>geometry['hoverLayerThreshold']) and
            same(geometry.get('targetLayers'),[[dict(statisticIndex=x,hoverLayer=geometry['hoverLayer']) for x in (0,2)]]*2), 'Hover layer branch identity')
    sample_root = Path(scenario['sampler_root'])
    provenance = read(sample_root/'INPUT_PROVENANCE.json')
    require(result['expectedProvenance'] == {'path': str(sample_root/'INPUT_PROVENANCE.json'),
            'sha256': digest(sample_root/'INPUT_PROVENANCE.json')}, 'Expected provenance')
    require(initial['dataPath'] == provenance['files']['colors.h5']['originalPath'] and
            initial['dataSha256'] == provenance['files']['colors.h5']['sha256'], 'Input placement')
    context = result['sampler']
    require(context['unconfirmedPersistence'] is None and context['remoteCancellationProven'] is False, 'Unknown persistence')
    require(context['actions'] and all(a['status'] == 'RETURNED' for a in context['actions']), 'Incomplete observation action')
    objects, references = {}, {}
    root = out/'browser/evidence'
    for entry in context['journal']:
        ref = entry['ref']; p = Path(ref['path'])
        require(p.parent == root and p.resolve() == p and p.name.startswith('sample-') and p.suffix == '.json', 'Unowned evidence ref')
        require(p.stat().st_size <= scenario['max_raw_bytes'] == 24*1024*1024, 'Per-artifact resource cap')
        require(str(p) not in references and digest(p) == ref['sha256'], 'Duplicate or changed rawref')
        data = read(p)
        require(data['kind'] == entry['kind'], 'Journal kind mismatch')
        references[str(p)] = ref
        objects.setdefault(data['kind'], []).append(data)
    require(set(str(p) for p in root.iterdir()) == set(references), 'Unjournaled evidence')
    require(len(objects.get('raw', [])) == 3 and len(objects.get('neutral', [])) == 3 and
            len(objects.get('observation-record', [])) == 3 and len(objects.get('verdict', [])) == 3 and
            len(objects.get('configuration', [])) == 1 and len(references) == 13, 'Incomplete ordered capture')
    require([e['kind'] for e in context['journal']] == ['configuration', 'neutral', 'raw', 'observation-record', 'verdict',
            'raw', 'observation-record', 'verdict', 'neutral', 'raw', 'observation-record', 'verdict', 'neutral'], 'Capture order')
    for neutral in objects['neutral']:
        require(neutral['errors'] == [], 'Neutral capture errors')
        for side in ('actual', 'reference'):
            require(all(neutral[side][k] is False for k in ('hover', 'indicatorVisible', 'staleTarget')), 'Neutral not proven')
    by_kind = {k:[e['ref'] for e in context['journal'] if e['kind']==k] for k in objects}
    comparisons = []
    for index, (name, x, value, norm, label) in enumerate((('min',0,0,0,'0.0000'), ('max',2,100,1,'1.0000'), ('min',0,0,0,'0.0000'))):
        raw, record, verdict = objects['raw'][index], objects['observation-record'][index], objects['verdict'][index]
        require(raw['errors'] == [] and raw['scope'] == 'whole-statistics-chart-canvas' and
                same(raw['sizes'],[expected_size, expected_size]), 'Raw size or errors')
        target = {'seriesIndex': 2, 'statisticIndex': x, 'row': 0, 'statistic': name, 'rawValue': value, 'normalizedValue': norm}
        require(same(raw['target'],target) and same(record['target'],target) and same(record['index'],index) and same(verdict['index'],index), 'Target order')
        require(raw['previousTarget'] == (objects['raw'][index-1]['target'] if index else None), 'Previous target')
        arrays = []
        for phase in ('before','after'):
            require(len(raw['pixels'][phase]) == 2, 'RGBA sides')
            for text in raw['pixels'][phase]:
                b = base64.b64decode(text, validate=True)
                require(len(b) == expected_size[0]*expected_size[1]*4 and base64.b64encode(b).decode() == text, 'RGBA encoding or size')
                arrays.append(b)
        mismatch = [sum(a != b for a,b in zip(arrays[i],arrays[j])) for i,j in ((0,1),(0,2),(1,3))]
        require(mismatch == [0,0,0], 'RGBA difference or observer effect')
        require(same(raw['cache']['cacheBytes'],0) and same(raw['cache']['reuse'],0), 'Reference cache')
        require(isinstance(raw['scenes'],list) and len(raw['scenes'])==2, 'Two raw scenes required')
        for scene in raw['scenes']:
            require(same(scene['value'],[x,0,norm,value,-1,0]) and scene['uniqueTarget'] is True and
                    scene['hit'] is True and scene['eventTargetHit'] is True and scene['targetHovered'] is True and
                    scene['external'] is False, 'Raw target state')
            require(set(scene['indicator']) == {'symbol','label'}, 'Both indicator shapes required')
            require(scene['indicator']['label']['text'] == label, 'Independent precision4 label')
            require(scene['layers'] and all([l['width'],l['height']] == expected_size for l in scene['layers']), 'Layers')
            for shape in scene['indicator'].values():
                r = shape['rect']
                require(shape['invisible'] is False and shape['ignore'] is False and
                        r['x'] >= 0 and r['y'] >= 0 and r['width'] >= 0 and r['height'] >= 0 and
                        r['x']+r['width'] <= expected_size[0] and r['y']+r['height'] <= expected_size[1], 'Indicator clipping')
            if index == 1:
                require(scene['previousTarget']['hover'] is False and scene['previousTarget']['external'] is False, 'Old target state')
        require(verdict['transitionErrors'] == [] and verdict['verdict']['status'] == 'OBSERVATION_DATA_CONSISTENT_ONLY' and
                verdict['verdict']['errors'] == [], 'Sampler verdict')
        r=record['record']
        expected=dict(statistic=name,row='ramp',rawValue=value,normalizedValue=norm,formattedLabel=label,requireNeutralBefore=index!=1)
        previous_ref=by_kind['raw'][index-1] if index else None
        neutral_ref=by_kind['neutral'][0 if index==0 else 1] if index!=1 else None
        required=[by_kind['configuration'][0],by_kind['raw'][index]]+([previous_ref] if previous_ref else [])+([neutral_ref] if neutral_ref else [])
        require(same(r.get('target'),target) and same(r.get('expected'),expected) and r.get('rawRef')==by_kind['raw'][index] and
                r.get('configurationRef')==by_kind['configuration'][0] and r.get('previousRawRef')==previous_ref and
                r.get('neutralRef')==neutral_ref and r.get('evidence',{}).get('refs')==required, 'Exact record/ref/expected binding')
        require(r.get('expectedSemantics')=='PINNED_KNOWN' and r.get('expectedProvenance')==result['expectedProvenance'], 'Record provenance')
        require(same(r.get('pair'),dict(scope=raw['scope'],wholeCanvasMismatch=0,bitmapDimensionsEqual=True,indicatorBoundsWithinCanvas=True)), 'Record pixel counts')
        for side_i,side in enumerate(('actual','reference')):
            scene=r[side]
            before=objects['neutral'][0 if index==0 else 1][side] if index!=1 else {}
            after=dict(statistic=name,row='ramp',rawValue=value,normalizedValue=norm,formattedLabel=label,
                uniqueTarget=True,referenceInput='zrender-mousemove',actualInput='page.mouse',externalHighlight=False,
                targetHit=True,eventTargetHit=True,targetHovered=True,wholeCanvasMismatch=0,actualObserverChange=0,
                referenceObserverChange=0,referenceCacheBytes=0,referenceReuse=0)
            require(same(scene,dict(before=before,after=after)), 'Record scenes differ from raw')
            previous_indicator=objects['raw'][index-1]['scenes'][side_i]['indicator'] if index else None
            require(r['transition'][side]==dict(scope='label-replacement-and-element-state-only',oldTargetCleared=True,
                    currentLabelMatchesExpected=True,previousIndicator=previous_indicator,currentIndicator=raw['scenes'][side_i]['indicator'],
                    oldPixelRemnantsIndependentlyProven=False), 'Record transition binding')
        require(result['observation']['records'][index]==dict(index=index,target=target,verdict=verdict['verdict']), 'Collector record binding')
        comparisons.append({'target': name, 'mismatched_channels': mismatch, 'scope': raw['scope']})
    require(result['observation']['status'] == 'ISOLATED_MIN_MAX_OBSERVATIONS_ONLY' and
            len(result['observation']['records']) == 3, 'Collector incomplete')
    require(result['observation']['finalNeutral']==dict(objects['neutral'][-1],evidenceRef=by_kind['neutral'][-1]), 'Final neutral binding')
    return {'status': 'MINMAX_ZERO_DIFFERENCE_NOT_FULL_GATE', 'minmax_comparisons': comparisons,
            'rawrefs_verified': len(references), 'scene_geometry': geometry,
            'limitation': 'Original viewport and chart geometry only; whole canvas zero diff and element-state/label transition, not an independent proof of all old pixel remnants; cleanup separate'}
