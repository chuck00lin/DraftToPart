"""Build, check, tessellate, measure and export, always from the user's model.

All OCCT work is serialized with one lock. Results are cached by revision
(model source fingerprint + parameter values), so the browser and the agent
looking at the same design share one build.
"""
import json
import threading
import time
from collections import OrderedDict
from dataclasses import asdict

from . import contract as contract_mod
from . import printability

CAD_LOCK = threading.RLock()
PALETTE = ['#4f7cac', '#e0a458', '#7fb069', '#c96480', '#8e7dbe', '#5fb3b3', '#d17a22', '#9aa7b0']
_CACHE = OrderedDict()
_CACHE_SIZE = 6


def bbox(shape):
    box = shape.bounding_box()
    return [box.min.X, box.min.Y, box.min.Z, box.max.X, box.max.Y, box.max.Z]


def _as_shape(name, value):
    if hasattr(value, 'part') and not hasattr(value, 'wrapped'):  # BuildPart context
        value = value.part
    if not hasattr(value, 'wrapped') or not hasattr(value, 'bounding_box'):
        raise ValueError(f'build() returned {type(value).__name__} for part "{name}"; expected a build123d shape')
    return value


def _common_volume(a, b):
    result = a & b
    return 0.0 if result is None else result.volume


def _overlap(a, b):
    return not (a[3] < b[0] or b[3] < a[0] or a[4] < b[1] or b[4] < a[1] or a[5] < b[2] or b[5] < a[2])


class Evaluation:
    """One built design: params, derived values, parts, metrics and checks."""

    def __init__(self, model, params):
        self.model = model
        self.params = params
        self.revision = contract_mod.revision(model, params)
        self.created = time.time()
        self.derived = model.derive(params)
        result = model.build(params, self.derived)
        if not isinstance(result, dict) or not result:
            raise ValueError('build(p, d) must return a non-empty dict of part name -> shape')
        self.parts = {str(name): _as_shape(name, shape) for name, shape in result.items()}
        self.metrics = {}
        for name, shape in self.parts.items():
            self.metrics[name] = dict(volume=shape.volume, bbox=bbox(shape), solids=len(shape.solids()), role=model.role(name))
        self.checks = self._run_checks()
        self.passed = not any(c['severity'] == 'error' and not c['passed'] for c in self.checks)
        self.graph = contract_mod.contract(model, params, self.derived, self.metrics, self.checks)
        self.scene = None
        self.topology = None

    def _run_checks(self):
        found = []
        for name, shape in self.parts.items():
            valid = bool(shape.is_valid) and shape.volume > 0
            found.append(dict(id=f'valid_{name}', label=f'{name}: valid solid with volume', passed=valid, severity='error',
                              detail='' if valid else 'OCCT reports an invalid shape or zero volume', source='framework'))
            count = self.metrics[name]['solids']
            if count != 1 and self.model.role(name) == 'printed':
                found.append(dict(id=f'single_{name}', label=f'{name}: one connected solid', passed=False, severity='warning',
                                  detail=f'{count} separate solids; a printed part is usually one piece', source='framework'))
        if self.model.check_interference and len(self.parts) > 1:
            names = list(self.parts)
            hits = []
            for i, a in enumerate(names):
                for b in names[i + 1:]:
                    if self.model.role(a) != 'printed' and self.model.role(b) != 'printed':
                        continue  # reference objects and keep-out zones may overlap each other
                    if _overlap(self.metrics[a]['bbox'], self.metrics[b]['bbox']):
                        volume = _common_volume(self.parts[a], self.parts[b])
                        if volume > 1e-6:
                            hits.append(f'{a} ∩ {b}: {volume:.3f} mm³')
            found.append(dict(id='no_interference', label='Parts, reference objects and keep-out zones do not overlap', passed=not hits,
                              severity='error', detail='; '.join(hits), source='framework'))
        for name, shape in self.parts.items():
            if self.model.role(name) != 'printed':
                continue
            try:
                found.append(printability.check(name, shape, self.model.print_up.get(name, '+Z')))
            except Exception as error:
                found.append(dict(id=f'overhang_{name}', label=f'{name}: prints without support', passed=False, severity='warning',
                                  detail=f'could not analyse the surfaces: {type(error).__name__}: {error}', source='framework'))
        unknown = sorted(set(self.model.print_up) - set(self.parts))
        if unknown:
            found.append(dict(id='print_up_names', label='PRINT_UP names only parts that build() returns', passed=False, severity='warning',
                              detail=f'not a part: {", ".join(unknown)}', source='framework'))
        try:
            custom = self.model.checks(self.params, self.derived, self.parts) or []
        except Exception as error:
            custom = [dict(id='checks_error', label='checks() raised an error', passed=False, detail=f'{type(error).__name__}: {error}')]
        for index, item in enumerate(custom):
            if not isinstance(item, dict):
                continue
            found.append(dict(id=str(item.get('id', f'check_{index}')), label=str(item.get('label', item.get('id', 'check'))),
                              passed=bool(item.get('passed')), severity=item.get('severity', 'error'),
                              detail=str(item.get('detail', '')), source='model'))
        return found

    def summary(self):
        return dict(revision=self.revision, params=contract_mod.clean(asdict(self.params)),
                    derived=contract_mod.clean(self.derived), metrics=contract_mod.clean(self.metrics),
                    checks=self.checks, passed=self.passed, contract=contract_mod.clean(self.graph))


