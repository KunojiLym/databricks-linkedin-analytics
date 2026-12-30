"""Check writer reachability and execute actual notebook configuration guards."""
import ast
import json
from pathlib import Path
import re
from types import SimpleNamespace

import pytest
import yaml

BASE = Path(__file__).resolve().parents[2]
JOBS = yaml.safe_load((BASE/'resources/jobs.yml').read_text(encoding='utf-8'))['resources']['jobs']
CENTRAL = 'linkedin_transformation'


def ancestors(tasks, name, seen=None):
    seen = set() if seen is None else set(seen)
    assert name not in seen, 'cyclic task dependency'
    seen.add(name)
    result = set()
    for edge in tasks[name].get('depends_on', []):
        predecessor = edge['task_key']
        assert predecessor in tasks
        result.add(predecessor)
        result.update(ancestors(tasks, predecessor, seen))
    return result


def test_every_managed_writer_has_one_queue_and_admission_boundary():
    writer_jobs = {name for name,job in JOBS.items() if any(
        any(kind in task for kind in ('notebook_task','pipeline_task','dashboard_task')) for task in job['tasks'])}
    assert writer_jobs == {CENTRAL}
    coordinator = JOBS[CENTRAL]
    assert coordinator['max_concurrent_runs'] == 1 and coordinator['queue']['enabled'] is True
    tasks = {task['task_key']:task for task in coordinator['tasks']}
    assert len(tasks) == len(coordinator['tasks'])
    assert not ancestors(tasks, 'check_profile')
    assert ancestors(tasks, 'claim_pipeline_run') == {'check_profile'}
    for name,task in tasks.items():
        if name != 'check_profile':
            assert task['run_if'] == 'ALL_SUCCESS'
        if name not in ('check_profile', 'claim_pipeline_run'):
            assert 'claim_pipeline_run' in ancestors(tasks,name)
        assert task['max_retries'] == 0 and task['retry_on_timeout'] is False
        assert task['disable_auto_optimization'] is True
    assert ancestors(tasks,'complete_pipeline_run') == set(tasks)-{'complete_pipeline_run'}
    bronze = [name for name in tasks if name.startswith('bronze_')]
    for index,left in enumerate(bronze):
        for right in bronze[index+1:]:
            assert left in ancestors(tasks,right) or right in ancestors(tasks,left), 'bronze writers can overlap'


@pytest.mark.parametrize("profile,valid", [
    ("Your Profile Name Here", False), ("YourProfileNameHere", False),
    ("   ", False), ("Renée Durand", False), ("Alex Patel", True), ("AlexPatel", True),
])
def test_profile_check_runs_without_custody_or_storage(profile, valid):
    tasks = {task["task_key"]: task for task in JOBS[CENTRAL]["tasks"]}
    check = tasks["check_profile"]["notebook_task"]
    key = "LINKEDIN_PROFILE_NAME"
    assert check["base_parameters"] == {key: "${var.linkedin_profile_name}"}
    for task in ("bronze_historical_ingest", "bronze_daily_ingest", "bronze_post_ingest"):
        assert tasks[task]["notebook_task"]["base_parameters"][key] == check["base_parameters"][key]
    path = BASE / "resources" / check["notebook_path"]
    cells = json.loads(path.read_text(encoding="utf-8"))["cells"]
    source = "\n".join("".join(c["source"]) for c in cells if c["cell_type"] == "code")
    namespace = {"dbutils": SimpleNamespace(widgets=SimpleNamespace(get={key: profile}.__getitem__))}
    if valid:
        exec(source, namespace)
    else:
        with pytest.raises(ValueError, match="linkedin_profile_name") as failure:
            exec(source, namespace)
        assert profile not in str(failure.value)


def test_arrival_jobs_only_dispatch_and_start_paused():
    variables = yaml.safe_load((BASE/'resources/variables.yml').read_text(encoding='utf-8'))['variables']
    assert variables['ingestion_pause_status']['default']=='PAUSED'
    for name,job in JOBS.items():
        assert job['email_notifications']['on_failure']
        assert job['email_notifications']['no_alert_for_skipped_runs'] is False
        if name == CENTRAL:continue
        assert job['max_concurrent_runs']==1 and job['queue']['enabled'] is True
        assert job['trigger']['pause_status']=='${var.ingestion_pause_status}'
        assert len(job['tasks'])==1
        task=job['tasks'][0]
        assert task['run_job_task']['job_id']=='${resources.jobs.linkedin_transformation.id}'
        assert not any(key in task for key in ('notebook_task','pipeline_task','dashboard_task'))
        assert task['max_retries']==0


