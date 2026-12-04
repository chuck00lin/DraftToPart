"""Formula extraction and parameter validation on small synthetic models."""
import pytest

from conftest import write_model
from dtp import contract

HEADER = '''
from dataclasses import dataclass
from typing import Literal, Optional
from build123d import Box

@dataclass
class Params:
    a: float = 10.0
    b: float = 4.0
    n: int = 3
    flag: bool = True
    style: Literal['round', 'square'] = 'round'
    hole: Optional[float] = None

def build(p, d):
    return {'block': Box(p.a, p.b, 5)}
'''


def rules_for(project, derive_source):
    write_model(project, HEADER + derive_source)
    model = project.model()
    params = model.Params()
    return contract.formula_rules(model.source, params), model


def test_straight_line_helpers_and_derived_references(project):
    (rules, complete), _ = rules_for(project, '''
def derive(p):
    d = {}
    half = p.a / 2
    d['area'] = p.a * p.b
    d['half_area'] = d['area'] / 2 + half
    return d
''')
    assert complete
    assert rules['area']['depends_on'] == ['p.a', 'p.b']
    assert rules['half_area']['depends_on'] == ['d.area', 'p.a']
    assert rules['half_area']['formula'] == "d['area'] / 2 + half"


def test_if_follows_the_branch_that_runs(project):
    (rules, _), model = rules_for(project, '''
def derive(p):
    d = {}
    if p.flag:
        d['x'] = p.a
    else:
        d['x'] = p.b
    return d
''')
    assert rules['x']['depends_on'] == ['p.a', 'p.flag']
    other = contract.formula_rules(model.source, model.Params(flag=False))[0]
    assert other['x']['depends_on'] == ['p.b', 'p.flag']


def test_return_dict_literal(project):
    (rules, complete), _ = rules_for(project, '''
def derive(p):
    w = p.a + 1
    return {'w': w, 'twice': 2 * w}
''')
    assert complete
    assert rules['twice']['depends_on'] == ['p.a']


def test_loops_fall_back_to_conservative_dependencies(project):
    (rules, complete), model = rules_for(project, '''
def derive(p):
    d = {}
    total = 0
    for i in range(p.n):
        total += p.a
    d['total'] = total
    return d
''')
    assert not complete
    evaluation_contract = contract.contract(model, model.Params(), model.derive(model.Params()))
    node = next(n for n in evaluation_contract['nodes'] if n['id'] == 'd.total')
    assert node['value'] == 30.0


def test_model_without_derive_has_no_derived_nodes(project):
    write_model(project, HEADER)
    model = project.model()
    graph = contract.contract(model, model.Params(), model.derive(model.Params()))
    assert not [n for n in graph['nodes'] if n['kind'] == 'derived']


def test_coerce_types_choices_and_optional(project):
    write_model(project, HEADER)
    model = project.model()
    specs = contract.field_specs(model)
    assert specs['style']['kind'] == 'choice' and specs['style']['choices'] == ['round', 'square']
    assert specs['hole']['nullable']
    defaults = dict(a=10, b=4, n=3.0, flag=True, style='square', hole=None)
    params, notes = contract.coerce(model, defaults)
    assert params.a == 10.0 and isinstance(params.a, float) and params.n == 3 and isinstance(params.n, int)
    for bad in (dict(defaults, style='oval'), dict(defaults, n=2.5), dict(defaults, flag=1), dict(defaults, a=None)):
        with pytest.raises(ValueError):
            contract.coerce(model, bad)
    with pytest.raises(ValueError, match='unknown'):
        contract.coerce(model, dict(defaults, z=1))
    params, notes = contract.coerce(model, {'a': 12, 'old': 1}, fill_missing=True, drop_unknown=True)
    assert params.a == 12.0 and params.b == 4.0 and len(notes) == 2


def test_revision_changes_with_source_and_values(project):
    write_model(project, HEADER)
    model = project.model()
    first = contract.revision(model, model.Params())
    assert first != contract.revision(model, model.Params(a=11))
    write_model(project, HEADER + '\n# comment\n')
    assert contract.revision(project.model(), project.model().Params()) != first
