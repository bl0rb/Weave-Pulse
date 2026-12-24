import base64
import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from app.core.config import Settings

REPO_DIR = Path(__file__).resolve().parents[2]
CHART = REPO_DIR / 'deploy/charts/weave-pulse'
NAME = 'weave-pulse'
SECRET_A = 'a1b2c3d4' * 4
SECRET_B = 'e5f6a7b8' * 4
CREATED_SECRETS = {
    'secrets': {
        'create': True,
        'values': {
            'PULSE_SECRET_KEY': SECRET_A,
            'PULSE_UI_SESSION_SECRET': SECRET_B,
            'PULSE_POSTGRES_PASSWORD': 'db-password',
        },
    }
}
TARGET = {'tenant_id': 'acme', 'base_url': 'https://weave.example', 'token_env': 'WEAVE_TOKEN'}
EXTERNAL = {'postgresql': {'mode': 'external', 'external': {'host': 'db.example'}}}
CNPG = {'postgresql': {'mode': 'cnpg'}}

pytestmark = pytest.mark.skipif(shutil.which('helm') is None, reason='helm is not installed')


def _merge(*layers: dict) -> dict:
    merged: dict = {}
    for layer in layers:
        for key, value in layer.items():
            current = merged.get(key)
            nested = isinstance(value, dict)
            merged[key] = _merge(current if isinstance(current, dict) else {}, value) if nested else value
    return merged


def _run(*layers: dict, existing_secret: bool = True, release: str = NAME) -> subprocess.CompletedProcess:
    base = {'secrets': {'existingSecret': 'platform'}} if existing_secret else {}
    return subprocess.run(
        ['helm', 'template', release, str(CHART), '--namespace', 'pulse', '-f', '-'],
        input=yaml.safe_dump(_merge(base, *layers)), capture_output=True, text=True,
    )


def _render(*layers: dict, **options) -> dict[tuple[str, str], dict]:
    result = _run(*layers, **options)
    assert result.returncode == 0, result.stderr
    docs = [doc for doc in yaml.safe_load_all(result.stdout) if doc]
    rendered = {(doc['kind'], doc['metadata']['name']): doc for doc in docs}
    assert len(rendered) == len(docs)
    return rendered


def _failure(*layers: dict, **options) -> str:
    result = _run(*layers, **options)
    assert result.returncode != 0
    return result.stderr


def _pod(docs: dict, component: str) -> dict:
    return docs['Deployment', f'{NAME}-{component}']['spec']['template']['spec']


def _env(docs: dict, component: str) -> dict[str, dict]:
    entries = _pod(docs, component)['containers'][0]['env']
    names = [entry['name'] for entry in entries]
    assert len(names) == len(set(names))
    return {entry['name']: entry for entry in entries}


def _ref(entry: dict) -> dict:
    return entry['valueFrom']['secretKeyRef']


def _values(docs: dict, component: str) -> dict[str, str]:
    return {name: entry['value'] for name, entry in _env(docs, component).items() if 'value' in entry}


def test_default_release_runs_the_images_of_the_chart_version():
    docs = _render()
    assert {name for kind, name in docs if kind == 'Deployment'} == {
        f'{NAME}-{component}' for component in ('api', 'worker', 'frontend', 'postgres')
    }
    version = yaml.safe_load((CHART / 'Chart.yaml').read_text())['appVersion']
    images = {part: _pod(docs, part)['containers'][0]['image'] for part in ('api', 'worker', 'frontend')}
    assert images == {
        'api': f'ghcr.io/bl0rb/weave-pulse:{version}',
        'worker': f'ghcr.io/bl0rb/weave-pulse:{version}',
        'frontend': f'ghcr.io/bl0rb/weave-pulse-frontend:{version}',
    }
    assert not [name for kind, name in docs if kind in ('Ingress', 'Secret', 'HorizontalPodAutoscaler')]