def test_custody_notebook_uses_the_tested_module_and_current_run_identity():
    tasks={t['task_key']:t for t in JOBS[CENTRAL]['tasks']}
    claim = tasks['claim_pipeline_run']['notebook_task']['base_parameters']
    enrichment = tasks['silver_posts_enrichment']['notebook_task']['base_parameters']
    assert claim['CONTROL_CATALOG'] == enrichment['BRONZE_CATALOG']
    assert claim['CONTROL_SCHEMA'] == enrichment['BRONZE_SCHEMA']
    for key in ('BRONZE_POSTS_TABLE', 'BRONZE_POST_PATCH_TABLE', 'BRONZE_POST_DETAILS_TABLE'):
        assert claim[key] == enrichment[key] == tasks['bronze_post_ingest']['notebook_task']['base_parameters'][key]
    for name,action in [('claim_pipeline_run','claim'),('complete_pipeline_run','complete')]:
        task=tasks[name]['notebook_task']
        params=task['base_parameters']
        assert params['GUARD_ACTION']==action
        assert params['JOB_ID']=='{{job.id}}' and params['RUN_ID']=='{{job.run_id}}'
        notebook=json.loads((BASE/'resources'/task['notebook_path']).read_text(encoding='utf-8'))
        module=(BASE/'src/linkedin_analytics_jobs/utils/pipeline_guard.py').read_text(encoding='utf-8')
        assert any(''.join(cell.get('source',[])).endswith(module) for cell in notebook['cells'])


def custody_cells():
    task = next(t for t in JOBS[CENTRAL]['tasks'] if t['task_key'] == 'claim_pipeline_run')
    path = BASE / 'resources' / task['notebook_task']['notebook_path']
    return [''.join(c['source']) for c in json.loads(path.read_text(encoding='utf-8'))['cells']
            if c['cell_type'] == 'code']


def test_claim_checks_the_same_bindings_and_patterns_as_the_managed_writers():
    def patterns(source):
        blocks = [node.value for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Assign)
                  and any(isinstance(t, ast.Name) and t.id == '_FORBIDDEN_PATTERNS' for t in node.targets)]
        assert len(blocks) == 1
        return ast.literal_eval(blocks[0])

    setup, _ = custody_cells()
    guard = {}
    exec(setup, guard)
    helper = BASE / 'src/linkedin_analytics_jobs/utils/pipeline_utils.py'
    expected = patterns(helper.read_text(encoding='utf-8'))
    assert guard['_FORBIDDEN_PATTERNS'] == expected
    tasks = {t['task_key']: t for t in JOBS[CENTRAL]['tasks']}
    claim = tasks['claim_pipeline_run']['notebook_task']['base_parameters']
    keys = (*guard['DESTINATION_KEYS'], *guard['METADATA_KEYS'], 'CONTROL_CATALOG', 'CONTROL_SCHEMA')
    destinations = set()
    for name, task in tasks.items():
        if not name.startswith(('bronze_', 'silver_')):
            continue
        config = task['notebook_task']
        destinations.update(v for k, v in config['base_parameters'].items() if k != 'LINKEDIN_PROFILE_NAME')
        path = BASE / 'resources' / config['notebook_path']
        notebook = json.loads(path.read_text(encoding='utf-8'))
        embedded = next(''.join(c['source']) for c in notebook['cells']
                        if '_FORBIDDEN_PATTERNS =' in ''.join(c['source']))
        assert patterns(embedded) == expected, name
    assert len(keys) == len(destinations)
    assert {claim[k] for k in keys} == destinations
    assert 'LINKEDIN_PROFILE_NAME' not in claim