def evaluate(model, params):
    key = contract_mod.revision(model, params)
    with CAD_LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            return _CACHE[key]
        evaluation = Evaluation(model, params)
        _CACHE[key] = evaluation
        while len(_CACHE) > _CACHE_SIZE:
            _CACHE.popitem(last=False)
        return evaluation


def find(revision):
    return _CACHE.get(revision)


def scene(evaluation):
    """Tessellate for three-cad-viewer and keep an id -> topology map for exact measurement."""
    from build123d import Edge, Face, Vertex
    from ocp_tessellate.ocp_utils import get_edges, get_faces, get_vertices
    from ocp_tessellate.tessellator import tessellate
    with CAD_LOCK:
        if evaluation.scene is not None:
            return evaluation.scene
        colors = evaluation.model.colors
        leaves, topology = [], {}
        for index, (name, shape) in enumerate(evaluation.parts.items()):
            mesh = tessellate(shape.wrapped, evaluation.revision + name, 0.05, 0.05, 0.3)
            refs = {'faces': list(get_faces(shape.wrapped)), 'edges': list(get_edges(shape.wrapped)),
                    'vertices': list(get_vertices(shape.wrapped))}
            if len(mesh['triangles_per_face']) != len(refs['faces']) or len(mesh['segments_per_edge']) != len(refs['edges']):
                raise ValueError(f'{name}: mesh and topology do not line up; exact picking disabled')
            path = '/model/' + name
            topology[path] = shape
            for kind, items in refs.items():
                cls = {'faces': Face, 'edges': Edge, 'vertices': Vertex}[kind]
                for i, wrapped in enumerate(items):
                    topology[f'{path}/{kind}/{kind}_{i}'] = cls(wrapped)
            leaves.append(dict(id=path, name=name, type='shapes', subtype='solid',
                               shape={key: value.ravel().tolist() for key, value in mesh.items()},
                               state=[1, 1], color=colors.get(name, '#9aa7b0' if evaluation.model.role(name) != 'printed' else PALETTE[index % len(PALETTE)]),
                               alpha={'printed': 1.0, 'reference': 0.45, 'keepout': 0.2}[evaluation.model.role(name)],
                               loc=[[0, 0, 0], [0, 0, 0, 1]], renderback=False))
        evaluation.topology = topology
        evaluation.scene = dict(scene_id=evaluation.revision,
                                shapes=dict(version=3, id='/model', name='model', parts=leaves, loc=[[0, 0, 0], [0, 0, 0, 1]]),
                                metrics=contract_mod.clean(evaluation.metrics))
        return evaluation.scene


def measure(evaluation, ids):
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    if evaluation.topology is None:
        scene(evaluation)
    if not isinstance(ids, list) or not 1 <= len(ids) <= 2:
        raise ValueError('pick one item to inspect, or two to measure the distance between them')
    lookup = evaluation.topology
    if any(not isinstance(key, str) or key not in lookup for key in ids):
        raise ValueError('unknown item id; reopen the design and pick again')
    with CAD_LOCK:
        result = dict(scene_id=evaluation.revision, ids=ids, method='OCCT BRep', unit='mm', items=[])
        for key in ids:
            shape = lookup[key]
            box = bbox(shape)
            item = dict(id=key, bbox=box, size=[box[i + 3] - box[i] for i in range(3)])
            if '/faces/' in key:
                item['area_mm2'] = shape.area
            elif '/edges/' in key:
                item['length_mm'] = shape.length
                try:
                    item['radius_mm'] = shape.radius
                except Exception:
                    pass
            elif '/vertices/' in key:
                item['point'] = list(shape.center())
            else:
                item['volume_mm3'] = shape.volume
            result['items'].append(item)
        if len(ids) == 2:
            a, b = (lookup[key] for key in ids)
            distance = BRepExtrema_DistShapeShape(a.wrapped, b.wrapped)
            distance.Perform()
            if not distance.IsDone() or distance.NbSolution() < 1:
                raise ValueError('OCCT could not compute the distance')
            result['distance_mm'] = distance.Value()
            result['closest_points'] = [list(distance.PointOnShape1(1).Coord()), list(distance.PointOnShape2(1).Coord())]
            if all(key.count('/') == 2 for key in ids):
                result['overlap_volume_mm3'] = _common_volume(a, b)
        return contract_mod.clean(result)


def export(evaluation, folder):
    """One STL per printed part, a STEP assembly of the printed parts, and a STEP of everything."""
    from build123d import Compound, export_step, export_stl
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    with CAD_LOCK:
        printed = {name: shape for name, shape in evaluation.parts.items() if evaluation.model.role(name) == 'printed'}
        for name, shape in evaluation.parts.items():
            shape.label = name
        for name, shape in printed.items():
            path = folder / f'{name}.stl'
            export_stl(shape, str(path))
            written.append(path)
        path = folder / 'assembly.step'
        export_step(Compound(children=list(printed.values())), str(path))
        written.append(path)
        if len(printed) < len(evaluation.parts):
            path = folder / 'with-references.step'
            export_step(Compound(children=list(evaluation.parts.values())), str(path))
            written.append(path)
        (folder / 'design.json').write_text(json.dumps(evaluation.summary(), indent=2, ensure_ascii=False))
        written.append(folder / 'design.json')
    return written