def test_selectors_and_services_match_their_pods():
    docs = _render()
    for (kind, name), doc in docs.items():
        if kind == 'Deployment':
            labels = doc['spec']['template']['metadata']['labels']
            assert doc['spec']['selector']['matchLabels'] == {
                'app.kubernetes.io/name': NAME, 'app.kubernetes.io/instance': NAME,
                'app.kubernetes.io/component': name.removeprefix(f'{NAME}-'),
            }
            assert doc['spec']['selector']['matchLabels'].items() <= labels.items()
            if ('Service', name) in docs:
                service = docs['Service', name]['spec']
                assert service['selector'].items() <= labels.items()
                ports = {port['name'] for port in doc['spec']['template']['spec']['containers'][0]['ports']}
                assert {port['targetPort'] for port in service['ports']} <= ports


def test_every_pod_runs_unprivileged_without_an_api_token():
    docs = _render()
    for component in ('api', 'worker', 'frontend', 'postgres'):
        pod = _pod(docs, component)
        assert pod['automountServiceAccountToken'] is False
        assert pod['securityContext']['runAsNonRoot'] is True
        assert pod['containers'][0]['securityContext'] == {
            'allowPrivilegeEscalation': False, 'capabilities': {'drop': ['ALL']},
        }


def test_ports_and_probes_match_what_the_images_serve():
    docs = _render()
    for component, port, live, ready in (('api', 8000, '/live', '/health'), ('frontend', 3000, '/login', '/login')):
        container = _pod(docs, component)['containers'][0]
        assert container['ports'] == [{'name': 'http', 'containerPort': port, 'protocol': 'TCP'}]
        assert container['livenessProbe']['httpGet'] == {'path': live, 'port': 'http'}
        assert container['readinessProbe']['httpGet'] == {'path': ready, 'port': 'http'}
    assert _pod(docs, 'worker')['containers'][0]['args'] == ['python', '-m', 'app.worker']


def test_api_has_ten_minutes_to_migrate_before_liveness_applies():
    container = _pod(_render(), 'api')['containers'][0]
    startup = container['startupProbe']
    assert startup['httpGet'] == container['livenessProbe']['httpGet']
    assert startup['periodSeconds'] * startup['failureThreshold'] >= 600
    disabled = _render({'api': {'probes': {'startup': {'enabled': False}}}})
    assert 'startupProbe' not in _pod(disabled, 'api')['containers'][0]


def test_database_volume_outlives_the_release():
    claim = _render()['PersistentVolumeClaim', f'{NAME}-postgres']
    assert claim['metadata']['annotations'] == {'helm.sh/resource-policy': 'keep'}


def test_cnpg_cluster_and_its_backup_store_outlive_the_release():
    def annotations(cluster: dict, store: dict) -> list[dict]:
        plugin = {'enabled': True, 'destinationPath': 's3://backups/', 'objectStoreAnnotations': store}
        docs = _render(CNPG, {'postgresql': {'cnpg': {'annotations': cluster, 'barmanCloudPlugin': plugin}}})
        return [docs[kind, f'{NAME}-pg']['metadata']['annotations'] for kind in ('Cluster', 'ObjectStore')]

    keep = {'helm.sh/resource-policy': 'keep'}
    assert annotations({}, {}) == [keep, keep]
    assert annotations({'team': 'a'}, {'team': 'b'}) == [keep | {'team': 'a'}, keep | {'team': 'b'}]
    own = {'helm.sh/resource-policy': 'delete'}
    assert annotations(own, own) == [own, own]


def _pod_annotations(docs: dict) -> dict[str, dict | None]:
    return {
        name.removeprefix(f'{NAME}-'): doc['spec']['template']['metadata'].get('annotations')
        for (kind, name), doc in docs.items() if kind == 'Deployment'
    }


