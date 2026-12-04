"""The design contract: one machine-readable description of the current design.

The browser and the agent read the same contract. Inputs come from Params,
derived values and their formulas from derive(), parts from build(). Formula
dependencies are extracted from the derive() source with Python's ast module;
values are always computed by running the real code.
"""
import ast
import hashlib
import json
import math
import types
import typing
from dataclasses import asdict, fields

ANGLE_HINTS = ('_deg', '_angle', 'angle_', 'degrees')


def clean(value):
    """JSON has no NaN/inf; tuples become lists."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {str(k): clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


# ----------------------------------------------------------------------------- inputs

def field_specs(model):
    """Type information for each Params field, used to validate and to build editors."""
    hints = typing.get_type_hints(model.Params, vars(model.module))
    defaults = asdict(model.Params())
    specs = {}
    for item in fields(model.Params):
        hint = hints.get(item.name, type(defaults[item.name]))
        nullable = False
        choices = model.choices.get(item.name)
        origin = typing.get_origin(hint)
        if origin in (typing.Union, types.UnionType):
            args = [a for a in typing.get_args(hint) if a is not type(None)]
            nullable = len(args) < len(typing.get_args(hint))
            hint = args[0] if len(args) == 1 else hint
            origin = typing.get_origin(hint)
        if origin is typing.Literal:
            choices = typing.get_args(hint)
            kind = 'choice'
        elif choices:
            kind = 'choice'
        elif hint is bool:
            kind = 'bool'
        elif hint is int:
            kind = 'int'
        elif hint is float:
            kind = 'float'
        elif hint is str:
            kind = 'str'
        elif origin in (tuple, list) or hint in (tuple, list):
            kind = 'list'
        else:
            kind = 'any'
        specs[item.name] = dict(kind=kind, nullable=nullable, choices=list(choices) if choices else None, default=clean(defaults[item.name]))
    return specs


def coerce(model, values, fill_missing=False, drop_unknown=False):
    """Validate a parameter dict against Params. Returns (Params instance, notes)."""
    if not isinstance(values, dict):
        raise ValueError('params must be an object')
    specs = field_specs(model)
    defaults = asdict(model.Params())
    notes = []
    unknown = sorted(set(values) - set(specs))
    if unknown:
        if not drop_unknown:
            raise ValueError(f'unknown parameter(s): {", ".join(unknown)}')
        notes.append(f'ignored parameter(s) no longer in Params: {", ".join(unknown)}')
    missing = sorted(set(specs) - set(values))
    if missing:
        if not fill_missing:
            raise ValueError(f'missing parameter(s): {", ".join(missing)}')
        notes.append(f'used model.py defaults for new parameter(s): {", ".join(missing)}')
    result = {}
    for name, spec in specs.items():
        value = values.get(name, defaults[name])
        result[name] = _coerce_one(name, value, spec, defaults[name])
    return model.Params(**result), notes


def _coerce_one(name, value, spec, default):
    if value is None:
        if spec['nullable'] or default is None:
            return None
        raise ValueError(f'{name} cannot be empty')
    kind = spec['kind']
    if kind == 'choice':
        if value not in spec['choices']:
            raise ValueError(f'{name} must be one of {spec["choices"]}')
        return value
    if kind == 'bool':
        if type(value) is not bool:
            raise ValueError(f'{name} must be true or false')
        return value
    if kind in ('int', 'float'):
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError(f'{name} must be a finite number')
        if kind == 'int':
            if not float(value).is_integer():
                raise ValueError(f'{name} must be a whole number')
            return int(value)
        return float(value)
    if kind == 'str':
        if not isinstance(value, str):
            raise ValueError(f'{name} must be text')
        return value
    if kind == 'list':
        if not isinstance(value, (list, tuple)):
            raise ValueError(f'{name} must be a list')
        return tuple(value) if isinstance(default, tuple) else list(value)
    return value


# ----------------------------------------------------------------------------- formulas

def formula_rules(source, params):
    """Map each derived key to {depends_on, formula, extracted} from the derive() source.

    Supported: d['k'] = expr, local helper variables, tuple assignment, if/else on
    inputs (only the branch that runs for these params), augmented assignment and
    `return {...}` dict literals. Anything else falls back to a conservative entry
    that depends on every input.
    """
    try:
        module = ast.parse(source)
    except SyntaxError:
        return {}, False
    function = next((node for node in module.body if isinstance(node, ast.FunctionDef) and node.name == 'derive'), None)
    if function is None:
        return {}, False
    p_name = function.args.args[0].arg if function.args.args else 'p'
    locals_, rules = {}, {}
    complete = True

    def refs(node, seen=frozenset()):
        found = set()
        for item in ast.walk(node):
            if isinstance(item, ast.Attribute) and isinstance(item.value, ast.Name) and item.value.id == p_name:
                found.add('p.' + item.attr)
            elif isinstance(item, ast.Subscript) and isinstance(item.value, ast.Name) and item.value.id in dict_names and isinstance(item.slice, ast.Constant):
                found.add('d.' + str(item.slice.value))
            elif isinstance(item, ast.Name) and item.id in locals_ and item.id not in seen:
                for expression in locals_[item.id]:
                    found |= refs(expression, seen | {item.id})
        return found

    dict_names = set()

    def assign(target, expression, guards):
        nonlocal complete
        if isinstance(target, ast.Tuple) and isinstance(expression, ast.Tuple) and len(target.elts) == len(expression.elts):
            for t, e in zip(target.elts, expression.elts):
                assign(t, e, guards)
        elif isinstance(target, ast.Tuple):
            for t in target.elts:
                assign(t, expression, guards)
        elif isinstance(target, ast.Name):
            if isinstance(expression, ast.Dict) and not expression.keys:
                dict_names.add(target.id)
            else:
                locals_.setdefault(target.id, []).append(expression)
        elif isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name) and isinstance(target.slice, ast.Constant):
            dict_names.add(target.value.id)
            rules.setdefault(str(target.slice.value), []).append((expression, guards))
        else:
            complete = False

    def visit(statements, guards=()):
        nonlocal complete
        for statement in statements:
            if isinstance(statement, ast.If):
                try:
                    taken = eval(compile(ast.Expression(statement.test), '<condition>', 'eval'),
                                 {p_name: params, 'math': math, '__builtins__': {}})
                    visit(statement.body if taken else statement.orelse, guards + (statement.test,))
                except Exception:
                    # Condition uses something we cannot evaluate here: keep both branches.
                    visit(statement.body, guards + (statement.test,))
                    visit(statement.orelse, guards + (statement.test,))
            elif isinstance(statement, ast.Assign):
                for target in statement.targets:
                    assign(target, statement.value, guards)
            elif isinstance(statement, ast.AnnAssign) and statement.value is not None:
                assign(statement.target, statement.value, guards)
            elif isinstance(statement, ast.AugAssign):
                target = statement.target
                if isinstance(target, ast.Subscript) and isinstance(target.slice, ast.Constant):
                    rules.setdefault(str(target.slice.value), []).append((statement.value, guards))
                elif isinstance(target, ast.Name):
                    locals_.setdefault(target.id, []).append(statement.value)
                else:
                    complete = False
            elif isinstance(statement, ast.Return):
                if isinstance(statement.value, ast.Dict):
                    for key, value in zip(statement.value.keys, statement.value.values):
                        if isinstance(key, ast.Constant):
                            rules.setdefault(str(key.value), []).append((value, guards))
                        else:
                            complete = False
                elif isinstance(statement.value, ast.Call) and getattr(statement.value.func, 'id', '') == 'dict':
                    for keyword in statement.value.keywords:
                        if keyword.arg:
                            rules.setdefault(keyword.arg, []).append((keyword.value, guards))
                        else:
                            complete = False
            elif isinstance(statement, (ast.FunctionDef, ast.Pass, ast.Expr)):
                if isinstance(statement, ast.FunctionDef):
                    locals_[statement.name] = [statement]
            else:
                complete = False  # loops, with, try...: values still run, formulas become conservative

    visit(function.body)
    result = {}
    for key, entries in rules.items():
        depends = set()
        for expression, guards in entries:
            depends |= refs(expression)
            for guard in guards:
                depends |= refs(guard)
        result[key] = dict(depends_on=sorted(depends), formula=' | '.join(ast.unparse(e) for e, _ in entries), extracted=True)
    return result, complete


# ----------------------------------------------------------------------------- contract

def revision(model, params):
    payload = model.fingerprint + json.dumps(clean(asdict(params)), sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


def unit_for(model, name, value, kind):
    if name in model.units:
        return model.units[name]
    if isinstance(value, bool) or kind in ('bool', 'str', 'choice', 'list'):
        return None
    if any(hint in name for hint in ANGLE_HINTS):
        return '°'
    if kind == 'int' or isinstance(value, int):
        return ''
    if isinstance(value, float) or kind == 'float':
        return 'mm'
    return None


def contract(model, params, derived, metrics=None, checks=None):
    """Nodes for inputs, derived values, requirements, parts and checks."""
    specs = field_specs(model)
    values = asdict(params)
    rules, complete = formula_rules(model.source, params)
    inputs = ['p.' + name for name in values]
    nodes = []
    for name, value in values.items():
        spec = specs[name]
        nodes.append(dict(id='p.' + name, kind='input', label=model.labels.get(name, name), value=clean(value),
                          unit=unit_for(model, name, value, spec['kind']), type=spec['kind'], choices=spec['choices'],
                          nullable=spec['nullable'], depends_on=[], formula=''))
    derived_ids = {'d.' + key for key in derived}
    for key, value in derived.items():
        rule = rules.get(key) or dict(depends_on=inputs, formula='(formula not extracted; assumed to depend on every input)', extracted=False)
        depends = [ref for ref in rule['depends_on'] if ref in derived_ids or ref.startswith('p.')]
        nodes.append(dict(id='d.' + key, kind='derived', label=model.labels.get(key, key), value=clean(value),
                          unit=unit_for(model, key, value, None), depends_on=depends, formula=rule['formula'],
                          extracted=rule['extracted']))
    relations = []
    for requirement in model.requirements:
        rid = 'requirement.' + str(requirement.get('id') or len(relations))
        nodes.append(dict(id=rid, kind='requirement', label=str(requirement.get('text', rid)), value=None, depends_on=[], formula=''))
        for name in requirement.get('drives', []):
            if 'p.' + name in inputs:
                relations.append(dict(source=rid, target='p.' + name, kind='motivates'))
    nodes.append(dict(id='geometry.build', kind='geometry', label='build(p, d)', value=None,
                      depends_on=inputs + sorted(derived_ids),
                      formula='Every part is rebuilt from all inputs; a part listed downstream may keep the same shape.'))
    for name, metric in (metrics or {}).items():
        nodes.append(dict(id='part.' + name, kind='part', label=model.labels.get(name, name), value=clean(metric),
                          role=model.role(name), unit=None, depends_on=['geometry.build'], formula=''))
    for check in checks or []:
        nodes.append(dict(id='check.' + check['id'], kind='check', label=check['label'], value=check['passed'],
                          severity=check['severity'], detail=check.get('detail', ''), depends_on=['geometry.build'], formula=''))
    return dict(schema='draft-to-part/contract-1', revision=revision(model, params), title=model.title,
                formulas_complete=complete, nodes=nodes, relations=relations)


def downstream(graph, node_id):
    found = {node_id}
    while True:
        grown = found | {n['id'] for n in graph['nodes'] if found.intersection(n['depends_on'])}
        if grown == found:
            return sorted(found - {node_id})
        found = grown
