"""The design tree: the history of the design, and the heart of DraftToPart.

A node is one design change made on top of a parent node: the parameters it
sets, why, and the user's words that asked for it. A node's full design is the
model.py defaults with every ancestor's changes applied in order, root first.

A branch is a child grown from any node. Work added later on another line is
simply not on this one, so you can always go back to an early node and try
something else from there.

A tag is a name pinned to a node: a configuration you want to find again,
print or compare. Tags can be added, moved and removed at any time. Each tag
remembers the revision at which its checks last passed; if the node's design
changes later (an amended ancestor, a code change), the tag shows that it
needs checking again.

Amending a node rewrites its change in place: every descendant follows
parametrically. git records the code (model.py); this tree records the design.

  tree/nodes/<id>.json   one file per node (committed)
  tree/tags/<name>.json  one file per tag (committed)
"""
import datetime
import hashlib
import json
import re
import subprocess
from dataclasses import asdict

from . import contract as contract_mod

NODE_SCHEMA = 'draft-to-part/node-1'
TAG_SCHEMA = 'draft-to-part/tag-1'
STATUSES = ('adopted', 'draft', 'superseded', 'rejected')
NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,59}')


def node_dir(project):
    return project.root / 'tree' / 'nodes'


def tag_dir(project):
    return project.root / 'tree' / 'tags'


def valid_name(name, what='name'):
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise ValueError(f'{what} must be 1-60 letters, digits, - or _ (got {name!r})')
    return name


def _now():
    return datetime.datetime.now().astimezone().isoformat(timespec='milliseconds')


def digest(record):
    """Pins a node's change: its id, parent and parameters."""
    payload = dict(id=record['id'], parent=record.get('parent'), params=record.get('params', {}))
    return hashlib.sha256(json.dumps(contract_mod.clean(payload), sort_keys=True).encode()).hexdigest()[:12]