def test_changed_secret_values_restart_the_pods_that_read_them():
    first = _pod_annotations(_render(CREATED_SECRETS, existing_secret=False))
    changed = {'secrets': {'values': {'PULSE_SECRET_KEY': SECRET_B}}}
    second = _pod_annotations(_render(CREATED_SECRETS, changed, existing_secret=False))
    relabeled = {'global': {'commonLabels': {'team': 'a'}}}
    assert _pod_annotations(_render(CREATED_SECRETS, relabeled, existing_secret=False)) == first
    assert first['postgres'] is None and second['postgres'] is None
    for component in ('api', 'worker', 'frontend'):
        assert set(first[component]) == {'checksum/secrets'}
        assert first[component] != second[component]
    assert set(_pod_annotations(_render()).values()) == {None}


def test_secret_checksum_keeps_other_pod_annotations():
    layer = {'global': {'podAnnotations': {'team': 'a'}}, 'api': {'podAnnotations': {'scrape': 'true'}}}
    annotations = _pod_annotations(_render(CREATED_SECRETS, layer, existing_secret=False))
    assert set(annotations['api']) == {'checksum/secrets', 'team', 'scrape'}
    assert set(annotations['worker']) == {'checksum/secrets', 'team'}


def test_password_is_declared_before_the_url_that_expands_it():
    docs = _render()
    for component in ('api', 'worker'):
        names = list(_env(docs, component))
        assert names.index('PULSE_POSTGRES_PASSWORD') < names.index('PULSE_DATABASE_URL')
        assert _values(docs, component)['PULSE_DATABASE_URL'] == (
            f'postgresql+psycopg://pulse:$(PULSE_POSTGRES_PASSWORD)@{NAME}-postgres:5432/pulse'
        )


def test_each_secret_reaches_only_the_pods_that_need_it():
    docs = _render({'weaveTargets': {'main': TARGET}})
    refs = {
        component: {_ref(entry)['key'] for entry in _env(docs, component).values() if 'valueFrom' in entry}
        for component in ('api', 'worker', 'frontend', 'postgres')
    }
    sources = {
        _ref(entry)['name'] for component in refs for entry in _env(docs, component).values() if 'valueFrom' in entry
    }
    assert sources == {'platform'}
    assert refs == {
        'api': {'PULSE_SECRET_KEY', 'PULSE_POSTGRES_PASSWORD'},
        'worker': {'PULSE_SECRET_KEY', 'PULSE_POSTGRES_PASSWORD', 'WEAVE_TOKEN'},
        'frontend': {'PULSE_UI_SESSION_SECRET'},
        'postgres': {'PULSE_POSTGRES_PASSWORD'},
    }


def test_operator_limits_match_the_built_in_defaults():
    config = yaml.safe_load((CHART / 'values.yaml').read_text())['config']['pulse']
    for variable, value in config.items():
        default = Settings.model_fields[variable.removeprefix('PULSE_').lower()].default
        assert type(default)(json.loads(value)) == default


def test_config_values_keep_their_text():
    docs = _render({'config': {'pulse': {
        'PULSE_MAX_REQUEST_BODY_BYTES': 8388608, 'PULSE_WORKER_POLL_INTERVAL_SECONDS': 0.5, 'PULSE_APP_NAME': 'a$(B)',
        'PULSE_API_DOCS_ENABLED': True,
    }}})
    values = _values(docs, 'worker')
    assert values['PULSE_MAX_REQUEST_BODY_BYTES'] == '8388608'
    assert values['PULSE_WORKER_POLL_INTERVAL_SECONDS'] == '0.5'
    assert values['PULSE_APP_NAME'] == 'a$$(B)'
    assert values['PULSE_API_DOCS_ENABLED'] == 'true'


@pytest.mark.parametrize('section, name', [
    ('pulse', 'PULSE_SECRET_KEY'), ('pulse', 'PULSE_DATABASE_URL'), ('pulse', 'PULSE_WEAVE_TARGETS'),
    ('frontend', 'PULSE_UI_SESSION_SECRET'), ('frontend', 'PULSE_API_BASE_URL'),
])
def test_variables_the_chart_sets_are_rejected_in_config(section, name):
    message = _failure({'config': {section: {name: 'hidden-value'}}})
    assert f'config.{section}.{name}' in message
    assert 'hidden-value' not in message


