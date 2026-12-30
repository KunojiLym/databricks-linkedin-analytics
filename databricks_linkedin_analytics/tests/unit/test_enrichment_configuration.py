"""Run the actual enrichment setup cells: configuration errors must stop routing."""
import json
from pathlib import Path
from types import SimpleNamespace
import pytest

NOTEBOOK = Path(__file__).resolve().parents[2] / 'src/linkedin_analytics_jobs/2. silver transformation/silver post enrichment.ipynb'
CELLS = [''.join(c['source']) for c in json.loads(NOTEBOOK.read_text(encoding='utf-8'))['cells'] if c['cell_type'] == 'code']
KEYS = ('BRONZE_CATALOG', 'BRONZE_SCHEMA', 'BRONZE_POSTS_TABLE', 'BRONZE_POST_DETAILS_TABLE', 'BRONZE_POST_PATCH_TABLE', 'SILVER_CATALOG', 'SILVER_SCHEMA', 'SILVER_POSTS_TABLE')

def setup(values):
    namespace = {'dbutils': SimpleNamespace(widgets=SimpleNamespace(get=values.__getitem__))}
    exec(compile(CELLS[0], str(NOTEBOOK), 'exec'), namespace)
    return namespace

@pytest.mark.parametrize('name', KEYS)
@pytest.mark.parametrize('failure', ['missing', 'invalid'])
def test_enrichment_configuration_errors_do_not_select_defaults(name, failure):
    values = {key: 'candidate_' + key.lower() for key in KEYS}
    if failure == 'missing': values.pop(name)
    else: values[name] = 'invalid-name'
    namespace = setup(values)
    with pytest.raises((KeyError, ValueError)):
        exec(compile(CELLS[1], str(NOTEBOOK), 'exec'), namespace)
    assert not any(key in namespace for key in KEYS)


def test_enrichment_uses_every_explicit_candidate_parameter():
    values = {key: 'candidate_' + key.lower() for key in KEYS}
    namespace = setup(values)
    exec(compile(CELLS[1], str(NOTEBOOK), 'exec'), namespace)
    assert {key: namespace[key] for key in KEYS} == values
