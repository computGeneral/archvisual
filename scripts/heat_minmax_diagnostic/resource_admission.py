"""Central resource declaration for this one independently configured diagnostic."""
import datetime

POLICY = {'python': 'caller-path', 'parent_python_lease': False,
          'resource_owner': 'central', 'release_lock': 'unchanged-release-only'}


def epoch(text):
    value = datetime.datetime.fromisoformat(text.replace('Z', '+00:00'))
    if value.tzinfo is None:
        raise RuntimeError('Resource bound requires timezone')
    return value.timestamp()


def validate_resources(execution, admission, grant):
    if execution.get('policy') != POLICY:
        raise RuntimeError('Independent PATH/central-resource policy mismatch')
    resources = admission.get('exclusive_resources', {})
    for key, expected in (('linux_host', grant['local_host']), ('mac_target', grant['target']),
                          ('tcp_ports', [18180, 19229]), ('window_id', grant['window_id']),
                          ('owner', grant['owner'])):
        if resources.get(key) != expected:
            raise RuntimeError('Central exclusive resource mismatch: '+key)
    for key in ('exclusive', 'user_chrome_protected', 'conflicting_release_excluded'):
        if resources.get(key) is not True:
            raise RuntimeError('Central resource declaration missing: '+key)
    if not (epoch(resources['valid_from_utc']) <= epoch(grant['not_before_utc']) <
            epoch(grant['not_after_utc']) <= epoch(resources['valid_until_utc'])):
        raise RuntimeError('Central exclusive resource interval does not cover the grant')
    # Declaration is bound by the fresh admission hash. It is not an OS lease or
    # proof that every system writer is controlled. Original live probes remain.
    return resources
