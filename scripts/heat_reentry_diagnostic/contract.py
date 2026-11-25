"""Fixed same-max diagnostic contract and independent raw evidence inspection.

Imports no product module and starts no process. A diagnostic failure stays a
failure even when its two specifically approved classes allow later collection.
"""
import base64
import hashlib
import json
import os
from pathlib import Path

MODE = 'statistic-same-max-reentry-diagnostic'
SCHEMA = 'archvisual.heat-reentry-grant.v1'
CONTINUABLE = ['LEAVE_NEUTRAL_KNOWN_FALSE_CONDITIONS', 'SAME_MAX_REENTRY_RESTORATION']
BUNDLE_SHA256 = '42f8329d989b6f6539dd2b15bbdf0d82025762ac112fbb60dc57b27d7bcf3946'
BUDGET = {'absolute_total_seconds': 299, 'body_max_seconds': 90,
          'cleanup_reserve_seconds': 75, 'postcheck_reserve_seconds': 20,
          'linux_evidence_bytes': 128*1024**2, 'sampler_bytes': 80*1024**2,
          'controller_failure_reserve_bytes': 32*1024**2, 'supervisor_reserve_bytes': 16*1024**2,
          'single_raw_bytes': 24*1024**2, 'linux_owned_tree_rss_limit_bytes': 768*1024**2,
          'mac_owned_chrome_rss_limit_bytes': 2*1024**3, 'mac_profile_bytes': 100*1024**2,
          'mac_owned_logs_bytes': 8*1024**2, 'minimum_free_bytes_each_host': 512*1024**2,
          'node_max_old_space_size_mib': 512, 'rss_sample_interval_seconds': .25}
STAGES = ['first-entry', 'leave', 'same-max-reentry']
ACTIONS = [{'stage': 'before-chart', 'command': 'mouse.move', 'x': 10, 'y': 10, 'steps': 1},
           {'stage': 'first-entry', 'command': 'mouse.move', 'x': 1290, 'y': 100, 'steps': 1},
           {'stage': 'leave', 'command': 'mouse.move', 'x': 10, 'y': 10, 'steps': 1},
           {'stage': 'same-max-reentry', 'command': 'mouse.move', 'x': 1290, 'y': 100, 'steps': 1},
           {'stage': 'down', 'command': 'mouse.down', 'button': 'left'},
           {'stage': 'up-browser-generates-click', 'command': 'mouse.up', 'button': 'left'}]


def require(value, message):
    if not value:
        raise RuntimeError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_bytes())


def same(left, right):
    return json.dumps(left, sort_keys=True, allow_nan=False) == json.dumps(right, sort_keys=True, allow_nan=False)


def validate_scenario(grant, scenario):
    require(grant.get('schema') == SCHEMA and grant.get('mode') == scenario.get('mode') == MODE,
            'New diagnostic requires its exact distinct grant schema/mode')
    for field, expected in {'viewport': {'width': 1500, 'height': 900}, 'original_chart_size': [1316, 848],
                            'width': 1316, 'height': 848, 'device_scale_factor': 1, 'cell_pixels': 16,
                            'max_canvas_pixels': 1115968, 'pixel_tolerance': 0,
                            'approved_continuation_classes': CONTINUABLE,
                            'bundle_sha256': BUNDLE_SHA256}.items():
        require(same(scenario.get(field), expected), 'Scenario mismatch: '+field)
    for field, expected in {'total_output_budget_bytes': BUDGET['linux_evidence_bytes'],
                            'sampler_budget_bytes': BUDGET['sampler_bytes'],
                            'controller_failure_reserve_bytes': BUDGET['controller_failure_reserve_bytes'],
                            'supervisor_reserve_bytes': BUDGET['supervisor_reserve_bytes'],
                            'max_raw_bytes': BUDGET['single_raw_bytes']}.items():
        require(same(scenario.get(field), expected), 'Scenario resource mismatch: '+field)
    require(grant.get('approved_diagnostic_continuation_failure_classes') == CONTINUABLE,
            'Two exact failure continuations require explicit grant binding')
    require(grant.get('approved_diagnostic_continuation_after_neutral_fail') is True,
            'Continuation approval missing')
    require(grant.get('pixel_tolerance') == 0 and grant.get('attempts') == 1, 'Tolerance/attempt contract')
    require(grant.get('evidence_budget_bytes') == BUDGET['linux_evidence_bytes'], 'Evidence grant cap')
    cpus = grant.get('linux_cpu_ids')
    require(isinstance(cpus, list) and len(cpus) == 1 and type(cpus[0]) is int and cpus[0] >= 0,
            'Exactly one admitted Linux CPU required')
    budget = scenario.get('resource_budget')
    require(isinstance(budget, dict), 'Exact resource allocation missing')
    for field, expected in BUDGET.items():
        require(same(budget.get(field), expected), 'Resource allocation mismatch: '+field)
    require(budget.get('mac_cpu_hard_quota') is None and budget.get('mac_cpu_scheduling_capacity_requested') == 2,
            'Mac scheduling reservation is not an OS hard quota')
    require(scenario.get('resource_budget_sha256') == grant.get('resource_budget_sha256')
            and isinstance(grant.get('resource_budget_sha256'), str)
            and len(grant['resource_budget_sha256']) == 64, 'Resource budget pin mismatch')
    return scenario


