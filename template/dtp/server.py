"""Local workbench server. Binds to 127.0.0.1 only; there is no login and no remote access.

The browser and coding agents use the same HTTP API (see AGENTS.md).
"""
import json
import mimetypes
import threading
import traceback
import webbrowser
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import contract as contract_mod
from . import designs, geometry, history, loader, tree

WEB = Path(__file__).resolve().parent / 'web'
MAX_BODY = 200_000


def project():
    return loader.PROJECT


def state():
    """Cheap status the browser polls: model health, the design tree's version, latest proposal."""
    current = project()
    result = dict(project=current.root.name, fingerprint=current.fingerprint(), proposal=designs.proposal(current),
                  tree=tree.key(current))
    try:
        model = current.model()
        result.update(model=dict(ok=True, title=model.title))
    except loader.ModelError as error:
        result.update(model=dict(ok=False, error=str(error), detail=error.detail))
    return result


def _evaluation_for(query):
    current = project()
    model = current.model()
    params, _ = designs.resolve(current, model, query.get('design') or designs.DEFAULT)
    return geometry.evaluate(model, params)


def _params_for_node(current, model, request, base_node):
    """Full parameters for a node save: from a preview (candidate), or base node + explicit changes."""
    if request.get('candidate'):
        candidate = designs.load_candidate(current, request['candidate'])
        if candidate['model_fingerprint'] != model.fingerprint:
            raise ValueError('model.py changed after this preview; preview again before saving it')
        return contract_mod.coerce(model, candidate['params'], fill_missing=True, drop_unknown=True)[0], candidate.get('base_node')
    changes = request.get('changes') or {}
    if not isinstance(changes, dict):
        raise ValueError('changes must be an object of parameter -> value')
    base = tree.compose(model, base_node, tree.catalog(current))[0] if base_node else model.Params()
    return contract_mod.coerce(model, {**asdict(base), **changes})[0], base_node


def tree_node(current, model, request):
    """branch: grow a child of `parent` (default: the preview's base node). amend: rewrite `node` in place."""
    mode = request.get('mode', 'branch')
    if mode == 'branch':
        parent = request['parent'] if 'parent' in request else None
        params, preview_base = _params_for_node(current, model, request, parent)
        if 'parent' not in request:
            parent = preview_base
        return tree.save_node(current, model, request.get('name'), params, parent, label=request.get('label', ''),
                              request=request.get('request', ''), note=request.get('note', ''),
                              status=request.get('status', 'adopted'), source=request.get('source', 'agent'))
    if mode == 'amend':
        node = request.get('node')
        params, preview_base = _params_for_node(current, model, request, node)
        if request.get('candidate') and preview_base != node:
            raise ValueError(f'this preview was made on {preview_base or "the defaults"}, not on {node}; preview on {node} first')
        record = tree.amend_node(current, model, node, params, request.get('label'), request.get('request'), request.get('note'))
        stale = [name for name, tag in tree.view(current, model)['tags'].items() if tag['stale']]
        return dict(record, stale_tags=stale)
    raise ValueError('mode must be branch or amend')


