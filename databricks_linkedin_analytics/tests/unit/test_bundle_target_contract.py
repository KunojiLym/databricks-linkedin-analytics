"""Check deployment identity and dashboard context bindings in the shipped bundle."""
from pathlib import Path
import json
import re
import yaml

BASE=Path(__file__).resolve().parents[2]

def test_dashboard_context_comes_from_the_resolved_gold_schema():
    resource=yaml.safe_load((BASE/'resources/dashboards.yml').read_text())['resources']['dashboards']['linkedin_statistics']
    assert resource['dataset_catalog']=='${var.gold_catalog}'
    assert resource['dataset_schema']=='${resources.schemas.gold.name}'
    dashboard=json.loads((BASE/'resources'/resource['file_path']).read_text())
    for dataset in dashboard['datasets']:
        query=''.join(dataset['queryLines'])
        parameters={p['keyword']:p['defaultSelection']['values']['values'][0]['value'] for p in dataset['parameters']}
        assert not {'GOLD_CATALOG','GOLD_SCHEMA'} & parameters.keys()
        identifiers=re.findall(r'IDENTIFIER \(:([A-Z_]+)\)',query)
        assert identifiers and set(identifiers)==set(parameters)
        assert all(re.fullmatch('[A-Za-z_][A-Za-z0-9_]*',p) for p in parameters.values())
        assert 'gold.linkedin' not in query
    config=yaml.safe_load((BASE/'databricks.yml').read_text())
    assert config['bundle']['databricks_cli_version']=='>= 0.283.0'

def test_production_identity_and_state_do_not_inherit_the_developer():
    config=yaml.safe_load((BASE/'databricks.yml').read_text())
    variables=yaml.safe_load((BASE/'resources/variables.yml').read_text())['variables']
    production=config['targets']['prod']
    development=config['targets']['dev']
    assert 'default' not in variables['pipeline_runner']
    assert 'pipeline_runner' not in production.get('variables',{})
    assert production['run_as']=={'service_principal_name':'${var.pipeline_runner}'}
    assert 'current_user' not in production['workspace']['root_path']
    assert production['workspace']['root_path']=='/Workspace/Shared/.bundle/${bundle.name}/${bundle.target}'
    assert production['git']['branch']=='main'
    assert development['bundle']['deployment']['lock']['enabled'] is True
    assert development['variables']['common_schema']!=variables['common_schema']['default']

def test_bundle_configuration_does_not_offer_oauth_secret_storage():
    variables=yaml.safe_load((BASE/'resources/variables.yml').read_text())['variables']
    assert not {'client_id','client_secret'} & variables.keys()
    for resource in (BASE/'resources').glob('*.yml'):
        text=resource.read_text()
        assert '${var.client_id}' not in text and '${var.client_secret}' not in text
