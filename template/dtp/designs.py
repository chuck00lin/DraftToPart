"""Named designs, candidates (previews) and the browser/agent shared context.

- designs/<name>.json   saved parameter sets, committed to git
- out/candidates/<id>.json   every preview, with its diff and checks
- out/proposal.json     the latest preview; the browser shows it automatically
- out/context.json      what the user is looking at / has selected in the browser
"""
import json
import re
import time
from dataclasses import asdict

from . import contract as contract_mod
from . import geometry
from . import loader

DEFAULT = 'default'
NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,59}')


def _now():
    return time.strftime('%Y-%m-%dT%H:%M:%S%z')


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(contract_mod.clean(data), indent=2, ensure_ascii=False))
    temporary.replace(path)


def list_designs(project, model):
    result = [dict(name=DEFAULT, label='Default values in model.py', note='', saved=False)]
    for path in sorted(project.designs.glob('*.json')):
        try:
            data = json.loads(path.read_text())
        except ValueError:
            result.append(dict(name=path.stem, label=path.stem, note='unreadable JSON', saved=True, broken=True))
            continue
        result.append(dict(name=path.stem, label=data.get('label') or path.stem, note=data.get('note', ''), saved=True))
    return result


def resolve(project, model, ref):
    """ref is a design name or 'candidate:<id>'. Returns (params, meta)."""
    ref = ref or DEFAULT
    if ref.startswith('candidate:'):
        data = load_candidate(project, ref.split(':', 1)[1])
        params, notes = contract_mod.coerce(model, data['params'], fill_missing=True, drop_unknown=True)
        return params, dict(name=ref, label=f'Candidate {data["id"][:8]}', note=data.get('note', ''), candidate=data, notes=notes)
    if ref == DEFAULT:
        return model.Params(), dict(name=DEFAULT, label='Default values in model.py', note='', notes=[])
    if not NAME.fullmatch(ref):
        raise ValueError(f'invalid design name: {ref}')
    path = project.designs / f'{ref}.json'
    if not path.exists():
        raise ValueError(f'no saved design named "{ref}"')
    data = json.loads(path.read_text())
    params, notes = contract_mod.coerce(model, data.get('params', {}), fill_missing=True, drop_unknown=True)
    return params, dict(name=ref, label=data.get('label') or ref, note=data.get('note', ''), notes=notes)


def design_payload(project, model, ref):
    params, meta = resolve(project, model, ref)
    evaluation = geometry.evaluate(model, params)
    return dict(meta, **evaluation.summary())


def load_candidate(project, candidate_id):
    if not re.fullmatch(r'[0-9a-f]{16}', candidate_id or ''):
        raise ValueError('invalid candidate id')
    path = project.out / 'candidates' / f'{candidate_id}.json'
    if not path.exists():
        raise ValueError(f'unknown candidate {candidate_id}; run a preview first')
    return json.loads(path.read_text())


