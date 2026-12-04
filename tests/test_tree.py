"""The design tree: nodes are design changes on a parent, a node's design is its ancestry applied to the
defaults, branches grow from any node, tags are names on nodes, amending moves every descendant."""
import json
from dataclasses import replace

import pytest

from conftest import write_model
from dtp import __main__ as cli
from dtp import tree
from test_api import api  # noqa: F401  (fixture)


def grow(project):
    """origin -> (wide | tall -> tall-thin-walls) : a first fork, then a line."""
    model = project.model()
    base = model.Params()
    tree.save_node(project, model, 'origin', base, None, label='Example box', request='make me a box')
    tree.save_node(project, model, 'wide', replace(base, inner_width=70.0), 'origin', label='Wide')
    tree.save_node(project, model, 'tall', replace(base, inner_height=45.0), 'origin', label='Tall', request='罐子高 45 mm')
    tall = tree.compose(model, 'tall', tree.catalog(project))[0]
    tree.save_node(project, model, 'tall-thin', replace(tall, wall=1.6), 'tall', label='Thinner walls')
    return model


def test_nodes_compose_along_their_line(project):
    model = grow(project)
    library = tree.catalog(project)
    assert library['origin']['params'] == {} and library['tall']['params'] == {'inner_height': 45.0}
    assert library['tall-thin']['params'] == {'wall': 1.6}  # only the change, not the inherited height
    thin = tree.compose(model, 'tall-thin', library)[0]
    assert (thin.inner_height, thin.wall, thin.inner_width) == (45.0, 1.6, 50.0)  # wide is on another line
    assert tree.ancestry('tall-thin', library) == ['origin', 'tall', 'tall-thin']
    view = tree.view(project, model)
    assert view['roots'] == ['origin'] and view['nodes']['origin']['children'] == ['wide', 'tall'] and view['latest'] == 'tall-thin'
    assert view['nodes']['tall']['changes'] == [dict(name='inner_height', label='Inside height', before=30.0, after=45.0, unknown=False)]
    assert json.loads((project.root / 'tree/nodes/tall.json').read_text())['request'] == '罐子高 45 mm'
    with pytest.raises(ValueError, match='nothing differs'):
        tree.save_node(project, model, 'same', thin, 'tall-thin')
    with pytest.raises(ValueError, match='already exists'):
        tree.save_node(project, model, 'wide', replace(thin, wall=2.2), 'tall-thin')
    with pytest.raises(ValueError, match='no node'):
        tree.save_node(project, model, 'x', thin, 'nope')


def test_branch_from_an_early_node_leaves_later_work_off_that_line(project):
    model = grow(project)
    library = tree.catalog(project)
    early = tree.compose(model, 'origin', library)[0]
    tree.save_node(project, model, 'short-lid', replace(early, lip_depth=2.0), 'origin', label='Shorter lip')
    branch = tree.compose(model, 'short-lid', tree.catalog(project))[0]
    assert branch.lip_depth == 2.0 and branch.inner_height == 30.0 and branch.wall == 2.0
    assert tree.view(project, model)['nodes']['origin']['children'] == ['wide', 'tall', 'short-lid']


def test_amend_moves_every_descendant_and_tags_need_checking_again(project):
    model = grow(project)
    tree.save_tag(project, model, 'print-me', 'tall-thin', 'For printing')
    assert not tree.view(project, model)['tags']['print-me']['stale']
    tall = tree.compose(model, 'tall', tree.catalog(project))[0]
    amended = tree.amend_node(project, model, 'tall', replace(tall, inner_height=48.0))
    assert amended['descendants'] == ['tall-thin']
    library = tree.catalog(project)
    assert tree.compose(model, 'tall-thin', library)[0].inner_height == 48.0
    assert tree.compose(model, 'tall-thin', library)[0].wall == 1.6
    assert tree.view(project, model)['tags']['print-me']['stale']
    assert tree.verify_tag(project, model, 'print-me')['verified']['passed']
    assert not tree.view(project, model)['tags']['print-me']['stale']
    # changing model.py also means tags must be checked again
    write_model(project, project.model_file.read_text() + '\n# a comment\n')
    model = project.model()
    assert tree.view(project, model)['tags']['print-me']['stale']