def verify_manifest(manifest):
    require(manifest.get('mode') == MODE and manifest.get('not_general_reference') is True,
            'Not the new isolated diagnostic')
    require(manifest.get('sources') == {'dataviewer/static/js/echarts.min.js': BUNDLE_SHA256},
            'The single served source must be the approved library')
    require(manifest.get('formal_predicate_unchanged') is True, 'Predicate boundary missing')
    bindings = manifest.get('preserved_evidence')
    require(isinstance(bindings, dict) and set(bindings) == {'offline', 'formal_neutral_failure', 'proposal'},
            'Explicit old evidence bindings required')
    result = {}
    for name, binding in bindings.items():
        require(binding.get('not_runtime_pass') is True and isinstance(binding.get('files'), dict)
                and binding['files'], 'Historical evidence must not authorize execution')
        for path, digest in binding['files'].items():
            require(Path(path).is_absolute() and sha(path) == digest, 'Preserved evidence drift: '+path)
        result[name] = binding
    formal_results = [path for path in bindings['formal_neutral_failure']['files'] if path.endswith('/browser/result.json')]
    require(len(formal_results) == 1, 'One retained formal neutral failure required')
    formal = read(formal_results[0])
    require(formal.get('status') == 'FAIL' and formal.get('mode') == 'statistic-minmax-pointer'
            and formal.get('error', {}).get('message') == 'NEUTRAL_UNVERIFIED:actual', 'Historical neutral FAIL must remain FAIL')
    pins = manifest.get('maintained_source_pins')
    require(isinstance(pins, dict) and pins, 'Maintained runtime source pins missing')
    for path, digest in pins.items():
        require(Path(path).is_absolute() and sha(path) == digest, 'Maintained runtime source drift: '+path)
    return result


def decode_rgba(record, check=lambda: None):
    check()
    require(record.get('width') == 1316 and record.get('height') == 848
            and record.get('encoding') == 'base64-rgba-u8', 'Canvas encoding/geometry')
    data = base64.b64decode(record['data'], validate=True)
    check()
    require(len(data) == 4463872 and base64.b64encode(data).decode() == record['data'], 'Canonical full RGBA required')
    require(isinstance(record.get('layers'), list) and record['layers'], 'Canvas layer provenance missing')
    previous = None
    for layer in record['layers']:
        require(all(layer.get(k) == v for k, v in {'width': 1316, 'height': 848, 'x': 2, 'y': 39,
                'cssWidth': 1316, 'cssHeight': 848, 'transform': 'none', 'opacity': '1',
                'mixBlendMode': 'normal', 'filter': 'none', 'visibility': 'visible'}.items())
                and layer.get('display') != 'none', 'Unexpected Canvas layer geometry/style')
        require(type(layer.get('oid')) is int and type(layer.get('domIndex')) is int
                and type(layer.get('zIndex')) in (int, float), 'Unknown Canvas identity/order')
        order = layer['zIndex'], layer['domIndex']
        require(previous is None or previous < order, 'Canvas stacking order')
        previous = order
    return data


