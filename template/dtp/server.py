"""Local workbench server. Binds to 127.0.0.1 only; there is no login and no remote access.

The browser and coding agents use the same HTTP API (see AGENTS.md).
"""
import json
import mimetypes
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import contract as contract_mod
from . import designs, geometry, history, loader

WEB = Path(__file__).resolve().parent / 'web'
MAX_BODY = 200_000


def project():
    return loader.PROJECT


def state():
    """Cheap status the browser polls: model health, designs, latest proposal."""
    current = project()
    result = dict(project=current.root.name, fingerprint=current.fingerprint(), proposal=designs.proposal(current))
    try:
        model = current.model()
        result.update(model=dict(ok=True, title=model.title), designs=designs.list_designs(current, model))
    except loader.ModelError as error:
        result.update(model=dict(ok=False, error=str(error), detail=error.detail), designs=[])
    return result


def _evaluation_for(query):
    current = project()
    model = current.model()
    params, _ = designs.resolve(current, model, query.get('design') or designs.DEFAULT)
    return geometry.evaluate(model, params)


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
            elif route in ('/app.js', '/app.css', '/history.html'):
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
            elif route == '/api/designs':
                current = project()
                self.reply(200, designs.list_designs(current, current.model()))
            elif route == '/api/design':
                current = project()
                self.reply(200, designs.design_payload(current, current.model(), query.get('design')))
            elif route == '/api/scene':
                self.reply(200, geometry.scene(_evaluation_for(query)))
            elif route == '/api/candidate':
                self.reply(200, designs.load_candidate(project(), query.get('id', '')))
            elif route == '/api/context':
                self.reply(200, designs.read_context(project()))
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
            elif route == '/api/save':
                result = designs.save(current, current.model(), request)
            elif route == '/api/proposal/dismiss':
                designs.dismiss_proposal(current)
                result = dict(status='dismissed')
            elif route == '/api/context':
                result = designs.write_context(current, current.model(), request)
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


def serve(port=8765, host='127.0.0.1'):
    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    print(f'DraftToPart workbench: http://{host}:{port}  (project: {project().root})', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
