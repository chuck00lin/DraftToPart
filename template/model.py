"""Your design lives in this file.

It starts as a small example, a box with a lid, so the workbench has something
to show on first launch. Replace it with whatever you want to make; asking your
coding agent to do that is the intended way to start.

The workbench reads these names from this file:

  Params        Inputs you can change. A dataclass; every field needs a default.
  derive(p)     Dimensions calculated from the inputs. Optional. Write each
                result as  d['name'] = <expression>  so the workbench can show
                its formula and which inputs it depends on.
  build(p, d)   The 3D parts: a dict of  part name -> build123d shape.
  checks(p, d, parts)
                Design-specific pass/fail checks. Optional.

Optional extras: LABELS (readable names), UNITS (unit per name, default mm),
REQUIREMENTS (what the design must achieve), COLORS (part colors),
PRINT_UP (which way up each part is printed, default '+Z': as shown) and
CHECK_INTERFERENCE (set False if parts are meant to overlap).
"""
from dataclasses import dataclass

from build123d import Align, Box, Pos

MIN = (Align.MIN, Align.MIN, Align.MIN)


@dataclass
class Params:
    inner_length: float = 80.0
    inner_width: float = 50.0
    inner_height: float = 30.0
    wall: float = 2.0
    floor: float = 2.0
    lid_thickness: float = 2.0
    lip_depth: float = 4.0
    fit_clearance: float = 0.2
    lid_gap: float = 12.0


LABELS = {
    'inner_length': 'Inside length',
    'inner_width': 'Inside width',
    'inner_height': 'Inside height',
    'wall': 'Wall thickness',
    'floor': 'Floor thickness',
    'lid_thickness': 'Lid plate thickness',
    'lip_depth': 'Lid lip depth',
    'fit_clearance': 'Lid fit clearance (per side)',
    'lid_gap': 'Display gap between box and lid',
    'outer_length': 'Outside length',
    'outer_width': 'Outside width',
    'outer_height': 'Box height',
    'lip_length': 'Lid lip length',
    'lip_width': 'Lid lip width',
    'lid_z': 'Lid position (display)',
    'box': 'Box',
    'lid': 'Lid',
}

REQUIREMENTS = [
    dict(id='holds_contents',
         text='Holds contents up to the inside length × width × height',
         drives=['inner_length', 'inner_width', 'inner_height']),
    dict(id='lid_fits',
         text='The lid lip slides into the opening with a printable clearance',
         drives=['fit_clearance', 'lip_depth']),
]

COLORS = {'box': '#4f7cac', 'lid': '#e0a458'}

# The lid is shown the way it sits on the box, but printed upside down: plate on
# the bed, lip pointing up, so nothing overhangs.
PRINT_UP = {'lid': '-Z'}


def derive(p: Params) -> dict:
    d = {}
    d['outer_length'] = p.inner_length + 2 * p.wall
    d['outer_width'] = p.inner_width + 2 * p.wall
    d['outer_height'] = p.inner_height + p.floor
    d['lip_length'] = p.inner_length - 2 * p.fit_clearance
    d['lip_width'] = p.inner_width - 2 * p.fit_clearance
    d['lid_z'] = d['outer_height'] + p.lid_gap
    return d


def build(p: Params, d: dict) -> dict:
    shell = Box(d['outer_length'], d['outer_width'], d['outer_height'], align=MIN)
    cavity = Pos(p.wall, p.wall, p.floor) * Box(p.inner_length, p.inner_width, p.inner_height + 1, align=MIN)
    box = shell - cavity

    plate = Box(d['outer_length'], d['outer_width'], p.lid_thickness, align=MIN)
    lip_outer = Box(d['lip_length'], d['lip_width'], p.lip_depth, align=MIN)
    lip_inner = Pos(p.wall, p.wall, 0) * Box(d['lip_length'] - 2 * p.wall, d['lip_width'] - 2 * p.wall, p.lip_depth, align=MIN)
    lip = Pos(p.wall + p.fit_clearance, p.wall + p.fit_clearance, -p.lip_depth) * (lip_outer - lip_inner)
    # The lid is shown lifted above the box (lid_gap) so both parts stay visible.
    lid = Pos(0, 0, d['lid_z'] + p.lip_depth) * (plate + lip)
    return {'box': box, 'lid': lid}


def checks(p: Params, d: dict, parts: dict) -> list:
    return [
        dict(id='printable_walls',
             label='Wall, floor and lid are at least 1.2 mm (a common FDM minimum)',
             passed=min(p.wall, p.floor, p.lid_thickness) >= 1.2),
        dict(id='fit_clearance',
             label='Lid clearance is between 0.1 and 0.5 mm per side',
             passed=0.1 <= p.fit_clearance <= 0.5),
    ]