class Handler(BaseHTTPRequestHandler):
    server_version = 'DraftToPart'

    def log_message(self, fmt, *args):
        if '/api/state' not in (args[0] if args else ''):
            super().log_message(fmt, *args)

    def reply(self, status, data, content_type='application/json'):
        if content_type == 'application/json':
            payload = json.dumps(contract_mod.clean(data), ensure_ascii=False, allow_nan=False).encode()
        else:
            payload = data
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(payload)

    def fail(self, error):
        if isinstance(error, loader.ModelError):
            self.reply(409, dict(error=str(error), detail=error.detail, model_error=True))
        elif isinstance(error, (ValueError, KeyError, TypeError)):
            self.reply(400, dict(error=str(error) if not isinstance(error, KeyError) else f'missing field {error}'))
        else:
            self.reply(500, dict(error=f'{type(error).__name__}: {error}', detail=traceback.format_exc(limit=6)))

    def static(self, path):
        if not path.is_file():
            self.reply(404, dict(error='not found'))
            return
        mime = mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
        if mime.startswith('text/') or mime in ('application/javascript', 'application/json'):
            mime += '; charset=utf-8'
        self.reply(200, path.read_bytes(), mime)

    def do_GET(self):
        url = urlparse(self.path)
        query = {key: values[-1] for key, values in parse_qs(url.query).items()}
        route = url.path
        try:
            if route in ('/', '/index.html'):
                self.static(WEB / 'index.html')
            elif route in ('/app.js', '/app.css', '/tree.js', '/history.html'):
                self.static(WEB / route.lstrip('/'))
            elif route == '/history':
                self.static(WEB / 'history.html')
            elif route.startswith('/vendor/three-cad-viewer.'):
                name = route.rsplit('/', 1)[1]
                if name not in ('three-cad-viewer.js', 'three-cad-viewer.css'):
                    raise ValueError('not found')
                path = project().root / 'node_modules' / 'three-cad-viewer' / 'dist' / name
                if not path.exists():
                    self.reply(404, dict(error='Run "npm ci" in the project folder to install the 3D viewer.'))
                    return
                self.static(path)
            elif route == '/guide' or route.startswith('/guide/'):
                base = (project().root / 'guide').resolve()
                target = (base / (route[len('/guide'):].lstrip('/') or 'index.html')).resolve()
                if base not in target.parents:
                    raise ValueError('not found')
                self.static(target)
            elif route == '/api/state':
                self.reply(200, state())
            elif route == '/api/design':
                current = project()
                self.reply(200, designs.design_payload(current, current.model(), query.get('design')))
            elif route == '/api/scene':
                self.reply(200, geometry.scene(_evaluation_for(query)))
            elif route == '/api/candidate':
                self.reply(200, designs.load_candidate(project(), query.get('id', '')))
            elif route == '/api/context':
                self.reply(200, designs.read_context(project()))
            elif route == '/api/tree':
                current = project()
                self.reply(200, tree.view(current, current.model()))
            elif route == '/api/history':
                self.reply(200, history.tree(project().root))
            elif route == '/api/history/commit':
                self.reply(200, history.commit_detail(project().root, query.get('sha', '')))
            else:
                self.reply(404, dict(error='not found'))
        except Exception as error:
            self.fail(error)

    def do_POST(self):
        try:
            origin = self.headers.get('Origin')
            if origin not in (None, f'http://{self.headers.get("Host")}'):
                raise ValueError('cross-origin requests are refused')
            length = int(self.headers.get('Content-Length', 0))
            if not 0 < length <= MAX_BODY:
                raise ValueError('request body missing or too large')
            request = json.loads(self.rfile.read(length))
            if not isinstance(request, dict):
                raise ValueError('request body must be a JSON object')
            current = project()
            route = urlparse(self.path).path
            if route == '/api/preview':
                result = designs.preview(current, current.model(), request)
            elif route == '/api/proposal/dismiss':
                designs.dismiss_proposal(current)
                result = dict(status='dismissed')
            elif route == '/api/context':
                result = designs.write_context(current, current.model(), request)
            elif route == '/api/tree/node':
                result = tree_node(current, current.model(), request)
                if request.get('candidate'):
                    designs.dismiss_proposal(current)
            elif route == '/api/tree/node/update':
                result = tree.update_node(current, request.get('node'), request.get('status'), request.get('label'),
                                          request.get('request'), request.get('note'))
            elif route == '/api/tree/tag':
                result = tree.save_tag(current, current.model(), request.get('name'), request.get('node'),
                                       request.get('label', ''), request.get('note'))
            elif route == '/api/tree/tag/delete':
                result = tree.delete_tag(current, request.get('name'))
            elif route == '/api/tree/verify':
                result = tree.verify_tag(current, current.model(), request.get('tag'))
            elif route == '/api/measure':
                evaluation = _evaluation_for(request)
                if request.get('scene_id') and request['scene_id'] != evaluation.revision:
                    raise ValueError('the design changed since these items were picked; pick again')
                result = geometry.measure(evaluation, request.get('ids'))
                path = current.out / 'last_measurement.json'
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(result, indent=2))
            elif route == '/api/export':
                evaluation = _evaluation_for(request)
                ref = (request.get('design') or designs.DEFAULT).replace(':', '-')
                folder = current.out / 'export' / f'{ref}-{evaluation.revision[:8]}'
                written = geometry.export(evaluation, folder)
                result = dict(folder=str(folder.relative_to(current.root)),
                              files=[str(path.relative_to(current.root)) for path in written],
                              checks_passed=evaluation.passed)
            else:
                self.reply(404, dict(error='not found'))
                return
            self.reply(200, result)
        except Exception as error:
            self.fail(error)


def serve(port=8765, host='127.0.0.1', open_browser=True):
    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    base = f'http://{host}:{port}'
    print(f'DraftToPart workbench: {base}  (project: {project().root})', flush=True)
    if open_browser:
        # The first start in a project opens the guide; later starts open the workbench.
        marker = project().out / '.guide-shown'
        first = not marker.exists()
        url = base + ('/guide/' if first else '/')
        try:
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.touch()
        except OSError:
            pass
        print(f'Opening {"the guide" if first else "the workbench"} in your browser: {url}', flush=True)
        threading.Timer(0.3, webbrowser.open, [url]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