def preview(project, model, request):
    """Build base + changes, compare with base, store as a candidate and make it the proposal."""
    base_ref = request.get('base') or DEFAULT
    changes = request.get('changes')
    if not isinstance(changes, dict) or not changes:
        raise ValueError('changes must be a non-empty object of parameter -> new value')
    base_params, base_meta = resolve(project, model, base_ref)
    if request.get('revision') and request['revision'] != contract_mod.revision(model, base_params):
        raise ValueError('the base design or model.py changed since you read it; read it again')
    unknown = sorted(set(changes) - set(asdict(base_params)))
    if unknown:
        raise ValueError(f'unknown parameter(s): {", ".join(unknown)}')
    # Previewing on top of a candidate keeps comparing against the saved design it started from.
    origin_ref = base_meta['candidate']['base'] if 'candidate' in base_meta else base_ref
    origin_params = resolve(project, model, origin_ref)[0] if origin_ref != base_ref else base_params
    params, _ = contract_mod.coerce(model, {**asdict(base_params), **changes})
    before = geometry.evaluate(model, origin_params)
    after = geometry.evaluate(model, params)
    changes = {key: value for key, value in asdict(params).items() if asdict(origin_params)[key] != value}
    base_ref = origin_ref
    old = {n['id']: n['value'] for n in before.graph['nodes'] if n['kind'] in ('input', 'derived')}
    new = {n['id']: n['value'] for n in after.graph['nodes'] if n['kind'] in ('input', 'derived')}
    labels = {n['id']: n['label'] for n in after.graph['nodes']}
    diff = [dict(id=key, label=labels.get(key, key), before=old.get(key), after=new.get(key))
            for key in sorted(set(old) | set(new)) if old.get(key) != new.get(key)]
    geometry_diff = []
    for name in sorted(set(before.metrics) | set(after.metrics)):
        a, b = before.metrics.get(name), after.metrics.get(name)
        if a is None or b is None:
            geometry_diff.append(dict(part=name, change='added' if a is None else 'removed'))
            continue
        volume = abs(a['volume'] - b['volume']) > 1e-6
        moved = any(abs(x - y) > 1e-6 for x, y in zip(a['bbox'], b['bbox']))
        if volume or moved:
            geometry_diff.append(dict(part=name, change='resized' if volume else 'moved',
                                      volume_before=a['volume'], volume_after=b['volume'],
                                      size_before=[a['bbox'][i + 3] - a['bbox'][i] for i in range(3)],
                                      size_after=[b['bbox'][i + 3] - b['bbox'][i] for i in range(3)]))
    candidate = dict(id=after.revision, created=_now(), source=request.get('source', 'agent'),
                     note=str(request.get('note', ''))[:500], base=base_ref, base_revision=before.revision,
                     model_fingerprint=model.fingerprint, changes=contract_mod.clean(changes),
                     params=contract_mod.clean(asdict(params)), diff=diff, geometry_diff=geometry_diff,
                     checks=after.checks, passed=after.passed,
                     scope='Checks cover what the framework and checks() test: valid solids, overlap in the '
                           'displayed layout and the model\'s own checks. They are not a fit, strength or print test.')
    _write(project.out / 'candidates' / f'{after.revision}.json', candidate)
    _write(project.out / 'proposal.json', dict(id=after.revision, created=candidate['created'], source=candidate['source'],
                                               base=base_ref, note=candidate['note']))
    return candidate


def proposal(project):
    path = project.out / 'proposal.json'
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except ValueError:
        return None


def dismiss_proposal(project):
    (project.out / 'proposal.json').unlink(missing_ok=True)


def save(project, model, request):
    """Save a previewed candidate under a new name. Saves never overwrite."""
    name = request.get('name', '')
    if not NAME.fullmatch(name) or name == DEFAULT:
        raise ValueError('name must be 1-60 letters, digits, - or _, and not "default"')
    candidate = load_candidate(project, request.get('candidate', ''))
    if candidate['model_fingerprint'] != model.fingerprint:
        raise ValueError('model.py changed after this preview; preview again before saving')
    params, _ = contract_mod.coerce(model, candidate['params'])
    path = project.designs / f'{name}.json'
    project.designs.mkdir(exist_ok=True)
    record = dict(label=str(request.get('label') or name)[:120], note=str(request.get('note') or candidate.get('note') or '')[:1000],
                  params=contract_mod.clean(asdict(params)), saved=_now(), based_on=candidate['base'],
                  checks_passed=candidate['passed'])
    try:
        with path.open('x') as stream:
            json.dump(record, stream, indent=2, ensure_ascii=False)
            stream.write('\n')
    except FileExistsError:
        raise ValueError(f'a design named "{name}" already exists; choose another name')
    return dict(name=name, path=str(path.relative_to(project.root)))


def write_context(project, model, request):
    """The browser reports what the user is looking at; agents read it back."""
    ref = request.get('design') or DEFAULT
    params, meta = resolve(project, model, ref)
    evaluation = geometry.evaluate(model, params)
    nodes = {n['id']: n for n in evaluation.graph['nodes']}
    selected = request.get('selected')
    if selected is not None and selected not in nodes:
        raise ValueError('unknown selected node')
    picked = [item for item in request.get('picked', []) if isinstance(item, str)][:2]
    camera = request.get('camera') if isinstance(request.get('camera'), dict) else None
    context = dict(updated=_now(), design=ref, label=meta['label'], revision=evaluation.revision,
                   selected=nodes.get(selected), picked=picked, camera=camera,
                   viewing_candidate=ref.startswith('candidate:'))
    last = project.out / 'last_measurement.json'
    if last.exists():
        measurement = json.loads(last.read_text())
        if measurement.get('scene_id') == evaluation.revision:
            context['last_measurement'] = measurement
    _write(project.out / 'context.json', context)
    return dict(status='shared', revision=evaluation.revision)


def read_context(project):
    path = project.out / 'context.json'
    if not path.exists():
        return dict(status='The browser has not reported a selection yet. Open the workbench and click something.')
    return json.loads(path.read_text())


def current_project():
    return loader.PROJECT
