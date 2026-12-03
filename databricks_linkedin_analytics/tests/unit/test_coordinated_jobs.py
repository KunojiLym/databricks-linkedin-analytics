"""Check writer reachability and execute actual notebook configuration guards."""
import ast
import json
from pathlib import Path
import re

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
    for name,task in tasks.items():
        if name != 'claim_pipeline_run':
            assert 'claim_pipeline_run' in ancestors(tasks,name)
            assert task['run_if'] == 'ALL_SUCCESS'
        assert task['max_retries'] == 0 and task['retry_on_timeout'] is False
        assert task['disable_auto_optimization'] is True
    assert ancestors(tasks,'complete_pipeline_run') == set(tasks)-{'complete_pipeline_run'}
    bronze = [name for name in tasks if name.startswith('bronze_')]
    for index,left in enumerate(bronze):
        for right in bronze[index+1:]:
            assert left in ancestors(tasks,right) or right in ancestors(tasks,left), 'bronze writers can overlap'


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
    for name,action in [('claim_pipeline_run','claim'),('complete_pipeline_run','complete')]:
        task=tasks[name]['notebook_task']
        params=task['base_parameters']
        assert params['GUARD_ACTION']==action
        assert params['JOB_ID']=='{{job.id}}' and params['RUN_ID']=='{{job.run_id}}'
        notebook=json.loads((BASE/'resources'/task['notebook_path']).read_text(encoding='utf-8'))
        module=(BASE/'src/linkedin_analytics_jobs/utils/pipeline_guard.py').read_text(encoding='utf-8')
        assert any(''.join(cell.get('source',[])).endswith(module) for cell in notebook['cells'])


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
    from types import SimpleNamespace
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
