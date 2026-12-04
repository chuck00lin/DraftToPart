import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / 'template'))

from dtp import loader  # noqa: E402


def _load_create_project():
    spec = importlib.util.spec_from_file_location('create_project', REPO / 'create_project.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def project(tmp_path):
    """A fresh project created exactly the way a user creates one."""
    root, _ = _load_create_project().create(tmp_path / 'my part')
    current = loader.set_root(root)
    yield current
    loader.set_root(REPO / 'template')


@pytest.fixture
def create_project():
    return _load_create_project()


def write_model(project, text):
    project.model_file.write_text(text)