def test_weave_targets_are_accepted_by_the_application():
    target = TARGET | {'timeout_seconds': 900, 'min_interval_ms': 250, 'allow_unmarked': True}
    docs = _render({'weaveTargets': {'main': target}})
    for component in ('api', 'worker'):
        targets = json.loads(_values(docs, component)['PULSE_WEAVE_TARGETS'])
        assert Settings(weave_targets=targets).weave_targets == {
            'main': TARGET | {'timeout_seconds': '900', 'min_interval_ms': '250', 'allow_unmarked': True}
        }
    assert _ref(_env(docs, 'worker')['WEAVE_TOKEN']) == {'name': 'platform', 'key': 'WEAVE_TOKEN', 'optional': True}


@pytest.mark.parametrize('change, field', [
    ({'tenant_id': None}, 'tenant_id'), ({'base_url': ''}, 'base_url'), ({'token_env': None}, 'token_env'),
    ({'token_env': 'PULSE_SECRET_KEY'}, 'token_env'), ({'token_env': 'PULSE_MIN_GROUP_SIZE'}, 'token_env'),
])
def test_incomplete_weave_targets_fail(change, field):
    assert f'weaveTargets.main.{field}' in _failure({'weaveTargets': {'main': TARGET | change}})


def test_created_secret_holds_exactly_the_required_values():
    layer = _merge(CREATED_SECRETS, {
        'weaveTargets': {'main': TARGET}, 'secrets': {'values': {'WEAVE_TOKEN': 'target-token'}},
    })
    docs = _render(layer, existing_secret=False)
    data = docs['Secret', f'{NAME}-secrets']['data']
    assert {key: base64.b64decode(value).decode() for key, value in data.items()} == layer['secrets']['values']
    assert _ref(_env(docs, 'api')['PULSE_SECRET_KEY'])['name'] == f'{NAME}-secrets'


@pytest.mark.parametrize('values, expected', [
    ({'PULSE_SECRET_KEY': None}, 'PULSE_SECRET_KEY'),
    ({'PULSE_SECRET_KEY': 'too-short-value'}, 'PULSE_SECRET_KEY'),
    ({'PULSE_POSTGRES_PASSWORD': 'p@ss/word'}, 'PULSE_POSTGRES_PASSWORD'),
    ({'PULSE_POSTGRES_PASSWORD': 1234567}, 'String'),
    ({'PULSE_SECRET_KEYS': 'unknown-value'}, 'kein Dienst'),
])
def test_unusable_secret_values_fail_without_printing_them(values, expected):
    message = _failure(_merge(CREATED_SECRETS, {'secrets': {'values': values}}), existing_secret=False)
    assert expected in message
    for value in [*CREATED_SECRETS['secrets']['values'].values(), *values.values()]:
        assert value is None or str(value) not in message


def test_exactly_one_secret_source_is_required():
    message = _failure(existing_secret=False)
    for name in ('PULSE_SECRET_KEY', 'PULSE_UI_SESSION_SECRET', 'PULSE_POSTGRES_PASSWORD'):
        assert name in message
    assert 'secrets.create' in _failure(CREATED_SECRETS)


def test_external_database_is_reached_over_verified_tls():
    docs = _render(EXTERNAL)
    assert ('Deployment', f'{NAME}-postgres') not in docs
    assert not [name for kind, name in docs if kind == 'NetworkPolicy']
    assert _values(docs, 'api')['PULSE_DATABASE_URL'].endswith(
        '@db.example:5432/pulse?sslmode=verify-full&sslrootcert=/etc/ssl/certs/ca-certificates.crt'
    )
    assert 'postgresql.external.host' in _failure({'postgresql': {'mode': 'external'}})
    assert 'sslMode' in _failure(_merge(EXTERNAL, {'postgresql': {'external': {'sslMode': 'disable'}}}))


def test_external_database_and_user_may_contain_hyphens():
    docs = _render(_merge(EXTERNAL, {'postgresql': {'database': 'weave-pulse', 'user': 'pulse-app'}}))
    url = _values(docs, 'api')['PULSE_DATABASE_URL']
    assert url.startswith('postgresql+psycopg://pulse-app:$(PULSE_POSTGRES_PASSWORD)@db.example:5432/weave-pulse?')


