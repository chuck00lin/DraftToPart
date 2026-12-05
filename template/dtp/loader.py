"""Load the user's model.py and reload it whenever its source changes.

The project root is the folder that contains model.py. Every top-level .py file
in that folder counts as model source: editing a helper module also reloads.
"""
import dataclasses
import hashlib
import importlib.util
import inspect
import os
import sys
import threading
import traceback
from pathlib import Path

_LOCK = threading.RLock()
_ROOTS = set()  # every project folder loaded so far (the live one and snapshots of old versions)


class ModelError(Exception):
    """model.py could not be loaded or does not follow the interface."""

    def __init__(self, message, detail=''):
        super().__init__(message)
        self.detail = detail


class Project:
    def __init__(self, root=None):
        root = root or os.environ.get('DTP_ROOT') or Path(__file__).resolve().parent.parent
        self.root = Path(root).resolve()
        self.model_file = self.root / 'model.py'
        self.out = self.root / 'out'
        self._loaded = None  # (fingerprint, Model | ModelError)

    def source_files(self):
        return sorted(path for path in self.root.glob('*.py') if path.is_file())

    def fingerprint(self):
        digest = hashlib.sha256()
        for path in self.source_files():
            digest.update(path.name.encode() + b'\0' + path.read_bytes() + b'\0')
        return digest.hexdigest()[:16]

    def model(self):
        """Return the current Model, reloading if any source file changed. Raises ModelError."""
        with _LOCK:
            if not self.model_file.exists():
                raise ModelError('model.py is missing from the project folder')
            fingerprint = self.fingerprint()
            if self._loaded is None or self._loaded[0] != fingerprint:
                try:
                    loaded = Model(self, fingerprint)
                except ModelError as error:
                    loaded = error
                except Exception as error:  # syntax errors, import errors, exceptions at import time
                    loaded = ModelError(f'model.py failed to load: {type(error).__name__}: {error}', traceback.format_exc(limit=8))
                self._loaded = (fingerprint, loaded)
            if isinstance(self._loaded[1], ModelError):
                raise self._loaded[1]
            return self._loaded[1]


class Model:
    def __init__(self, project, fingerprint):
        self.project = project
        self.fingerprint = fingerprint
        self.source = project.model_file.read_text(encoding='utf-8')
        root = str(project.root)
        _ROOTS.add(project.root)
        if root in sys.path:
            sys.path.remove(root)
        sys.path.insert(0, root)  # this folder's helper modules win over another version's
        # Forget helper modules imported from any project folder so they reload from this one.
        for name, module in list(sys.modules.items()):
            path = getattr(module, '__file__', None)
            if path and Path(path).resolve().parent in _ROOTS:
                del sys.modules[name]
        spec = importlib.util.spec_from_file_location(f'dtp_model_{fingerprint}', project.model_file)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        try:
            spec.loader.exec_module(module)
        finally:
            sys.modules.pop(spec.name, None)
        self.module = module

        self.Params = getattr(module, 'Params', None)
        if not (inspect.isclass(self.Params) and dataclasses.is_dataclass(self.Params)):
            raise ModelError('model.py must define Params as a @dataclass with a default for every field')
        try:
            self.Params()
        except TypeError as error:
            raise ModelError(f'Params needs a default value for every field: {error}')
        build = getattr(module, 'build', None)
        if not callable(build):
            raise ModelError('model.py must define build(p, d) returning a dict of part name -> shape')
        self._build = build
        self._derive = getattr(module, 'derive', None)
        self._checks = getattr(module, 'checks', None)
        self.labels = dict(getattr(module, 'LABELS', {}) or {})
        self.units = dict(getattr(module, 'UNITS', {}) or {})
        self.choices = {key: tuple(value) for key, value in (getattr(module, 'CHOICES', {}) or {}).items()}
        self.requirements = list(getattr(module, 'REQUIREMENTS', []) or [])
        self.colors = dict(getattr(module, 'COLORS', {}) or {})
        self.check_interference = bool(getattr(module, 'CHECK_INTERFERENCE', True))
        self.roles = {str(k): str(v) for k, v in (getattr(module, 'ROLES', {}) or {}).items()}
        bad = sorted(set(self.roles.values()) - {'printed', 'reference', 'keepout'})
        if bad:
            raise ModelError(f'ROLES values must be printed, reference or keepout (got {bad})')
        from .printability import UP
        self.print_up = {str(k): str(v).upper() for k, v in (getattr(module, 'PRINT_UP', {}) or {}).items()}
        bad = sorted(set(self.print_up.values()) - set(UP))
        if bad:
            raise ModelError(f'PRINT_UP values must be one of {", ".join(UP)} (got {bad})')
        self.title = getattr(module, 'TITLE', None) or project.root.name

    def role(self, part):
        return self.roles.get(part, 'printed')

    def derive(self, params):
        if self._derive is None:
            return {}
        result = self._derive(params)
        if not isinstance(result, dict):
            raise ModelError('derive(p) must return a dict')
        return result

    def build(self, params, derived):
        if len(inspect.signature(self._build).parameters) >= 2:
            return self._build(params, derived)
        return self._build(params)

    def checks(self, params, derived, parts):
        if self._checks is None:
            return []
        count = len(inspect.signature(self._checks).parameters)
        args = (params, derived, parts)[:max(1, min(count, 3))]
        return self._checks(*args)


PROJECT = Project()


def set_root(root):
    """Point the framework at another project folder (used by tests)."""
    global PROJECT
    PROJECT = Project(root)
    return PROJECT