@pytest.mark.parametrize('key,invalid', [
    ('CONTROL_CATALOG', 'exp_bronze'), ('CONTROL_SCHEMA', 'EXP_candidate'),
    ('BRONZE_POSTS_TABLE', 'exp_posts'), ('BRONZE_POST_PATCH_TABLE', 'exp_patch'),
    ('BRONZE_POST_DETAILS_TABLE', 'select'), ('BRONZE_POST_DETAILS_TABLE', '1legacy'),
    ('BRONZE_TOTALS_TABLE', 'bad-name'), ('SILVER_POSTS_TABLE', 'DROP'),
    ('LANDING_HISTORICAL_VOLUME', 'exp_history'), ('PENDING_FOLDER', 'bad/folder'),
])
def test_claim_rejects_invalid_destinations_before_any_lookup_or_write(key, invalid):
    setup, dispatch = custody_cells()
    # Any access to Spark would fail this test, including a metadata lookup.
    namespace = {'spark': object()}
    exec(setup, namespace)
    values = {name: 'select_all' for name in namespace['DESTINATION_KEYS']}
    values.update({name: 'post_updates' for name in namespace['METADATA_KEYS']})
    values.update(CONTROL_CATALOG='bronze', CONTROL_SCHEMA='linkedin', CONTROL_TABLE='custody',
                  JOB_ID='101', RUN_ID='201', GUARD_ACTION='claim')
    values[key] = invalid
    namespace['dbutils'] = SimpleNamespace(widgets=SimpleNamespace(get=values.__getitem__))
    with pytest.raises(ValueError) as exc:
        exec(dispatch, namespace)
    assert str(exc.value) == 'Invalid destination identifier for ' + key


def configuration_cases():
    cases=[]
    for task in JOBS[CENTRAL]['tasks']:
        if not task['task_key'].startswith(('bronze_','silver_')):continue
        path=BASE/'resources'/task['notebook_task']['notebook_path']
        nb=json.loads(path.read_text(encoding='utf-8'))
        for cell in nb['cells']:
            source=''.join(cell.get('source',[]))
            if cell['cell_type']!='code' or 'Missing or invalid pipeline configuration' not in source:continue
            tree=ast.parse(source)
            node=next(n for n in tree.body if isinstance(n,ast.Try) and
                      'Missing or invalid pipeline configuration' in ast.get_source_segment(source,n))
            keys=re.findall(r'(?:get_valid_parameter|widgets\.get)\("([A-Z_]+)"\)',ast.get_source_segment(source,node))
            for key in keys:cases.append((task['task_key'],node,keys,key))
    return cases


@pytest.mark.parametrize('task,node,keys,bad_key',configuration_cases(),ids=lambda v:v if isinstance(v,str) else None)
@pytest.mark.parametrize('failure',['missing','invalid'])
def test_actual_required_configuration_never_selects_defaults(task,node,keys,bad_key,failure):
    def get(key):
        if key==bad_key:
            if failure=='missing':raise KeyError(key)
            raise ValueError('invalid identifier')
        return 'candidate_'+key.lower()
    namespace={'get_valid_parameter':get,'get_valid_profile_name':lambda v:v,
               'dbutils':SimpleNamespace(widgets=SimpleNamespace(get=get))}
    with pytest.raises(ValueError,match='refusing default destinations'):
        exec(compile(ast.Module(body=[node],type_ignores=[]),task,'exec'),namespace)
    assert not any(namespace.get(key) in ('bronze','silver','landing','linkedin') for key in keys)


def test_patch_notebook_uses_the_typed_writer():
    path=BASE/'src/linkedin_analytics_jobs/1. bronze ingestion/bronze post patch ingest.ipynb'
    notebook=json.loads(path.read_text(encoding='utf-8'))
    module=(BASE/'src/linkedin_analytics_jobs/utils/post_patch.py').read_text(encoding='utf-8')
    assert any(module in ''.join(cell.get('source',[])) for cell in notebook['cells'])


def test_every_notebook_parameter_marker_has_a_task_binding():
    for task in JOBS[CENTRAL]['tasks']:
        if 'notebook_task' not in task:
            continue
        config = task['notebook_task']
        notebook = json.loads((BASE/'resources'/config['notebook_path']).read_text(encoding='utf-8'))
        required = set()
        for cell in notebook['cells']:
            if cell['cell_type'] != 'code':
                continue
            source = ''.join(cell.get('source', []))
            if source.lstrip().startswith('%sql'):
                required.update(re.findall(r'(?<!:):([A-Z][A-Z0-9_]*)\b', source))
            else:
                required.update(re.findall(r'(?:get_valid_parameter|widgets\.get)\([\"\']([A-Z][A-Z0-9_]*)[\"\']\)', source))
        missing = required - config['base_parameters'].keys()
        assert not missing, (task['task_key'], sorted(missing))
