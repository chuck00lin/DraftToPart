"""Printability: which surfaces of a printed part face down too steeply to print without support.

An FDM printer builds a part layer by layer from the bed up. A surface that faces
down at more than 45° from vertical has little or nothing under it while it
prints, so it sags or needs support material. This finds those surfaces on each
printed part, in the orientation the part is printed in: PRINT_UP in model.py
says which direction points up on the printer for each part (default '+Z', the
way the part is shown).

It is a geometric warning, not a verdict. It does not know about bridging (a
short flat span between two walls often prints fine), and it does not slice.
"""
import math

UP = {'+Z': (0.0, 0.0, 1.0), '-Z': (0.0, 0.0, -1.0), '+X': (1.0, 0.0, 0.0),
      '-X': (-1.0, 0.0, 0.0), '+Y': (0.0, 1.0, 0.0), '-Y': (0.0, -1.0, 0.0)}
ORIENTATION_TEXT = {'+Z': 'printed as shown', '-Z': 'printed upside down'}
OVERHANG_LIMIT_DEG = 45.0   # the usual FDM rule of thumb
FACET_SLACK_DEG = 2.0       # curved faces are measured as flat facets, and a 45° chamfer must not trip on rounding
BED_ALLOWANCE_MM = 0.3      # anything this close to the bed prints within the first layers
MIN_AREA_MM2 = 1.0          # ignore slivers smaller than this
TOLERANCE_MM = 0.1
ANGULAR_TOLERANCE = 0.3


def orientation_text(up):
    return ORIENTATION_TEXT.get(up, f'printed on its side ({up} up)')


def analyse(name, shape, up='+Z'):
    """Return the overhanging faces of one part and how much of it rests on the bed.

    Face numbers follow the same order as the 3D view, so the ids can be shown there.
    """
    from build123d import Face
    from ocp_tessellate.ocp_utils import get_faces
    direction = UP[up]
    limit = math.sin(math.radians(OVERHANG_LIMIT_DEG + FACET_SLACK_DEG))

    def height(v):
        return v.X * direction[0] + v.Y * direction[1] + v.Z * direction[2]

    meshes = []
    for wrapped in get_faces(shape.wrapped):
        face = Face(wrapped)
        vertices, triangles = face.tessellate(TOLERANCE_MM, ANGULAR_TOLERANCE)
        meshes.append((face, vertices, triangles, [height(v) for v in vertices]))
    heights = [h for _, _, _, hs in meshes for h in hs]
    if not heights:
        return dict(faces=[], area=0.0, bed_area=0.0, steepest=0.0, up=up)
    bed = min(heights)
    flagged, bed_area = [], 0.0
    for index, (face, vertices, triangles, hs) in enumerate(meshes):
        area, steepest, lowest = 0.0, 0.0, math.inf
        for triangle in triangles:
            a, b, c = (vertices[k] for k in triangle)
            cross = (b - a).cross(c - a)
            length = cross.length
            if length <= 1e-12:
                continue
            facing_up = height(cross) / length  # cosine between the outward normal and "up"
            top = max(hs[k] for k in triangle) - bed
            if facing_up < -0.999 and top < 1e-3:
                bed_area += length / 2
                continue
            if facing_up < -limit and top > BED_ALLOWANCE_MM:
                area += length / 2
                steepest = max(steepest, math.degrees(math.asin(min(1.0, -facing_up))))
                lowest = min(lowest, min(hs[k] for k in triangle) - bed)
        if area >= MIN_AREA_MM2:
            kind = getattr(face.geom_type, 'name', str(face.geom_type)).lower()
            flagged.append(dict(id=f'/model/{name}/faces/faces_{index}', area=area, steepest=steepest,
                                height=lowest, kind=kind))
    return dict(faces=flagged, area=sum(f['area'] for f in flagged), bed_area=bed_area,
                steepest=max((f['steepest'] for f in flagged), default=0.0), up=up)


def check(name, shape, up='+Z'):
    """One warning-level check for one printed part."""
    result = analyse(name, shape, up)
    faces = result['faces']
    problems = []
    if faces:
        lowest = min(f['height'] for f in faces)
        problems.append(
            f'{len(faces)} surface{"s" if len(faces) != 1 else ""} face down more than {OVERHANG_LIMIT_DEG:.0f}° from vertical '
            f'({result["area"]:.0f} mm² in total, the lowest {lowest:.1f} mm above the bed). They will sag or need support material; '
            'a short flat span between two walls can often be bridged without support')
    if result['bed_area'] < MIN_AREA_MM2:
        problems.append('no flat face rests on the bed; the part touches it only along an edge or at a point')
    if problems:
        detail = '. '.join(problems) + '. If this part is printed another way up, set PRINT_UP in model.py.'
    else:
        detail = f'Rests on the bed with {result["bed_area"]:.0f} mm².'
    return dict(id=f'overhang_{name}', label=f'{name}: prints without support ({orientation_text(up)})',
                passed=not problems, severity='warning', detail=detail, source='framework',
                faces=[f['id'] for f in faces])