def test_tags_are_names_on_nodes(project):
    model = grow(project)
    saved = tree.save_tag(project, model, 'jars', 'tall', 'Spice jars')
    assert saved['verified']['passed'] and tree.view(project, model)['nodes']['tall']['tags'] == ['jars']
    tree.save_tag(project, model, 'jars', 'tall-thin')  # moving a tag keeps its label
    view = tree.view(project, model)
    assert view['nodes']['tall']['tags'] == [] and view['tags']['jars']['label'] == 'Spice jars'
    tree.delete_tag(project, 'jars')
    assert 'jars' not in tree.tags(project) and 'tall-thin' in tree.catalog(project)
    with pytest.raises(ValueError):
        tree.delete_tag(project, 'jars')
    with pytest.raises(ValueError):
        tree.save_tag(project, model, 'bad', 'nope')


def test_problems_are_reported_not_raised(project):
    model = grow(project)
    path = project.root / 'tree/nodes/wide.json'
    record = json.loads(path.read_text())
    record['params']['inner_width'] = 90.0
    path.write_text(json.dumps(record))
    record = json.loads((project.root / 'tree/nodes/tall.json').read_text())
    record['params']['gone_param'] = 3.0
    record['revision'] = tree.digest(dict(record, id='tall'))
    (project.root / 'tree/nodes/tall.json').write_text(json.dumps(record))
    view = tree.view(project, model)
    assert any('edited by hand' in p for p in view['nodes']['wide']['problems'])
    assert any('gone_param' in p for p in view['nodes']['tall']['problems'])
    assert tree.compose(model, 'tall-thin', tree.catalog(project))[0].inner_height == 45.0  # still builds


def test_api_branch_amend_tag_verify(api):
    project = api.project
    grow(project)
    preview = api('/api/preview', dict(base='node:tall', changes=dict(lip_depth=6.0)))
    branched = api('/api/tree/node', dict(mode='branch', candidate=preview['id'], name='deep-lip', label='Deeper lip'))
    assert branched['parent'] == 'tall' and branched['params'] == {'lip_depth': 6.0}
    api('/api/tree/tag', dict(name='deep', node='deep-lip', label='Deep'))
    preview = api('/api/preview', dict(base='node:tall', changes=dict(inner_height=50.0)))
    amended = api('/api/tree/node', dict(mode='amend', node='tall', candidate=preview['id']))
    assert set(amended['descendants']) == {'tall-thin', 'deep-lip'} and amended['stale_tags'] == ['deep']
    wrong = api('/api/preview', dict(base='node:wide', changes=dict(wall=2.5)))
    api('/api/tree/node', dict(mode='amend', node='tall', candidate=wrong['id']), expect=400)
    assert api('/api/tree/verify', dict(tag='deep'))['verified']['passed']
    api('/api/tree/node/update', dict(node='wide', status='rejected', note='too wide for the shelf'))
    view = api('/api/tree')
    assert view['nodes']['wide']['status'] == 'rejected' and not view['tags']['deep']['stale']
    assert api('/api/design?design=tag:deep')['params']['inner_height'] == 50.0
    api('/api/context', dict(design='tag:deep'))
    context = api('/api/context')
    assert context['node']['id'] == 'deep-lip' and 'node deep-lip' in context['meaning']
    api('/api/tree/tag/delete', dict(name='deep'))
    assert api('/api/tree')['tags'] == {}


def test_cli(project, capsys):
    assert cli.main(['node', 'save', 'first', '--root', '--label', 'First', '--request', 'a box for jars']) == 0
    assert cli.main(['node', 'save', 'taller', '--parent', 'first', 'inner_height=45', '--label', 'Taller']) == 0
    with pytest.raises(SystemExit):
        cli.main(['node', 'save', 'x', '--parent', 'first', '--root'])
    assert cli.main(['node', 'save', 'same', '--parent', 'taller']) == 2  # a node must change something
    capsys.readouterr()
    assert cli.main(['preview', 'wall=2.4']) == 0  # the newest node is the default base
    candidate = json.loads(capsys.readouterr().out)
    assert candidate['base'] == 'node:taller'
    assert cli.main(['node', 'save', 'walls', '--parent', 'taller', '--from', 'candidate:' + candidate['id'], '--label', 'Walls']) == 0
    assert cli.main(['node', 'amend', 'taller', 'inner_height=46']) == 0
    assert cli.main(['node', 'set', 'taller', '--status', 'draft']) == 0
    assert cli.main(['tag', 'jars', 'walls', '--label', 'Jars']) == 0
    assert cli.main(['verify']) == 0
    assert cli.main(['check']) == 0
    assert cli.main(['tree']) == 0
    out = capsys.readouterr().out
    assert 'taller (draft): Taller' in out and 'sets inner_height=46.0' in out and 'words: "a box for jars"' in out
    assert 'walls (adopted) [tag jars]: Walls' in out and 'tag jars -> walls: Jars (checks pass)' in out
    assert 'Walls (node:walls)' in out  # check uses the newest node