def test_private_ca_is_mounted_where_the_url_points():
    docs = _render(_merge(EXTERNAL, {'postgresql': {'external': {'caSecret': {'name': 'db-ca'}}}}))
    for component in ('api', 'worker'):
        pod = _pod(docs, component)
        mount = pod['containers'][0]['volumeMounts'][0]
        assert f'sslrootcert={mount["mountPath"]}/ca.crt' in _values(docs, component)['PULSE_DATABASE_URL']
        assert pod['volumes'][0]['name'] == mount['name']
        assert pod['volumes'][0]['secret']['secretName'] == 'db-ca'


def test_cnpg_uses_the_password_the_operator_creates():
    docs = _render(CNPG)
    cluster = docs['Cluster', f'{NAME}-pg']['spec']
    assert (cluster['bootstrap']['initdb']['database'], cluster['bootstrap']['initdb']['owner']) == ('pulse', 'pulse')
    assert cluster['postgresql']['parameters']['max_connections'] == '100'
    for component in ('api', 'worker'):
        assert _ref(_env(docs, component)['PULSE_POSTGRES_PASSWORD']) == {'name': f'{NAME}-pg-app', 'key': 'password'}
        assert f'@{NAME}-pg-rw:5432/pulse' in _values(docs, component)['PULSE_DATABASE_URL']
    own = _render(_merge(CNPG, {'postgresql': {'cnpg': {'bootstrap': {'initdb': {'secret': {'name': 'owner'}}}}}}))
    assert own['Cluster', f'{NAME}-pg']['spec']['bootstrap']['initdb']['secret'] == {'name': 'owner'}
    assert _ref(_env(own, 'api')['PULSE_POSTGRES_PASSWORD'])['name'] == 'owner'


def test_cnpg_backup_needs_a_destination():
    plugin = {'enabled': True, 'destinationPath': 's3://backups/'}
    docs = _render(_merge(CNPG, {'postgresql': {'cnpg': {'barmanCloudPlugin': plugin}}}))
    cluster = docs['Cluster', f'{NAME}-pg']['spec']
    assert cluster['plugins'][0]['parameters']['barmanObjectName'] == f'{NAME}-pg'
    assert docs['ObjectStore', f'{NAME}-pg']['spec']['configuration']['destinationPath'] == 's3://backups/'
    assert docs['ScheduledBackup', f'{NAME}-pg']['spec']['cluster'] == {'name': f'{NAME}-pg'}
    message = _failure(_merge(CNPG, {'postgresql': {'cnpg': {'barmanCloudPlugin': {'enabled': True}}}}))
    assert 'destinationPath' in message


def _recovery(recovery: dict, plugin: dict | None = None, **bootstrap) -> dict:
    cnpg = {'bootstrap': {'recovery': recovery} | bootstrap, 'barmanCloudPlugin': plugin or {}}
    return _merge(CNPG, {'postgresql': {'cnpg': cnpg}})


def test_cnpg_cluster_is_recovered_from_a_backup():
    plugin = {'enabled': True, 'destinationPath': 's3://backups/', 'serverName': 'second'}
    cluster = _render(_recovery({'serverName': f'{NAME}-pg'}, plugin))['Cluster', f'{NAME}-pg']['spec']
    assert cluster['bootstrap'] == {'recovery': {'source': 'origin', 'database': 'pulse', 'owner': 'pulse'}}
    assert cluster['externalClusters'] == [{'name': 'origin', 'plugin': {
        'name': 'barman-cloud.cloudnative-pg.io',
        'parameters': {'barmanObjectName': f'{NAME}-pg', 'serverName': f'{NAME}-pg'},
    }}]
    assert cluster['plugins'][0]['parameters']['serverName'] == 'second'