def _ref(root, ref, check=lambda: None):
    check()
    path = Path(ref['path'])
    if not path.is_absolute():
        path = root/path
    allowed_metadata = {f'{prefix}-{side}.json' for prefix in ('initial', 'side') for side in ('left', 'right')}
    allowed_metadata |= {f'judgment-{side}-{stage}.json' for side in ('left', 'right') for stage in STAGES}
    allowed_metadata |= {f'action-{side}-{stage}.json' for side in ('left', 'right') for stage in ('down', 'up-browser-generates-click')}
    allowed_raw = {f'{side}-{stage}.json' for side in ('left', 'right') for stage in STAGES}
    require(path.resolve() == path and path.is_file() and
            ((path.parent == root/'evidence' and path.name in allowed_raw) or
             (path.parent == root and path.name in allowed_metadata)), 'Unowned raw ref')
    require(type(ref.get('bytes')) is int and path.stat().st_size == ref['bytes'] <= BUDGET['single_raw_bytes'], 'Raw size/ref')
    require(sha(path) == ref.get('sha256'), 'Raw ref hash mismatch')
    data = read(path)
    check()
    return path, data


def _state(state):
    require(isinstance(state, dict) and state.get('errors') == [], 'State capture errors')
    require(all(type(state.get(k)) is bool for k in ('hover', 'indicatorVisible', 'staleTarget', 'externalHighlight')),
            'State must contain known boolean conditions')
    require(state['externalHighlight'] is False, 'External highlight is not this diagnostic')
    require(same(state.get('geometry'), {'x': 2, 'y': 39, 'width': 1316, 'height': 848, 'dpr': 1}), 'State geometry')
    require(same(state.get('statistic'), {'seriesId': 'heat-statistics', 'seriesIndex': 2,
                'dataIndex': 1, 'value': [2, 0, 1, 100, -1, 0], 'row': 'ramp'}), 'Independent ramp statistic')
    objects = [state.get('chartOid'), state.get('zrOid'), state.get('min', {}).get('oid'),
               state.get('max', {}).get('oid'), state.get('indicator', {}).get('symbolOid'),
               state.get('indicator', {}).get('labelOid')]
    require(all(type(value) is int and value > 0 for value in objects) and len(set(objects)) == 6,
            'Distinct positive chart/ZRender/element/indicator identities required')
    for role in ('min', 'max'):
        element = state[role]
        require(type(element.get('oid')) is int and element.get('role') == role and element.get('attached') is True and
                element.get('equalsInitial'+role.title()) is True and element.get('equalsCurrent'+role.title()) is True,
                'Element identity changed/unknown')
        other = 'Max' if role == 'min' else 'Min'
        require(element.get('equalsInitial'+other) is False and element.get('equalsCurrent'+other) is False,
                'Ambiguous min/max role')
        require(type(element.get('hover')) is bool, 'Unknown element hover')
        require(element['hover'] is bool(element.get('inHover') or element.get('hoverState') == 2
                                         or 'emphasis' in element.get('currentStates', [])), 'Element hover facts disagree')
        require(element.get('external') is False, 'External element highlight')
    require(state['staleTarget'] is bool(state.get('cache', {}).get('target')),
            'staleTarget differs from recorded event cache')
    indicator = state.get('indicator', {})
    require(all(type(indicator.get(key)) is bool for key in ('symbolInvisible', 'labelInvisible', 'symbolIgnore', 'labelIgnore'))
            and state['indicatorVisible'] is (not indicator['symbolInvisible'] or not indicator['labelInvisible']),
            'Indicator visibility facts disagree')
    return state


def _target(item, initial):
    return (isinstance(item, dict) and item.get('oid') == initial['max']['oid'] and
            item.get('role') == 'max' and item.get('attached') is True and
            item.get('equalsInitialMax') is True and item.get('equalsCurrentMax') is True)


