"""The overhang warning: which surfaces of a printed part face down too steeply to print without support."""
import pytest
from build123d import Align, Axis, Box, Cylinder, Pos, Rot, chamfer, fillet

from conftest import write_model
from dtp import designs, geometry, printability
from dtp.loader import ModelError

MIN = (Align.MIN, Align.MIN, Align.MIN)


def overhang(shape, up='+Z'):
    return printability.check('part', shape, up)


def test_a_plain_block_needs_no_support():
    result = overhang(Box(20, 20, 10, align=MIN))
    assert result['passed'] and result['faces'] == [] and result['severity'] == 'warning'
    assert 'Rests on the bed with 400 mm²' in result['detail']


def test_a_t_shape_overhangs_unless_printed_upside_down():
    t_shape = Box(10, 10, 20, align=MIN) + Pos(-10, 0, 20) * Box(30, 10, 5, align=MIN)
    as_shown = printability.analyse('part', t_shape, '+Z')
    # The two wings under the top bar: 10 x 10 mm each, 20 mm above the bed.
    assert len(as_shown['faces']) == 2
    assert as_shown['area'] == pytest.approx(200, rel=1e-3)
    assert min(f['height'] for f in as_shown['faces']) == pytest.approx(20)
    assert overhang(t_shape, '-Z')['passed']


def test_a_horizontal_hole_has_an_overhanging_roof_and_ids_match_the_3d_view():
    block = Box(20, 20, 20, align=MIN) - Pos(10, 10, 10) * Rot(90, 0, 0) * Cylinder(3, 30)
    result = printability.analyse('part', block)
    assert len(result['faces']) == 1 and result['faces'][0]['kind'] == 'cylinder'
    # The roof steeper than 45°: a quarter of the circumference times the length, about 94 mm².
    assert result['area'] == pytest.approx(3.14159 * 3 / 2 * 20, rel=0.08)
    assert result['faces'][0]['id'].startswith('/model/part/faces/faces_')
    # The same hole standing upright prints fine.
    assert overhang(block, '+Y')['passed']


def test_a_small_rounded_bottom_edge_prints_on_the_first_layers_but_a_large_one_overhangs():
    def rounded(radius):
        block = Box(20, 20, 10, align=MIN)
        return fillet(block.edges().group_by(Axis.Z)[0], radius)
    # The part of a fillet steeper than 45° reaches r(1 - cos 45°) above the bed: 0.29 mm for r = 1.
    assert overhang(rounded(1.0))['passed']
    assert not overhang(rounded(3.0))['passed']


def test_a_45_degree_chamfer_on_the_underside_is_printable():
    block = Box(20, 20, 10, align=MIN)
    assert overhang(chamfer(block.edges().group_by(Axis.Z)[0], 3.0))['passed']


def test_a_part_balanced_on_an_edge_is_flagged():
    rotated = Rot(45, 0, 0) * Box(20, 20, 20)
    result = overhang(rotated)
    assert not result['passed'] and 'no flat face rests on the bed' in result['detail']


def test_framework_check_uses_print_up_and_skips_reference_parts(project):
    model_text = project.model_file.read_text()
    assert "PRINT_UP = {'lid': '-Z'}" in model_text  # the example teaches the setting
    model = project.model()
    evaluation = geometry.evaluate(model, designs.resolve(project, model, 'default')[0])
    found = {c['id']: c for c in evaluation.checks}
    assert found['overhang_box']['passed'] and found['overhang_lid']['passed']
    assert 'upside down' in found['overhang_lid']['label']

    write_model(project, model_text.replace("PRINT_UP = {'lid': '-Z'}", "PRINT_UP = {}")
                .replace("return {'box': box, 'lid': lid}",
                         "jar = Pos(10, 10, p.floor) * Box(30, 30, 25, align=MIN)\n    return {'box': box, 'lid': lid, 'jar': jar}")
                + "\nROLES = {'jar': 'reference'}\n")
    model = project.model()
    evaluation = geometry.evaluate(model, designs.resolve(project, model, 'default')[0])
    found = {c['id']: c for c in evaluation.checks}
    assert not found['overhang_lid']['passed'] and len(found['overhang_lid']['faces']) == 2
    assert 'overhang_jar' not in found
    assert evaluation.passed  # a warning never fails the design


def test_print_up_is_validated(project):
    text = project.model_file.read_text()
    write_model(project, text.replace("PRINT_UP = {'lid': '-Z'}", "PRINT_UP = {'lid': 'down'}"))
    with pytest.raises(ModelError, match='PRINT_UP'):
        project.model()
    write_model(project, text.replace("PRINT_UP = {'lid': '-Z'}", "PRINT_UP = {'lid': '-Z', 'cover': '+X'}"))
    model = project.model()
    evaluation = geometry.evaluate(model, designs.resolve(project, model, 'default')[0])
    named = next(c for c in evaluation.checks if c['id'] == 'print_up_names')
    assert not named['passed'] and 'cover' in named['detail']