def test_cnpg_recovery_accepts_another_store_a_target_time_and_an_own_password():
    recovery = {'objectStoreName': 'old-store', 'serverName': 'old', 'targetTime': '2026-12-22T10:00:00Z'}
    docs = _render(_recovery(recovery, initdb={'secret': {'name': 'owner'}}))
    cluster = docs['Cluster', f'{NAME}-pg']['spec']
    assert cluster['bootstrap'] == {'recovery': {
        'source': 'origin', 'database': 'pulse', 'owner': 'pulse', 'secret': {'name': 'owner'},
        'recoveryTarget': {'targetTime': '2026-12-22T10:00:00Z'},
    }}
    assert cluster['externalClusters'][0]['plugin']['parameters'] == {
        'barmanObjectName': 'old-store', 'serverName': 'old',
    }
    assert _ref(_env(docs, 'api')['PULSE_POSTGRES_PASSWORD'])['name'] == 'owner'


def test_cnpg_without_recovery_starts_with_an_empty_database():
    cluster = _render(CNPG)['Cluster', f'{NAME}-pg']['spec']
    assert set(cluster['bootstrap']) == {'initdb'}
    assert 'externalClusters' not in cluster


@pytest.mark.parametrize('recovery, plugin, expected', [
    ({'targetTime': '2026-12-22T10:00:00Z'}, {}, 'recovery.serverName'),
    ({'serverName': 'old'}, {}, 'recovery.objectStoreName'),
    ({'serverName': f'{NAME}-pg'}, {'enabled': True}, 'barmanCloudPlugin.serverName'),
    ({'serverName': 'old'}, {'enabled': True, 'serverName': 'old'}, 'barmanCloudPlugin.serverName'),
])
def test_cnpg_recovery_that_cannot_work_fails(recovery, plugin, expected):
    if plugin:
        plugin = plugin | {'destinationPath': 's3://backups/'}
    assert expected in _failure(_recovery(recovery, plugin))


@pytest.mark.parametrize('url', ['pulse.example.com', 'pulse.example.com:443', 'ftp://pulse.example.com', 'https://'])
def test_public_address_without_http_scheme_fails(url):
    assert 'PULSE_UI_BASE_URL' in _failure({'config': {'frontend': {'PULSE_UI_BASE_URL': url}}})


@pytest.mark.parametrize('url', ['', None, 'http://localhost:3090', 'https://pulse.example', 'HTTPS://pulse.test/x'])
def test_public_address_is_optional_and_passed_through(url):
    values = _values(_render({'config': {'frontend': {'PULSE_UI_BASE_URL': url}}}), 'frontend')
    assert values.get('PULSE_UI_BASE_URL') == url


def test_only_api_and_worker_reach_the_bundled_database():
    docs = _render()
    policy = docs['NetworkPolicy', f'{NAME}-postgres']['spec']
    callers = {
        peer['podSelector']['matchLabels']['app.kubernetes.io/component'] for peer in policy['ingress'][0]['from']
    }
    assert callers == {'api', 'worker'}
    assert policy['podSelector'] == docs['Deployment', f'{NAME}-postgres']['spec']['selector']
    assert policy['ingress'][0]['ports'] == [{'port': 'postgres', 'protocol': 'TCP'}]
    assert policy['policyTypes'] == ['Ingress']


def test_ingress_publishes_only_the_public_paths():
    docs = _render({'ingress': {
        'frontend': {'enabled': True, 'hosts': [{'host': 'pulse.example'}]},
        'api': {'enabled': True, 'hosts': [{'host': 'pulse-api.example'}]},
    }})
    paths = {
        name: [(path['path'], path['pathType']) for path in doc['spec']['rules'][0]['http']['paths']]
        for (kind, name), doc in docs.items() if kind == 'Ingress'
    }
    assert paths == {
        f'{NAME}-frontend': [('/', 'Prefix')], f'{NAME}-api': [('/v1', 'Prefix'), ('/health', 'Exact')],
    }
    for name in paths:
        assert docs['Ingress', name]['metadata']['annotations']['nginx.ingress.kubernetes.io/proxy-body-size'] == '8m'


