"""Create a new DraftToPart project in a folder you choose. Standard library only.

    python3 create_project.py ~/designs/phone-stand
    python3 create_project.py ~/designs/phone-stand --setup   # also install dependencies

The new folder is independent: its own model, design tree, outputs and git
history. Nothing is shared with this repository after it is created.
"""
import argparse
import shutil
import subprocess
import sys
from pathlib import Path

SOURCE = Path(__file__).resolve().parent
TEMPLATE = SOURCE / 'template'
GUIDE = SOURCE / 'docs'
SKIP = {'.venv', 'node_modules', 'out', '__pycache__', '.pytest_cache', '.DS_Store'}


def _ignore(folder, names):
    skipped = {name for name in names if name in SKIP or name.endswith('.pyc')}
    if Path(folder).name in ('nodes', 'tags') and Path(folder).parent.name == 'tree':
        skipped |= {name for name in names if name != '.gitkeep'}  # a new project starts with an empty design tree
    return skipped


def create(destination):
    root = Path(destination).expanduser().resolve()
    if root == SOURCE or SOURCE in root.parents:
        raise ValueError('Choose a folder outside the DraftToPart repository.')
    if root.exists() and (not root.is_dir() or any(root.iterdir())):
        raise ValueError(f'{root} already exists and is not empty. Choose a new or empty folder; nothing was changed.')
    root.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(TEMPLATE, root, ignore=_ignore, dirs_exist_ok=True)
    shutil.copytree(GUIDE, root / 'guide', ignore=_ignore)
    committed = False
    if shutil.which('git'):
        subprocess.run(['git', 'init', '-q', str(root)], check=True)
        subprocess.run(['git', '-C', str(root), 'add', '-A'], check=True)
        result = subprocess.run(['git', '-C', str(root), 'commit', '-q', '-m', 'Start from the DraftToPart template'],
                                capture_output=True, text=True)
        committed = result.returncode == 0
    return root, committed


def setup(root):
    steps = [['uv', 'venv', '--python', '3.11'], ['uv', 'pip', 'install', '-r', 'requirements.txt'], ['npm', 'ci']]
    for tool in ('uv', 'npm'):
        if not shutil.which(tool):
            print(f'Skipping setup: "{tool}" was not found. Install it, then run the commands below.')
            return False
    for step in steps:
        print('$', ' '.join(step), flush=True)
        if subprocess.run(step, cwd=root).returncode:
            print('Setup stopped at the step above.')
            return False
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('folder', nargs='?', help='new or empty folder for your project (asked for if omitted)')
    parser.add_argument('--setup', action='store_true', help='also create the Python environment and install the 3D viewer')
    args = parser.parse_args()
    folder = args.folder
    if not folder:
        if not sys.stdin.isatty():
            parser.error('give the project folder, for example: python3 create_project.py ~/designs/my-part')
        folder = input('Project folder (new or empty): ').strip()
        if not folder:
            parser.error('a project folder is required; there is no default location')
    try:
        root, committed = create(folder)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.exit(1, f'{error}\n')
    print(f'Created {root}')
    if not committed:
        print('(git: no first commit made. Set your git name and email, then commit the template yourself.)')
    ready = setup(root) if args.setup else False
    python = r'.venv\Scripts\python' if sys.platform == 'win32' else '.venv/bin/python'
    print('\nNext steps:')
    print(f'  cd "{root}"')
    if not ready:
        print('  uv venv --python 3.11')
        print('  uv pip install -r requirements.txt')
        print('  npm ci')
    print(f'  {python} -m dtp serve          # then open http://127.0.0.1:8765')
    print('  claude   (or codex)            # in a second terminal, in the same folder')
    print('Read the guide at http://127.0.0.1:8765/guide/ once the workbench is running.')


if __name__ == '__main__':
    main()
