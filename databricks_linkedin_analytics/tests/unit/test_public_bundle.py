"""Offline checks for the public example. Never load a developer's local overrides."""

import ast
import json
from pathlib import Path
import re

import pytest
import yaml


BUNDLE = Path(__file__).resolve().parents[2]
WORKFLOW = BUNDLE.parent / ".github/workflows/ci_cd_bundle.yml"


def _parse_public_ci(source):
    workflow = yaml.load(source, Loader=yaml.BaseLoader)  # Preserve the literal 'on' key.
    # Check the settings GitHub reads, so YAML comments can explain personal CD.
    if re.search(r"\b(?:secrets|vars)\s*[.\[]|DATABRICKS_(HOST|TOKEN)", json.dumps(workflow), re.I):
        pytest.fail("Public CI must run independently of personal deployment settings.")
    for job in workflow["jobs"].values():
        for step in job["steps"]:
            for line in step.get("run", "").splitlines():
                if re.search(r"\bdatabricks\s+bundle\b", line.partition("#")[0], re.I):
                    pytest.fail("Public CI must not run Databricks bundle commands.")
    return workflow


def test_public_ci_is_workspace_independent():
    workflow = _parse_public_ci(WORKFLOW.read_text(encoding="utf-8"))
    assert set(workflow["on"]) == {"push", "pull_request"}
    assert workflow["permissions"] == {"contents": "read"}
    assert {"validate_and_test", "post_snapshot_delta"} <= workflow["jobs"].keys()
    assert "deploy_dev" not in workflow["jobs"]
    for job in workflow["jobs"].values():
        assert "environment" not in job
        for step in job["steps"]:
            if step.get("uses", "").startswith("actions/checkout@"):
                assert step["with"]["persist-credentials"] == "false"


def test_public_ci_allows_deployment_comments_but_rejects_a_deploy_step():
    source = """\
# Personal CD uses secrets.DATABRICKS_HOST
jobs:
  example:
    steps:
      - run: |
          # Run databricks bundle deploy locally
          uv sync
"""
    _parse_public_ci(source)
    with pytest.raises(pytest.fail.Exception, match="bundle commands"):
        _parse_public_ci(source + "      - run: databricks bundle deploy\n")


def _runs(step, command, target=None):
    prefix = command.split()
    for line in step["run"].splitlines():
        words = line.partition("#")[0].split()
        if words[:len(prefix)] == prefix and (target is None or target in words[len(prefix):]):
            return True
    return False


@pytest.mark.parametrize("command,target", [
    ("uv run pytest", "tests/unit"),
    ("python -m pytest", "databricks_linkedin_analytics/tests/integration"),
])
def test_pytest_options_are_optional_but_the_suite_is_required(command, target):
    assert _runs({"run": f"{command} -q {target}"}, command, target)
    assert not _runs({"run": f"{command} tests/other # {target}"}, command, target)
    assert not _runs({"run": f"echo {command} {target}"}, command, target)


def test_ci_caches_follow_each_job_and_keep_the_install_steps():
    jobs = _parse_public_ci(WORKFLOW.read_text(encoding="utf-8"))["jobs"]
    requirements = "databricks_linkedin_analytics/tests/requirements.txt"
    for name in ("validate_and_test", "post_snapshot_delta"):
        steps = jobs[name]["steps"]
        setup, = (s for s in steps if s.get("uses", "").startswith("actions/setup-python@"))
        assert setup["with"]["cache"] == "pip"
        inputs = setup["with"]["cache-dependency-path"].splitlines()
        runs = [s for s in steps if "run" in s and "if" not in s]
        assert requirements in inputs
        caches = [s for s in steps if s.get("uses", "").startswith("actions/cache@")]
        if name == "validate_and_test":
            assert not caches
            assert {"pyproject.toml", "databricks_linkedin_analytics/pyproject.toml"} <= set(inputs)
            install, = (s for s in runs if "pip install uv" in s["run"])
            sync, = (s for s in runs if _runs(s, "uv sync"))
            tests, = (s for s in runs if _runs(s, "uv run pytest", "tests/unit"))
            assert runs.index(install) < runs.index(sync) < runs.index(tests)
            assert "UV_CACHE_DIR" in install["run"]
            assert sync.get("working-directory", ".") == "."
            assert tests["working-directory"] == "databricks_linkedin_analytics"
            continue
        assert inputs == [requirements]
        install, = (s for s in runs if f"pip install -r {requirements}" in s["run"])
        tests, = (s for s in runs if _runs(s, "python -m pytest", "databricks_linkedin_analytics/tests/integration"))
        assert runs.index(install) < runs.index(tests)
        assert tests.get("working-directory", ".") == "."
        cache, = caches
        assert re.fullmatch(r"actions/cache@[0-9a-f]{40}", cache["uses"])
        assert f"hashFiles('{requirements}')" in cache["with"]["key"]
        assert "restore-keys" not in cache["with"]
        assert set(cache["with"]["path"].splitlines()) == {
            "~/.ivy2/jars/io.delta_delta-spark_2.12-*.jar",
            "~/.ivy2/jars/io.delta_delta-storage-*.jar",
            "~/.ivy2/jars/org.antlr_antlr4-runtime-*.jar",
        }


def test_bundle_inputs_are_supplied_by_each_user():
    config = yaml.safe_load((BUNDLE / "databricks.yml").read_text(encoding="utf-8"))
    assert config["targets"]["dev"]["mode"] == "development"
    for pattern in config["include"]:
        for path in BUNDLE.glob(pattern):
            yaml.safe_load(path.read_text(encoding="utf-8"))

    variables = yaml.safe_load((BUNDLE / "resources/variables.yml").read_text(encoding="utf-8"))["variables"]
    # Development supplies its own unused runner value. Production requires an explicit principal.
    required = {name for name, spec in variables.items() if "default" not in spec}
    dev_inputs = required.difference(config["targets"]["dev"].get("variables", {}))
    prod_inputs = required.difference(config["targets"]["prod"].get("variables", {}))
    example = json.loads((BUNDLE / "variable-overrides.example.json").read_text(encoding="utf-8"))
    assert dev_inputs == set(example) == {"linkedin_profile_name", "warehouse_id"}
    assert prod_inputs == dev_inputs | {"pipeline_runner"}
    if example != {"linkedin_profile_name": "Your Profile Name Here", "warehouse_id": "your_warehouse_id_here"}:
        pytest.fail("The example must contain placeholders only.")
    for target in config["targets"].values():
        assert not dev_inputs.intersection(target.get("variables", {}))


def test_notebook_examples_have_no_saved_results_or_personal_profile_defaults():
    for path in (BUNDLE / "src").rglob("*.ipynb"):
        notebook = json.loads(path.read_text(encoding="utf-8"))
        for cell in notebook["cells"]:
            if cell.get("outputs"):
                pytest.fail(f"Clear saved output before sharing {path.name}.")
            if cell["cell_type"] != "code":
                continue
            source = "".join(cell["source"])
            if "LINKEDIN_PROFILE_NAME" not in source:
                continue
            for node in ast.walk(ast.parse(source)):
                if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
                    if any(isinstance(t, ast.Name) and t.id == "LINKEDIN_PROFILE_NAME" for t in node.targets):
                        if node.value.value not in (None, ""):
                            pytest.fail(f"Use a profile parameter in {path.name}.")