def _events(events, stage, initial):
    require(isinstance(events, list) and 0 < len(events) <= 512, 'Events missing/oversized')
    for index, item in enumerate(events):
        require(item.get('index') == index and item.get('action') in [a['stage'] for a in ACTIONS]
                and item.get('channel') in ('dom', 'zrender', 'echarts'), 'Unknown event/action/order')
    native = [e for e in events if e['channel'] == 'dom']
    require(all(e.get('native', {}).get('isTrusted') is True for e in native), 'Untrusted native event')
    native_ids, roles = set(), {}
    known_types = {'pointerover', 'pointerout', 'pointermove', 'pointerdown', 'pointerup',
                   'mouseover', 'mouseout', 'mousemove', 'mousedown', 'mouseup', 'click'}
    for item in native:
        event = item['native']
        require(type(event.get('oid')) is int and event['oid'] > 0 and event['oid'] not in native_ids
                and event.get('type') == item['type'] and item['type'] in known_types, 'Native DOM event identity/type')
        native_ids.add(event['oid'])
        outside = item['action'] in ('before-chart', 'leave')
        require(event.get('clientX') == (10 if outside else 1290) and event.get('clientY') == (10 if outside else 100), 'Unplanned native coordinates')
        for key in ('target', 'relatedTarget'):
            target = event.get(key)
            if target is None and key == 'relatedTarget':
                continue
            require(isinstance(target, dict) and type(target.get('oid')) is int and target['oid'] > 0, 'DOM target identity')
            role = target.get('role')
            shapes = {'outside': ('DIV', 'outside'), 'chart-canvas': ('CANVAS', None),
                      'chart-host': ('DIV', 'chart'), 'owned-body': ('BODY', None), 'owned-html': ('HTML', None)}
            require(role in shapes and (target.get('nodeName'), target.get('id')) == shapes[role], 'Unknown DOM target role')
            require(role in ('outside', 'chart-canvas') or item['action'] == 'before-chart', 'Blank source allowed only before chart creation')
            if role != 'chart-canvas':
                require(target == initial.get('dom_roles', {}).get(role), 'Unregistered blank DOM identity')
            require(role not in roles or roles[role] == target['oid'], 'DOM role changed object')
            roles[role] = target['oid']
        destination, source = ('outside', 'chart-canvas') if outside else ('chart-canvas', 'outside')
        if item['type'].endswith('out'):
            require(item['action'] not in ('down', 'up-browser-generates-click') and
                    (event.get('relatedTarget') or {}).get('role') == destination, 'Unplanned out destination')
            allowed = ('chart-host', 'owned-body', 'owned-html') if item['action'] == 'before-chart' else (source,)
            require(event['target']['role'] in allowed, 'Unplanned out source')
        elif item['type'].endswith('over'):
            require(item['action'] not in ('down', 'up-browser-generates-click') and event['target']['role'] == destination, 'Unplanned over destination')
            allowed = ('chart-host', 'owned-body', 'owned-html', None) if item['action'] == 'before-chart' else (source,)
            require((event.get('relatedTarget') or {}).get('role') in allowed, 'Unplanned over source')
        else:
            require(event['target']['role'] == destination and event.get('relatedTarget') is None, 'Unplanned native destination')
        if item['type'].endswith('down'):
            require(item['action'] == 'down' and event.get('button') == 0 and event.get('buttons') == 1, 'Unplanned native down')
        if item['type'].endswith('up'):
            require(item['action'] == 'up-browser-generates-click' and event.get('button') == 0 and event.get('buttons') == 0, 'Unplanned native up')
        require(item['type'] != 'click' or item['action'] == 'up-browser-generates-click', 'Unexpected click stage')
    require(len(set(roles.values())) == len(roles), 'Aliased outside/canvas roles')
    relevant = [e for e in native if e['action'] == stage]
    expected = 'mousedown' if stage == 'down' else 'mouseup' if stage == 'up-browser-generates-click' else 'mousemove'
    outside = stage in ('before-chart', 'leave')
    x, y, role = (10, 10, 'outside') if outside else (1290, 100, 'chart-canvas')
    matches = [e for e in relevant if e.get('type') == expected and e['native'].get('clientX') == x
               and e['native'].get('clientY') == y and e['native'].get('target', {}).get('role') == role]
    require(len(matches) == 1, 'Real native action not uniquely observed: '+stage)
    require(matches[0]['native'].get('button') == 0
            and matches[0]['native'].get('buttons') == (1 if stage == 'down' else 0), 'Native mouse button state')
    if stage == 'before-chart':
        return
    zr = [e for e in events if e['channel'] == 'zrender' and e['action'] == stage]
    for item in zr:
        require(item.get('native', {}).get('isTrusted') is True and any(same(e['native'], item['native']) for e in native),
                'ZRender event not linked to trusted DOM input')
        require(item['type'] == 'globalout' or _target(item.get('target'), initial), 'ZRender target identity')
    if stage == 'leave':
        require(any(e['type'] == 'mouseout' and e['native']['target'].get('role') == 'chart-canvas'
                    and (e['native'].get('relatedTarget') or {}).get('role') == 'outside' for e in relevant), 'No actual DOM leave')
        require(any(e['type'] == 'mouseout' for e in zr) and any(e['type'] == 'globalout' for e in zr), 'No ZRender leave')
        require([e['type'] for e in zr] == ['mouseout', 'globalout'], 'ZRender leave order')
    else:
        require(any(e['type'] == expected for e in zr), 'Missing ZRender action')
        if stage in ('first-entry', 'same-max-reentry'):
            require(any(e['type'] == 'mouseover' and e['native']['target'].get('role') == 'chart-canvas'
                        and (e['native'].get('relatedTarget') or {}).get('role') == 'outside' for e in relevant), 'No real reentry')
            if stage == 'first-entry':
                require([e['type'] for e in zr] == ['mousemove', 'mouseover'], 'First-entry ZRender order')
            else:
                require([e['type'] for e in zr] in (['mousemove'], ['mousemove', 'mouseover']), 'Same-max reentry order')
        if stage == 'down':
            require([e['type'] for e in zr] == ['mousedown'], 'ZRender down order')
    if stage == 'up-browser-generates-click':
        click = [e for e in relevant if e['type'] == 'click']
        require(len(click) == 1 and click[0]['index'] > matches[0]['index'] and click[0]['native'].get('button') == 0
                and click[0]['native'].get('buttons') == 0
                and click[0]['native']['target']['oid'] == matches[0]['native']['target']['oid']
                and click[0]['native'].get('clientX') == 1290 and click[0]['native'].get('clientY') == 100,
                'Native up/click chain')
        require(len([e for e in zr if e['type'] == 'click']) == 1, 'ZRender click count')
        require([e['type'] for e in zr] == ['mouseup', 'click'], 'ZRender up/click order')


