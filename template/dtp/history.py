"""Design history straight from git: commits are the nodes, the working tree is the draft.

Commit messages written as

    Short summary
    Request: what the user asked for, in their words
    Change: what changed in the model or parameters
    Verified: what was checked, and what was not

are shown as structured cards. Parameter changes are recomputed from the
design-tree node files a commit touched, so they never depend on hand-written numbers.
"""
import json
import re
import subprocess

SECTIONS = ('Request', 'Change', 'Verified')
ALIASES = {'request': 'Request', 'change': 'Change', 'changes': 'Change', 'verified': 'Verified', 'verify': 'Verified',
           '原話': 'Request', '變更': 'Change', '驗證': 'Verified'}
_SECTION = re.compile(r'^(' + '|'.join(map(re.escape, ALIASES)) + r')\s*[:：]\s*(.*)$', re.IGNORECASE)


def _git(root, *args):
    result = subprocess.run(['git', '-C', str(root), *args], capture_output=True, text=True, check=False)
    return result.stdout if result.returncode == 0 else ''


def parse_message(message):
    lines = message.strip('\n').split('\n')
    summary, body, current = lines[0].strip(), {}, None
    for line in lines[1:]:
        match = _SECTION.match(line.strip())
        if match:
            current = ALIASES[match.group(1).lower()] if match.group(1).lower() in ALIASES else ALIASES[match.group(1)]
            body[current] = match.group(2)
        elif current and line.strip() and not re.match(r'^(Co-Authored-By|Signed-off-by|Claude-Session)\b', line.strip()):
            body[current] += '\n' + line.strip()
    return summary, body


def _params(text):
    try:
        return (json.loads(text) if text else {}).get('params', {})
    except ValueError:
        return {}


def _file_at(root, rev, path):
    result = subprocess.run(['git', '-C', str(root), 'show', f'{rev}:{path}'], capture_output=True, text=True, check=False)
    return result.stdout if result.returncode == 0 else ''


def design_changes(root, base, rev, files):
    found = []
    for status, path in files:
        if not (path.startswith('tree/nodes/') and path.endswith('.json')):
            continue
        old = _file_at(root, base, path) if base else ''
        new = (root / path).read_text() if rev == 'WORKTREE' and (root / path).exists() else _file_at(root, rev, path) if rev != 'WORKTREE' else ''
        a, b = _params(old), _params(new)
        changes = [dict(key=k, before=a.get(k), after=b.get(k)) for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)]
        found.append(dict(path=path, status=status, changes=changes))
    return found


def _changed(root, base, rev):
    out = _git(root, 'diff', '--name-status', base, rev) if base else _git(root, 'show', '--pretty=', '--name-status', rev)
    return [tuple(line.split('\t', 1)) for line in out.splitlines() if '\t' in line]


def commits(root, limit=200):
    fmt = '%H%x1f%h%x1f%P%x1f%an%x1f%aI%x1f%D%x1f%B%x1e'
    out = []
    for record in _git(root, 'log', '--all', '--topo-order', f'--max-count={limit}', f'--format={fmt}').split('\x1e'):
        if not record.strip():
            continue
        sha, short, parents, author, date, refs, message = record.lstrip('\n').split('\x1f', 6)
        summary, body = parse_message(message)
        out.append(dict(sha=sha, short=short, parents=parents.split(), author=author, date=date,
                        refs=[r.strip() for r in refs.split(',') if r.strip()], summary=summary, sections=body,
                        structured=all(k in body for k in SECTIONS)))
    return out


def commit_detail(root, sha):
    if not re.fullmatch(r'[0-9a-f]{7,40}', sha or ''):
        raise ValueError('invalid commit id')
    parents = _git(root, 'log', '-1', '--format=%P', sha).split()
    base = parents[0] if parents else None
    files = _changed(root, base, sha)
    return dict(sha=sha, files=[dict(status=s, path=p) for s, p in files], design=design_changes(root, base, sha, files),
                message=_git(root, 'log', '-1', '--format=%B', sha))


def worktree(root):
    files = []
    for line in _git(root, 'status', '--porcelain').splitlines():
        if line.strip():
            code, path = line[:2].strip() or '?', line[3:]
            files.append(('A' if code == '?' else code[0], path))
    head = _git(root, 'rev-parse', '--verify', '-q', 'HEAD').strip()
    return dict(head=head, files=[dict(status=s, path=p) for s, p in files],
                design=design_changes(root, head or None, 'WORKTREE', files))


def tree(root):
    if not (root / '.git').exists():
        return dict(enabled=False, reason='This project is not a git repository. Run "git init" to keep a design history.')
    return dict(enabled=True, branch=_git(root, 'rev-parse', '--abbrev-ref', 'HEAD').strip(),
                branches=[b.strip('* ').strip() for b in _git(root, 'branch', '--list').splitlines()],
                commits=commits(root), worktree=worktree(root))