@pytest.mark.parametrize('layer, expected', [
    ({'ingress': {'api': {'enabled': True}}}, 'ingress.api.hosts'),
    ({'ingress': {key: {'enabled': True, 'hosts': [{'host': 'same.example'}]} for key in ('api', 'frontend')}}, 'same'),
    ({'api': {'enabled': False}}, 'internalUrls.api'),
    ({'autoscaling': {'api': {'enabled': True, 'maxReplicas': 9}}}, 'Verbindungsbudget'),
    ({'api': {'replicas': 5}}, 'Verbindungsbudget'),
    ({'autoscaling': {'api': {'enabled': True}}, 'api': {'resources': {'requests': {'cpu': None}}}}, 'requests.cpu'),
    ({'api': {'preStopSleepSeconds': 60}}, 'preStopSleepSeconds'),
    ({'postgresql': {'mode': 'other'}}, 'postgresql.mode'),
    ({'postgresql': {'user': 'pulse-app'}}, 'postgresql.user'),
    (_merge(EXTERNAL, {'postgresql': {'user': 'pulse@app'}}), 'postgresql.user'),
    ({'worker': {'enabled': False}, 'weaveTargets': {'main': {'base_url': 'https://w'}}}, 'weaveTargets.main.tenant'),
])
def test_configurations_that_cannot_work_fail(layer, expected):
    assert expected in _failure(layer)


def test_autoscaling_owns_the_replicas_and_adds_a_disruption_budget():
    docs = _render({'autoscaling': {key: {'enabled': True} for key in ('api', 'worker', 'frontend')}})
    for component in ('api', 'worker', 'frontend'):
        name = f'{NAME}-{component}'
        assert 'replicas' not in docs['Deployment', name]['spec']
        assert docs['HorizontalPodAutoscaler', name]['spec']['scaleTargetRef']['name'] == name
        selector = docs['PodDisruptionBudget', name]['spec']['selector']['matchLabels']
        assert selector == docs['Deployment', name]['spec']['selector']['matchLabels']


def test_frontend_alone_needs_no_database():
    disabled = {'api': {'enabled': False}, 'worker': {'enabled': False}}
    layer = _merge(CREATED_SECRETS, disabled, {
        'postgresql': {'mode': 'external'}, 'internalUrls': {'api': 'https://pulse-api.example'},
    })
    layer['secrets']['values'] = {'PULSE_UI_SESSION_SECRET': SECRET_B}
    docs = _render(layer, existing_secret=False)
    assert {name for kind, name in docs if kind == 'Deployment'} == {f'{NAME}-frontend'}
    assert _values(docs, 'frontend')['PULSE_API_BASE_URL'] == 'https://pulse-api.example'


def test_other_release_names_stay_consistent():
    docs = _render(release='quality')
    assert ('Service', 'quality-weave-pulse-api') in docs
    env = docs['Deployment', 'quality-weave-pulse-frontend']['spec']['template']['spec']['containers'][0]['env']
    assert {'name': 'PULSE_API_BASE_URL', 'value': 'http://quality-weave-pulse-api:8000'} in env


@pytest.mark.parametrize('length', [36, 49, 50, 53])
@pytest.mark.parametrize('mode', ['bundled', 'cnpg'])
def test_long_release_names_stay_distinct_and_valid(length, mode):
    public = {key: {'enabled': True, 'hosts': [{'host': f'{key}.example'}]} for key in ('api', 'frontend')}
    layer = _merge(CREATED_SECRETS, {'postgresql': {'mode': mode}, 'ingress': public})
    if mode == 'cnpg':
        layer['secrets']['values'].pop('PULSE_POSTGRES_PASSWORD')
    docs = _render(layer, existing_secret=False, release='r' * length)
    assert max(len(name) for _, name in docs) <= 63
    assert len([name for kind, name in docs if kind == 'Deployment']) == (4 if mode == 'bundled' else 3)
    assert all(len(name) <= 50 for kind, name in docs if kind == 'Cluster')