def validate_actions(actions, started, ended):
    require(isinstance(actions, list) and [a.get('action') for a in actions] == ACTIONS,
            'Exact six real mouse commands required')
    previous_end = started
    for action in actions:
        require(type(action.get('started_epoch_ms')) is int and type(action.get('completed_epoch_ms')) is int
                and previous_end <= action['started_epoch_ms'] <= action['completed_epoch_ms'] <= ended, 'Action time order')
        previous_end = action['completed_epoch_ms']
    return previous_end


def require_event_prefix(previous, current):
    require(isinstance(previous, list) and isinstance(current, list) and len(current) >= len(previous)
            and same(current[:len(previous)], previous), 'Cumulative event history changed')


def inspect_candidate(manifest, out, browser_exit, check=lambda: None):
    """Read complete originals, recompute pixels; never promote partial capture.

    A fatal/incomplete controller result is returned as FAIL, not interpreted as
    a known behavior exception. Complete records must satisfy the raw contract.
    """
    root = Path(out)/'browser'
    check()
    result = read(root/'result.json')
    require(result.get('schema') == 'archvisual.heat-reentry-result.v1' and result.get('mode') == manifest.get('mode') == MODE,
            'Controller schema/mode mismatch')
    require(browser_exit in (0, 1), 'Unexpected controller exit')
    references, records = {}, {}
    for ref in result.get('refs', []):
        path, record = _ref(root, ref, check)
        require(str(path) not in references, 'Repeated evidence ref')
        references[str(path)] = ref
        records[path.name] = record
    raw_refs = [ref for p, ref in references.items() if Path(p).parent == root/'evidence']
    metadata_refs = [ref for p, ref in references.items() if Path(p).parent == root]
    require(result.get('raw_refs') == raw_refs and result.get('metadata_refs') == metadata_refs, 'Raw/metadata partition binding')
    require(sum(ref['bytes'] for ref in raw_refs) <= BUDGET['sampler_bytes'] - 1024**2, 'Sampler evidence reserve')
    require(all(ref['bytes'] <= 1024**2 for ref in metadata_refs)
            and sum(ref['bytes'] for ref in metadata_refs)+(root/'result.json').stat().st_size <= BUDGET['controller_failure_reserve_bytes'], 'Controller evidence cap')
    require(set(str(p) for p in (root/'evidence').iterdir()) == {p for p in references if Path(p).parent == root/'evidence'}, 'Unreferenced evidence file')
    if result.get('fatal_error') is not None or result.get('acquisition_complete') is not True:
        require(browser_exit == 1, 'Incomplete/fatal capture cannot return zero')
        return {'mode': MODE, 'status': 'FAIL', 'acquisition_complete': False,
                'diagnostic_failures': result.get('diagnostic_failures', []),
                'fatal_error': result.get('fatal_error') or {'message': 'Incomplete acquisition'},
                'rawrefs_verified': len(references)}
    require(len(references) == 20, 'Exact six raw and fourteen metadata originals required')
    require(result.get('pixel_tolerance') == 0 and result.get('not_full_gate') is True
            and result.get('formal_neutral_pass') is False and result.get('cancellation_proven') is False, 'Diagnostic boundary')
    require(all(type(result.get(key)) is int for key in ('started_epoch_ms', 'ended_epoch_ms', 'body_deadline_epoch_ms'))
            and result['started_epoch_ms'] <= result['ended_epoch_ms'] <= result['body_deadline_epoch_ms']
            <= result['started_epoch_ms']+90000 and result.get('raw_exit') == browser_exit, 'Bounded body/raw exit')
    require(result.get('scenario_sha256') == manifest.get('scenario_sha256'), 'Scenario result binding')
    require(result.get('manifest_sha256') == sha(Path(out)/'PREPARATION_MANIFEST.json'), 'Manifest result binding')
    expected_sources = {'dataviewer/static/js/echarts.min.js': BUNDLE_SHA256,
                        'scripts/heat_minmax_diagnostic/sampler/collector.cjs': manifest['wrappers']['sampler/collector.cjs']}
    for name in ('controller.cjs', 'page_fixture.cjs'):
        expected_sources['scripts/heat_reentry_diagnostic/'+name] = manifest['reentry_sources'][str(Path(manifest['source_root'])/'scripts/heat_reentry_diagnostic'/name)]
    require(result.get('source_pins') == expected_sources, 'Actual controller source binding')
    pixels, states, recomputed = {}, {}, []
    require(set(result.get('sides', {})) == {'left', 'right'}, 'Exactly two side records')
    by_name = {Path(path).name: ref for path, ref in references.items()}
    last_side_end = result['started_epoch_ms']
    for side in ('left', 'right'):
        check()
        evidence = records[f'side-{side}.json']
        initial = evidence['initial']['state']
        _state(initial)
        require(records[f'initial-{side}.json'] == evidence['initial'], 'Initial state ref binding')
        require(evidence['initial'].get('side') == side and evidence['initial'].get('renderer') == 'canvas'
                and evidence['initial'].get('versions') == {'echarts': '5.5.0', 'zrender': '5.5.0'}, 'Initial library/render identity')
        option = evidence['initial']['option']
        require([s.get('id') for s in option['series']] == ['heat-values', 'heat-missing', 'heat-statistics', 'heat-statistics-missing']
                and option['series'][2]['data'] == [[0, 0, 0, 0, -1, 0], [2, 0, 1, 100, -1, 0]]
                and all(s['data'] == [] for i, s in enumerate(option['series']) if i != 2)
                and option['visualMap'].get('precision') == 4 and option.get('animation') is False, 'Exact two-point ramp initialization')
        actions = evidence.get('actions', [])
        last_side_end = validate_actions(actions, last_side_end, result['ended_epoch_ms'])
        expected_raw_refs = [by_name[f'{side}-{stage}.json'] for stage in STAGES]
        require(evidence.get('refs') == expected_raw_refs and result['sides'][side] ==
                {'ref': by_name[f'side-{side}.json'], 'actions': actions, 'refs': expected_raw_refs}, 'Side journal/ref binding')
        previous_events = []
        for stage in STAGES:
            check()
            raw = records[f'{side}-{stage}.json']
            require(raw.get('schema') == 'archvisual.heat-reentry-raw.v1' and raw.get('side') == side
                    and raw.get('checkpoint') == stage and raw.get('errors') == [], 'Raw identity/errors')
            require(raw.get('clicks') == [], 'Click occurred before the approved down/up stage')
            require_event_prefix(previous_events, raw.get('events'))
            previous_events = raw['events']
            before, after = _state(raw['state_before']), _state(raw['state_after'])
            for key in ('chartOid', 'zrOid'):
                require(before[key] == initial[key], 'Initial instance identity')
            require(before.get('dom_roles') == initial.get('dom_roles'), 'Initial blank DOM identity')
            for role in ('min', 'max'):
                require(before[role]['oid'] == initial[role]['oid'], 'Initial element identity')
            for key in ('symbolOid', 'labelOid'):
                require(before['indicator'][key] == initial['indicator'][key], 'Initial indicator identity')
            require(same(before, after), 'Observer state mutation')
            observed = dict(raw['observed']); observed.pop('hit', None)
            baseline = dict(before); baseline.pop('hit', None)
            require(same(observed, baseline), 'Hit observation changed state')
            a, b = decode_rgba(raw['rgba_before'], check), decode_rgba(raw['rgba_after'], check)
            require(a == b and same(raw['rgba_before']['layers'], raw['rgba_after']['layers']), 'Observer RGBA/layer instability')
            pixels[side, stage], states[side, stage] = a, before
            _events(raw['events'], 'before-chart', initial)
            _events(raw['events'], stage, initial)
            require(_target(raw['observed']['hit']['target'], initial) and _target(raw['observed']['hit']['topTarget'], initial), 'Unknown read-only hit')
            if stage == 'leave':
                require(all(before['cache'][k] is None or _target(before['cache'][k], initial) for k in ('target', 'topTarget')), 'Unknown leave cache')
                bad = [k for k in ('hover', 'indicatorVisible', 'staleTarget') if before[k] is not False]
                if bad:
                    recomputed.append({'side': side, 'class': CONTINUABLE[0], 'conditions': bad})
            else:
                require(all(_target(before['cache'].get(k), initial) for k in ('target', 'topTarget'))
                        and before['cache'].get('x') == 1288 and before['cache'].get('y') == 61, 'Unknown/non-max event cache')
                restored = before['max'].get('hover') is True and before['indicatorVisible'] is True and before['indicator'].get('text') == '1.0000'
                if stage == 'first-entry':
                    require(restored, 'Independent first-entry state failed')
                elif not restored or a != pixels[side, 'first-entry']:
                    recomputed.append({'side': side, 'class': CONTINUABLE[1]})
            judgment = records[f'judgment-{side}-{stage}.json']
            require(judgment.get('side') == side and judgment.get('checkpoint') == stage
                    and judgment.get('ref') == by_name[f'{side}-{stage}.json']
                    and all(judgment.get(key) is True for key in ('stable_rgba', 'known_identity', 'trusted_native_events')),
                    'Judgment/ref binding')
            relevant_class = CONTINUABLE[0] if stage == 'leave' else CONTINUABLE[1] if stage == 'same-max-reentry' else None
            failed_here = any(f['side'] == side and f['class'] == relevant_class for f in recomputed)
            failure = judgment.get('continued_failure')
            require((failure is None and not failed_here) or
                    (failed_here and isinstance(failure, dict) and failure.get('class') == relevant_class and failure.get('side') == side),
                    'Continued failure judgment differs from raw evidence')
        require(evidence.get('side') == side and len(evidence.get('actions', [])) == 6, 'Side/action count')
        final = evidence['final']
        _state(final['state'])
        require(final.get('errors') == [] and all(final['state'][k] == initial[k] for k in ('chartOid', 'zrOid'))
                and all(final['state'][role]['oid'] == initial[role]['oid'] for role in ('min', 'max')), 'Final instance identity')
        for stage in ('down', 'up-browser-generates-click'):
            _events(final['events'], stage, initial)
        down = records[f'action-{side}-down.json']
        _state(down['state']); _events(down['events'], 'down', initial)
        require_event_prefix(previous_events, down['events'])
        require(down.get('clicks') == [] and down.get('errors') == [], 'Click/error occurred before up')
        require(_target(down['state'].get('downTarget'), initial)
                and same(down['state'].get('downPoint'), [1288, 61]), 'Down snapshot target/point identity')
        up = records[f'action-{side}-up-browser-generates-click.json']
        require_event_prefix(down['events'], up.get('events'))
        require(up == final, 'Final observation differs from retained up/click snapshot')
        require(_target(final['state'].get('downTarget'), initial) and _target(final['state'].get('upTarget'), initial)
                and final['state'].get('downPoint') is None, 'Click post-dispatch target/reset identity')
        clicks = evidence['final']['clicks']
        require(len(clicks) == 1 and clicks[0].get('seriesIndex') == 2 and clicks[0].get('dataIndex') == 1
                and clicks[0].get('value') == [2, 0, 1, 100, -1, 0] and clicks[0].get('seriesId') == 'heat-statistics'
                and clicks[0].get('row') == 'ramp' and _target(clicks[0].get('target'), initial)
                and clicks[0].get('native', {}).get('isTrusted') is True
                and any(e['channel'] == 'dom' and e['type'] == 'click' and e['native']['oid'] == clicks[0]['native']['oid'] for e in final['events']),
                'Single max statistic click required')
        echarts = [e for e in final['events'] if e.get('channel') == 'echarts']
        require(len(echarts) == 1 and echarts[0].get('type') == 'click'
                and echarts[0].get('action') == 'up-browser-generates-click'
                and {k: v for k, v in echarts[0].items() if k not in ('channel', 'type', 'action', 'index')} == clicks[0],
                'Exact retained ECharts click binding')
        require(any(e['channel'] == 'dom' and e['type'] == 'click' and e['native'] == clicks[0]['native'] for e in final['events']),
                'ECharts click must retain the complete native event')
        for stage in STAGES:
            require(states[side, stage]['max']['oid'] == states[side, 'first-entry']['max']['oid']
                    and states[side, stage]['chartOid'] == states[side, 'first-entry']['chartOid']
                    and states[side, stage]['zrOid'] == states[side, 'first-entry']['zrOid'], 'Cross-checkpoint object changed')
    pair_differences = [stage for stage in STAGES if pixels['left', stage] != pixels['right', stage]]
    reported = result.get('diagnostic_failures')
    require(isinstance(reported, list), 'Failure ledger missing')
    require(all(item.get('class') in CONTINUABLE+['PAIR_PIXEL_MISMATCH_AFTER_ALL_ACTIONS'] for item in reported), 'Unknown complete failure class')
    # Compare class/side presence independently; extra findings remain failures.
    for finding in recomputed:
        require(any(item.get('class') == finding['class'] and item.get('side') == finding['side'] for item in reported),
                'Controller lost a known behavior failure')
    require(not pair_differences or any(item.get('class') == 'PAIR_PIXEL_MISMATCH_AFTER_ALL_ACTIONS' for item in reported), 'Controller lost pair pixel difference')
    for item in reported:
        if item['class'] in CONTINUABLE:
            require(any(f['class'] == item['class'] and f['side'] == item.get('side') for f in recomputed), 'Unsubstantiated continued failure')
        else:
            require(item.get('checkpoint') in pair_differences, 'Unsubstantiated pair pixel failure')
    require([c.get('checkpoint') for c in result.get('pixel_comparisons', [])] == STAGES, 'Pair comparison order')
    for comparison in result['pixel_comparisons']:
        stage = comparison['checkpoint']; a, b = pixels['left', stage], pixels['right', stage]
        require(comparison.get('left') == by_name[f'left-{stage}.json']
                and comparison.get('right') == by_name[f'right-{stage}.json'], 'Pair comparison raw ref binding')
        count, maximum = 0, 0
        for offset in range(0, len(a), 65536):
            check()
            left, right = a[offset:offset+65536], b[offset:offset+65536]
            if left != right:
                for x, y in zip(left, right):
                    if x != y:
                        count += 1
                        maximum = max(maximum, abs(x-y))
        require(comparison.get('different_channels') == count and comparison.get('maximum_channel_difference') == maximum
                and comparison.get('tolerance') == 0 and comparison.get('scope') == 'whole-chart-rgba-all-channels', 'Pair verdict differs from raw bytes')
    neutral = result.get('pair_neutral', {})
    require(neutral.get('called') == 1 and neutral.get('mapping') == {'actual': 'left', 'reference': 'right'}, 'Original neutral invocation mapping')
    first_bad_side = next((side for side in ('left', 'right') if any(states[side, 'leave'][k] is not False for k in ('hover', 'indicatorVisible', 'staleTarget'))), None)
    if first_bad_side:
        require((neutral.get('error') or {}).get('message') == 'NEUTRAL_UNVERIFIED:'+('actual' if first_bad_side == 'left' else 'reference'), 'Original neutral first exception lost')
    else:
        require(neutral.get('error') is None, 'Unexpected neutral failure')
    failed = bool(recomputed or pair_differences or reported)
    require(browser_exit == int(failed), 'Raw exit does not retain strict failures')
    check()
    return {'mode': MODE, 'status': 'REENTRY_DIAGNOSTIC_FAILED' if failed else 'REENTRY_DIAGNOSTIC_ZERO_DIFFERENCE',
            'acquisition_complete': True, 'diagnostic_failures': reported, 'fatal_error': None,
            'recomputed_behavior_failures': recomputed, 'pair_rgba_differences': pair_differences,
            'rawrefs_verified': len(references), 'not_full_gate': True}
