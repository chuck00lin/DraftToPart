"""The HTTP API, exercised against a freshly created project."""
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from conftest import write_model
from dtp import server


@pytest.fixture
def api(project):
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    base = f'http://127.0.0.1:{httpd.server_address[1]}'

    def call(path, body=None, expect=200):
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(base + path, data=data, headers={'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(request) as response:
                status, payload = response.status, response.read()
        except urllib.error.HTTPError as error:
            status, payload = error.code, error.read()
        assert status == expect, payload[:500]
        try:
            return json.loads(payload)
        except ValueError:
            return payload
    call.project = project
    yield call
    httpd.shutdown()


def test_state_design_and_scene(api):
    state = api('/api/state')
    assert state['model']['ok'] and state['tree']
    design = api('/api/design?design=default')
    assert design['passed'] and set(design['metrics']) == {'box', 'lid'}
    ids = {n['id'] for n in design['contract']['nodes']}
    assert {'p.wall', 'd.outer_length', 'part.box', 'check.no_interference', 'requirement.lid_fits'} <= ids
    scene = api('/api/scene?design=default')
    assert scene['scene_id'] == design['revision'] and len(scene['shapes']['parts']) == 2
    assert b'<title>DraftToPart</title>' in api('/')
    assert b'DraftToPart' in api('/guide/')


def test_preview_and_save_as_nodes(api):
    candidate = api('/api/preview', dict(base='default', changes=dict(inner_height=40), note='taller'))
    assert candidate['passed'] and candidate['base'] == 'default' and candidate['base_node'] is None
    assert {d['id'] for d in candidate['diff']} == {'p.inner_height', 'd.outer_height', 'd.lid_z'}
    assert {g['part']: g['change'] for g in candidate['geometry_diff']} == {'box': 'resized', 'lid': 'moved'}
    assert api('/api/state')['proposal']['id'] == candidate['id']
    root = api('/api/tree/node', dict(mode='branch', parent=None, name='first', label='First box'))
    assert root['params'] == {} and root['parent'] is None
    # a second edit on top of a preview still compares with the node it started from
    on_node = api('/api/preview', dict(base='node:first', changes=dict(inner_height=40)))
    second = api('/api/preview', dict(base='candidate:' + on_node['id'], changes=dict(wall=2.4)))
    assert second['base'] == 'node:first' and second['base_node'] == 'first' and second['changes'] == dict(inner_height=40.0, wall=2.4)
    saved = api('/api/tree/node', dict(mode='branch', candidate=second['id'], name='tall', label='Tall box', request='make it taller'))
    assert saved['parent'] == 'first' and saved['params'] == dict(inner_height=40.0, wall=2.4)
    api('/api/tree/node', dict(mode='branch', candidate=second['id'], name='tall'), expect=400)   # ids are never reused
    api('/api/tree/node', dict(mode='branch', parent='first', name='same'), expect=400)        # no change, no node
    assert api('/api/design?design=node:tall')['params']['wall'] == 2.4
    assert api('/api/design?design=tall')['label'] == 'Tall box'
    assert api('/api/state')['proposal'] is None  # saving the preview clears it
    api('/api/proposal/dismiss', {})
    assert api('/api/state')['proposal'] is None




def test_preview_rejects_bad_input_and_reports_failed_checks(api):
    api('/api/preview', dict(changes=dict(nope=1)), expect=400)
    api('/api/preview', dict(changes=dict(wall='thick')), expect=400)
    api('/api/preview', dict(changes=dict(wall=1)), expect=200)
    thin = api('/api/preview', dict(changes=dict(wall=1.0)))
    assert not thin['passed']
    assert [c['id'] for c in thin['checks'] if not c['passed']] == ['printable_walls']
    overlap = api('/api/preview', dict(changes=dict(lid_gap=-20.0)))
    assert any(c['id'] == 'no_interference' and not c['passed'] for c in overlap['checks'])
    api('/api/preview', dict(changes=dict(wall=2.0), revision='0000000000000000'), expect=400)


def test_context_measure_and_export(api):
    design = api('/api/design?design=default')
    api('/api/scene?design=default')
    api('/api/context', dict(design='default', selected='d.outer_length', picked=['/model/box']))
    context = api('/api/context')
    assert context['selected']['formula'] == 'p.inner_length + 2 * p.wall' and context['revision'] == design['revision']
    api('/api/context', dict(design='default', selected='p.nope'), expect=400)
    measured = api('/api/measure', dict(design='default', scene_id=design['revision'], ids=['/model/box', '/model/lid']))
    # Box rim top is z=32 at x<=2; the lid lip starts 0.2 mm further in (fit clearance) at z=44.
    assert measured['distance_mm'] == pytest.approx((12.0 ** 2 + 0.2 ** 2) ** 0.5, abs=1e-6)
    assert measured['overlap_volume_mm3'] == 0
    face = api('/api/measure', dict(design='default', ids=['/model/box/faces/faces_0']))
    assert face['items'][0]['area_mm2'] > 0
    api('/api/measure', dict(design='default', scene_id='stale', ids=['/model/box']), expect=400)
    exported = api('/api/export', dict(design='default'))
    names = {path.rsplit('/', 1)[1] for path in exported['files']}
    assert names == {'box.stl', 'lid.stl', 'assembly.step', 'design.json'}
    assert (api.project.root / exported['folder'] / 'assembly.step').stat().st_size > 1000


def test_model_errors_are_reported_and_recover_on_fix(api):
    good = api.project.model_file.read_text()
    write_model(api.project, good.replace('def build(', 'def build(  syntax error'))
    state = api('/api/state')
    assert not state['model']['ok'] and 'SyntaxError' in state['model']['error']
    assert api('/api/design?design=default', expect=409)['model_error']
    write_model(api.project, good.replace("return {'box': box, 'lid': lid}", "return {'box': box, 'lid': lid, 'extra': 5}"))
    error = api('/api/design?design=default', expect=400)
    assert 'extra' in error['error']
    write_model(api.project, good)
    assert api('/api/state')['model']['ok']


def test_cross_origin_posts_are_refused(api, project):
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = f'http://127.0.0.1:{httpd.server_address[1]}/api/preview'
    request = urllib.request.Request(url, data=b'{"changes": {"wall": 2}}', headers={'Content-Type': 'application/json', 'Origin': 'http://evil.example'})
    with pytest.raises(urllib.error.HTTPError) as info:
        urllib.request.urlopen(request)
    assert info.value.code == 400
    httpd.shutdown()


def test_history_reads_structured_commits(api):
    import subprocess
    root = api.project.root
    tree = api('/api/history')
    assert tree['enabled']
    subprocess.run(['git', '-C', str(root), '-c', 'user.name=t', '-c', 'user.email=t@example.com', 'commit', '-q', '--allow-empty', '-m',
                    'Taller box\n\nRequest: make it taller\nChange: inner_height 30 -> 40\nVerified: dtp check passes'], check=True)
    commit = api('/api/history')['commits'][0]
    assert commit['structured'] and commit['sections']['Change'] == 'inner_height 30 -> 40'


def test_reference_parts_are_checked_but_not_exported(api):
    model = api.project.model_file.read_text()
    model = model.replace("return {'box': box, 'lid': lid}",
                          "jar = Pos(10, 10, p.floor) * Box(30, 30, 25, align=MIN)\n    return {'box': box, 'lid': lid, 'jar': jar}")
    write_model(api.project, model + "\nROLES = {'jar': 'reference'}\n")
    design = api('/api/design?design=default')
    assert design['passed'] and design['metrics']['jar']['role'] == 'reference'
    exported = api('/api/export', dict(design='default'))
    names = {path.rsplit('/', 1)[1] for path in exported['files']}
    assert 'jar.stl' not in names and {'box.stl', 'lid.stl', 'with-references.step'} <= names
    too_big = api('/api/preview', dict(changes=dict(inner_length=25.0)))
    assert any(c['id'] == 'no_interference' and not c['passed'] and 'jar' in c['detail'] for c in too_big['checks'])


def test_view_renders_pngs(project):
    from dtp import designs, geometry
    from dtp.render import render_views
    model = project.model()
    evaluation = geometry.evaluate(model, designs.resolve(project, model, 'default')[0])
    paths = render_views(evaluation, project.out / 'views')
    assert [p.name for p in paths] == ['iso.png', 'front.png', 'right.png', 'top.png']
    assert all(p.read_bytes()[:8] == b'\x89PNG\r\n\x1a\n' and p.stat().st_size > 2000 for p in paths)
