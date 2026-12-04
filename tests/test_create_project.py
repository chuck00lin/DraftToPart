"""create_project.py: user-chosen folder, never overwrites, copies only what a project needs."""
import pytest


def test_creates_an_independent_project(create_project, tmp_path):
    root, _ = create_project.create(tmp_path / 'folder with spaces' / 'phone stand')
    names = {path.name for path in root.iterdir()}
    assert {'model.py', 'AGENTS.md', 'CLAUDE.md', 'dtp', 'tree', 'tests', 'guide', 'requirements.txt', 'package.json'} <= names
    assert not names & {'.venv', 'node_modules', 'out'}
    assert (root / 'guide' / 'index.html').exists()
    assert [p.name for p in (root / 'tree' / 'nodes').iterdir()] == ['.gitkeep']
    assert not list(root.rglob('__pycache__'))
    assert (root / '.git').exists()


def test_refuses_nonempty_folders_and_the_repository(create_project, tmp_path):
    existing = tmp_path / 'existing'
    existing.mkdir()
    (existing / 'notes.txt').write_text('keep me')
    with pytest.raises(ValueError, match='not empty'):
        create_project.create(existing)
    assert (existing / 'notes.txt').read_text() == 'keep me'
    with pytest.raises(ValueError, match='outside'):
        create_project.create(create_project.SOURCE / 'inside')
    empty = tmp_path / 'empty'
    empty.mkdir()
    assert create_project.create(empty)[0] == empty.resolve()