def _write(path, data, exclusive=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(contract_mod.clean(data), indent=2, ensure_ascii=False) + '\n'
    if exclusive:
        with path.open('x', encoding='utf-8') as stream:
            stream.write(text)
    else:
        path.write_text(text, encoding='utf-8')


def _git(project, *args):
    result = subprocess.run(['git', '-C', str(project.root), *args], capture_output=True, text=True, check=False)
    return result.stdout.strip() if result.returncode == 0 else ''


def code_version(project):
    """The commit of the model code a node was made with; '+changes' if model code was not committed yet."""
    head = _git(project, 'rev-parse', '--short', 'HEAD') or 'no-commit'
    dirty = _git(project, 'status', '--porcelain', '--', *[path.name for path in project.source_files()])
    return head + ('+changes' if dirty else '')


# ----------------------------------------------------------------------------- nodes

def catalog(project):
    """All nodes by id. Problems are reported on the node, never raised, so one bad file cannot hide the tree."""
    library = {}
    for path in sorted(node_dir(project).glob('*.json')):
        try:
            record = json.loads(path.read_text(encoding='utf-8'))
        except ValueError as error:
            library[path.stem] = dict(id=path.stem, label=path.stem, parent=None, params={}, status='draft', created='',
                                      problems=[f'not valid JSON: {error}'], broken=True)
            continue
        record['id'] = path.stem
        record.setdefault('params', {})
        record.setdefault('parent', None)
        record.setdefault('status', 'adopted')
        record['problems'] = []
        if record.get('revision') != digest(record):
            record['problems'].append('its change was edited by hand after it was saved; use "python -m dtp node amend" instead')
        if record['status'] not in STATUSES:
            record['problems'].append(f'unknown status {record["status"]!r}; use one of {", ".join(STATUSES)}')
        library[path.stem] = record
    for record in library.values():
        seen, current = set(), record['id']
        while current:
            if current in seen:
                record['problems'].append('its parents form a loop')
                record['broken'] = True
                break
            seen.add(current)
            parent = library[current].get('parent')
            if parent and parent not in library:
                if current == record['id']:
                    record['problems'].append(f'its parent {parent} does not exist')
                record['broken'] = True
                break
            current = parent
    return library


def ancestry(nid, library):
    """Node ids from the root down to nid."""
    chain = []
    while nid:
        if nid not in library:
            raise ValueError(f'no node {nid}')
        if nid in chain:
            raise ValueError(f'node {chain[0]} has parents that form a loop')
        chain.append(nid)
        nid = library[nid].get('parent')
    return chain[::-1]


def values(model, nid, library):
    """A node's full parameter values: the model.py defaults with every ancestor's change applied."""
    result = asdict(model.Params())
    for step in ancestry(nid, library):
        result.update(library[step]['params'])
    return result


def compose(model, nid, library):
    """(Params, notes) for a node. Parameters that no longer exist in model.py are ignored with a note."""
    if nid not in library:
        raise ValueError(f'no node {nid}')
    return contract_mod.coerce(model, values(model, nid, library), fill_missing=True, drop_unknown=True)


def change_against(model, library, parent, params):
    """The parameters of `params` that differ from the parent node (or from the defaults for a root)."""
    base = compose(model, parent, library)[0] if parent else model.Params()
    before, after = contract_mod.clean(asdict(base)), contract_mod.clean(asdict(params))
    return {key: value for key, value in after.items() if before.get(key) != value}


def save_node(project, model, name, params, parent=None, label='', request='', note='', status='adopted', source='agent'):
    """Grow a new node from `parent` (None: a new root) carrying the difference to `params`."""
    valid_name(name, 'node id')
    library = catalog(project)
    if name in library:
        raise ValueError(f'a node named {name} already exists; choose another id')
    if parent is not None and parent not in library:
        raise ValueError(f'no node {parent} to branch from')
    if status not in STATUSES:
        raise ValueError(f'status must be one of {", ".join(STATUSES)}')
    change = change_against(model, library, parent, params)
    if parent is not None and not change:
        raise ValueError(f'nothing differs from {parent}; change a value first (a node is one design change)')
    record = dict(schema=NODE_SCHEMA, label=(label or name)[:140], parent=parent, params=change, status=status,
                  request=request or '', note=note or '', source=source or 'agent', created=_now(), code=code_version(project))
    record['revision'] = digest(dict(record, id=name))
    try:
        _write(node_dir(project) / f'{name}.json', record, exclusive=True)
    except FileExistsError:
        raise ValueError(f'a node named {name} already exists; choose another id')
    return dict(record, id=name)


def amend_node(project, model, nid, params, label=None, request=None, note=None):
    """Replace a node's change in place. Every descendant follows; tags on them will need checking again."""
    library = catalog(project)
    if nid not in library:
        raise ValueError(f'no node {nid}')
    record = {key: value for key, value in library[nid].items() if key not in ('id', 'problems', 'broken')}
    record['params'] = change_against(model, library, record.get('parent'), params)
    for key, value in (('label', label), ('request', request), ('note', note)):
        if value is not None:
            record[key] = value
    record['amended'] = _now()
    record['revision'] = digest(dict(record, id=nid))
    _write(node_dir(project) / f'{nid}.json', record)
    descendants = [other for other in library if other != nid and nid in ancestry(other, library)]
    return dict(record, id=nid, descendants=descendants)


def update_node(project, nid, status=None, label=None, request=None, note=None):
    """Change what a node says about itself (status, label, words, note). Its design change stays the same."""
    path = node_dir(project) / f'{valid_name(nid, "node id")}.json'
    if not path.exists():
        raise ValueError(f'no node {nid}')
    record = json.loads(path.read_text(encoding='utf-8'))
    if status is not None:
        if status not in STATUSES:
            raise ValueError(f'status must be one of {", ".join(STATUSES)}')
        record['status'] = status
    for key, value in (('label', label), ('request', request), ('note', note)):
        if value is not None:
            record[key] = value
    _write(path, record)
    return dict(record, id=nid)


# ----------------------------------------------------------------------------- tags

def tags(project):
    found = {}
    for path in sorted(tag_dir(project).glob('*.json')):
        try:
            found[path.stem] = json.loads(path.read_text(encoding='utf-8'))
        except ValueError as error:
            found[path.stem] = dict(label=path.stem, node=None, error=f'not valid JSON: {error}')
    return found


def check(model, params):
    """Run every check on a design; the record a tag keeps."""
    from . import geometry
    evaluation = geometry.evaluate(model, params)
    failed = [c['label'] + (f' ({c["detail"]})' if c.get('detail') else '') for c in evaluation.checks
              if not c['passed'] and c['severity'] == 'error']
    return dict(revision=evaluation.revision, at=_now(), passed=evaluation.passed, failed=failed,
                how='framework checks (valid solids, no overlaps) and the checks() in model.py')


def save_tag(project, model, name, node, label='', note=None):
    """Pin a tag to a node (adds it, or moves it), and record its checks."""
    valid_name(name, 'tag name')
    library = catalog(project)
    if node not in library:
        raise ValueError(f'no node {node}')
    old = tags(project).get(name, {})
    params, _ = compose(model, node, library)
    record = dict(schema=TAG_SCHEMA, label=(label or old.get('label') or name)[:140],
                  note=note if note is not None else old.get('note', ''), node=node, verified=check(model, params))
    _write(tag_dir(project) / f'{name}.json', record)
    return dict(record, name=name)


def delete_tag(project, name):
    path = tag_dir(project) / f'{valid_name(name, "tag name")}.json'
    if not path.exists():
        raise ValueError(f'no tag {name}')
    path.unlink()
    return dict(deleted=name)


def verify_tag(project, model, name):
    saved = tags(project).get(name)
    if saved is None:
        raise ValueError(f'no tag {name}')
    library = catalog(project)
    params, _ = compose(model, saved['node'], library)
    saved['verified'] = check(model, params)
    _write(tag_dir(project) / f'{name}.json', saved)
    return dict(saved, name=name)


# ----------------------------------------------------------------------------- views

def key(project):
    """Changes whenever any node or tag file changes (the browser polls this)."""
    hasher = hashlib.sha256()
    for path in sorted(node_dir(project).glob('*.json')) + sorted(tag_dir(project).glob('*.json')):
        hasher.update(str(path.relative_to(project.root)).encode() + b'\0' + path.read_bytes() + b'\0')
    return hasher.hexdigest()[:16]


def view(project, model):
    """Nodes with their changes, children and tags; tags with their check state."""
    library = catalog(project)
    saved_tags = tags(project)
    defaults = asdict(model.Params())
    by_time = sorted(library.values(), key=lambda r: (r.get('created') or '', r['id']))
    children = {nid: [] for nid in library}
    roots = []
    for record in by_time:
        parent = record.get('parent')
        (children[parent] if parent in library else roots).append(record['id'])
    nodes = {}
    for nid, record in library.items():
        node = {k: v for k, v in record.items() if k != 'broken'}
        node['children'] = children[nid]
        node['tags'] = [name for name, tag in saved_tags.items() if tag.get('node') == nid]
        node['changes'] = []
        try:
            parent = record.get('parent')
            before = values(model, parent, library) if parent in library else defaults
            for name, value in record['params'].items():
                node['changes'].append(dict(name=name, label=model.labels.get(name, name), before=before.get(name), after=value,
                                            unknown=name not in defaults))
            _, notes = compose(model, nid, library)
            node['problems'] = node['problems'] + notes
        except ValueError as error:
            node['problems'] = node['problems'] + [str(error)]
        nodes[nid] = node
    tag_view = {}
    for name, saved in saved_tags.items():
        entry = dict(name=name, label=saved.get('label', name), note=saved.get('note', ''), node=saved.get('node'),
                     verified=saved.get('verified'), revision=None, stale=False, error=saved.get('error'))
        if entry['node'] in library and not entry['error']:
            try:
                params, _ = compose(model, entry['node'], library)
                entry['revision'] = contract_mod.revision(model, params)
                entry['stale'] = (entry['verified'] or {}).get('revision') != entry['revision']
            except ValueError as error:
                entry['error'] = str(error)
        elif not entry['error']:
            entry['error'] = f'its node {entry["node"]} does not exist'
        tag_view[name] = entry
    latest = by_time[-1]['id'] if by_time else None
    return dict(nodes=nodes, roots=roots, tags=tag_view, latest=latest, statuses=list(STATUSES))


def outline(project, model):
    """The tree as text for agents: depth first, root first, children indented under their parent."""
    data = view(project, model)
    lines = []

    def walk(nid, depth):
        node = data['nodes'][nid]
        pad = '  ' * depth
        tagged = ''.join(f' [tag {t}]' for t in node['tags'])
        change = ', '.join(f'{c["name"]}={json.dumps(c["after"], ensure_ascii=False)}' for c in node['changes']) or 'no change (root)'
        lines.append(f'{pad}{nid} ({node["status"]}){tagged}: {node["label"]}')
        lines.append(f'{pad}    sets {change}')
        if node.get('request'):
            lines.append(f'{pad}    words: "{node["request"]}"')
        for problem in node['problems']:
            lines.append(f'{pad}    PROBLEM: {problem}')
        for child in node['children']:
            walk(child, depth + 1)

    for root in data['roots']:
        walk(root, 0)
    for name, tag in data['tags'].items():
        state = ('error: ' + tag['error']) if tag['error'] else 'needs checking again' if tag['stale'] else \
            'checks pass' if (tag['verified'] or {}).get('passed') else 'checks FAIL'
        lines.append(f'tag {name} -> {tag["node"]}: {tag["label"]} ({state})')
    if not lines:
        return ('The design tree is empty. When the first design is ready, save it as the root node:\n'
                '  python -m dtp node save <id> --root --label "..." --request "<the user\'s words>"')
    return '\n'.join(lines)
