"""Acceptance tests for this design. Add one test per agreed requirement.

Run with:  .venv/bin/python -m pytest -q
"""
from dtp import designs, geometry, loader, tree


def evaluate(ref='default'):
    project = loader.PROJECT
    model = project.model()
    params, _ = designs.resolve(project, model, ref)
    return geometry.evaluate(model, params)


def failed_checks(result):
    return [c['label'] for c in result.checks if not c['passed'] and c['severity'] == 'error']


def test_default_design_builds_and_passes_its_checks():
    assert not failed_checks(evaluate())


def test_every_node_in_the_design_tree_builds():
    project = loader.PROJECT
    view = tree.view(project, project.model())
    for nid, node in view['nodes'].items():
        assert not [p for p in node['problems'] if 'edited by hand' in p or 'does not exist' in p], (nid, node['problems'])
        assert evaluate('node:' + nid).parts, nid


def test_every_tag_passes_its_checks():
    project = loader.PROJECT
    for name in tree.tags(project):
        assert not failed_checks(evaluate('tag:' + name)), name
