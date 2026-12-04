"""Acceptance tests for this design. Add one test per agreed requirement.

Run with:  .venv/bin/python -m pytest -q
"""
from dtp import designs, geometry, loader


def evaluate(name='default'):
    project = loader.PROJECT
    model = project.model()
    params, _ = designs.resolve(project, model, name)
    return geometry.evaluate(model, params)


def test_default_design_builds_and_passes_its_checks():
    result = evaluate()
    failed = [c['label'] for c in result.checks if not c['passed'] and c['severity'] == 'error']
    assert not failed, failed


def test_every_saved_design_builds():
    project = loader.PROJECT
    for item in designs.list_designs(project, project.model()):
        assert evaluate(item['name']).parts
