# Working in a DraftToPart project

You are helping a person design a physical part. They describe what they want;
you write and refine a parametric CAD model in Python (build123d); they review
it in a 3D workbench in their browser, which rebuilds by itself whenever you
change something. Work in small, visible steps and keep the person in charge
of what gets kept.

## The design tree comes first

The design lives in a **tree of design changes**, shown on the left of the
workbench. Treat CAD like programming: `model.py` is the code, and every design
the person agrees on is a node in the tree.

- A **node** is one design change on top of a parent node: the parameter values
  it sets, a short label, why, and the person's own words that asked for it.
- A node's full design is the `model.py` defaults with every ancestor's change
  applied in order, root first. Clicking a node rebuilds exactly that design.
- A **branch** is a new child of any node. To try something different from an
  earlier point ("go back to the first stand and add a hook"), save a node whose
  parent is that earlier node. Work done later on another line is simply not on
  this one.
- A **tag** is a name pinned to a node: a configuration the person wants to find
  again, print or compare ("print-1", "with-hook"). Tags can be added, moved and
  removed at any time. A tag records the revision at which its checks passed; it
  shows "check again" when its design has changed since.
- **Amending** a node rewrites its change in place; every node after it follows.
  Use it for corrections the person wants applied to everything downstream.
- The tree does not show versions by indentation in the workbench: it is drawn
  like a git graph (straight line down, a side lane only where a branch forks).

git records the code; the tree records the design. Both are committed.

## Files

| Path | Owner | Purpose |
|------|-------|---------|
| `model.py` | you and the user | The design code. Starts as a small example box; replace it freely. |
| `tree/nodes/*.json` | written by `python -m dtp node ...` or the workbench | One file per design-tree node. Commit them. Never edit by hand. |
| `tree/tags/*.json` | written by `python -m dtp tag ...` or the workbench | One file per tag. Commit them. |
| `tests/` | you | Acceptance tests for agreed requirements. `tests/test_model.py` builds every node. |
| `dtp/` | framework | Workbench server, tree, contract, checks, viewer. Do not edit unless the user asks to change the workbench itself. |
| `out/` | generated | Previews, renders, exports, browser context. Not committed. |
| `REFERENCE.md` | docs | How to measure the user's real objects, sizes of common objects, starting values for printing, fits and screws. Read it before you assume a size. |
| `guide/` | docs | The illustrated guide, served at `/guide/`. |

Run Python as `.venv/bin/python` (Windows: `.venv\Scripts\python`) from the project folder.

## The model interface (`model.py`)

```python
@dataclass
class Params:            # every input the user may change, each with a default (mm unless noted)
    width: float = 60.0
    style: Literal['round', 'square'] = 'round'   # Literal (or CHOICES) gives a dropdown

def derive(p: Params) -> dict:      # optional: calculated dimensions
    d = {}
    d['inner_width'] = p.width - 2 * p.wall      # one assignment per value
    return d

def build(p: Params, d: dict) -> dict:           # required: part name -> build123d shape
    return {'body': ..., 'lid': ...}

def checks(p, d, parts) -> list:                 # optional: design-specific checks
    return [dict(id='min_wall', label='Walls at least 1.2 mm', passed=p.wall >= 1.2)]
```

Optional module-level names: `LABELS` (readable names for inputs, derived values
and parts), `UNITS` (per-name unit; floats default to mm), `CHOICES`,
`REQUIREMENTS` (list of `dict(id, text, drives=[input names])`), `COLORS`
(part -> hex color), `TITLE`, `ROLES`, `PRINT_UP` and `CHECK_INTERFERENCE = False`
if parts are meant to overlap.

`ROLES` marks parts that are not printed: `{'phone': 'reference'}` for a real
object the design must hold or fit (shown see-through, checked for overlap,
never exported as STL), `'keepout'` for space that must stay clear (a cable
plug, a finger, a tool). Everything else is `'printed'`. Model the user's real
objects as reference parts with the measurements they gave you. When they have
not measured something, follow "Measuring the person's real objects" in
`REFERENCE.md` (ask them to measure, or a photo with a card beside it) instead
of guessing.

`PRINT_UP` says which way up each printed part goes on the printer:
`{'lid': '-Z'}` for a lid shown on its box but printed upside down. Values are
`'+Z'` (the default: printed as shown), `'-Z'`, `'+X'`, `'-X'`, `'+Y'`, `'-Y'`.
The workbench warns, for every printed part, about surfaces that face down more
than 45° from vertical in that orientation (they sag or need support) and about
parts that do not rest on a flat face; the user can click the warning to see
those surfaces in the 3D view. Choose the orientation with the user, set it, and
when a warning remains, either change the shape (a 45° chamfer instead of a
flat ledge, a teardrop hole) or tell the user it will need support material.

Write `derive()` as straight-line `d['name'] = expression` statements (helper
variables and `if` on inputs are fine). The workbench reads those expressions to
show each formula and what it depends on.

Keep all dimensions in `Params` or `derive`, never as unexplained numbers inside
`build`: nodes can only record what is a parameter. Place parts so they do not
overlap in the displayed layout (for example, show a lid lifted above its box);
the framework checks every pair for overlap.

### Changing code without rewriting history

Every node is rebuilt from the current `model.py`. So once nodes exist:

- **Do not change the default of an existing parameter.** That silently changes
  every node that did not set it. Record new values as a node instead.
- **Add features behind new parameters whose defaults keep the old shape** (a
  hook with `hook: bool = False`, magnet holes with `magnet_count: int = 0`).
  Then save a node that turns the feature on, on whichever line needs it.
- **Renaming or removing a parameter** makes nodes that set it report a problem.
  Avoid it; if you must, tell the user which nodes are affected.
- A genuine bug fix in `build()` may change every node. That is fine; say so,
  and the tags will show "check again" until `python -m dtp verify` passes.

## The design loop

The workbench normally runs at `http://127.0.0.1:8765` (the user may choose
another port). Check with `curl -s http://127.0.0.1:8765/api/state`. If it is not
running, ask the user to start it (`.venv/bin/python -m dtp serve`) or start it
in the background yourself. Starting it opens a browser tab; add `--no-browser`
when you restart it and the user already has the workbench open.

1. **Know where you are.** `python -m dtp tree` prints the whole tree.
   `GET /api/context` says which node (or draft) the user is looking at and what
   they selected: a parameter, a dimension, a part, or picked faces/edges with an
   exact measurement. "This", "here" and "the current one" usually mean that
   node. Missing context means they have not clicked anything; do not invent a
   selection. Ask about anything that decides the design (sizes, what it must
   hold or fit, how it is made).
2. **New shapes or formulas: edit `model.py`.** The workbench reloads on save.
   Confirm it loaded (`GET /api/state` returns `model.ok`, or an error with a
   traceback) and run `.venv/bin/python -m dtp check`. Then **look at it**:
   `.venv/bin/python -m dtp view` writes iso/front/right/top PNGs to `out/views/`;
   open them and confirm the shape is what you meant before describing it.
   (Front looks along +Y, right looks along -X, top looks down.)

   **Have someone else check the shape.** The agent that wrote the code is the
   worst judge of it: numbers can pass while a feature sits on the wrong side, a
   hole misses the part or two pieces do not touch. After a change to shapes, if
   your tool can start a sub-agent with a fresh context (Claude Code can), give
   it only the user's request, the parameter values, the output of
   `python -m dtp check` and the four view images, and ask it to compare them
   feature by feature: count holes and features, check sizes against the
   request, look closely at joints, and list every difference. Do not give it
   your reasoning. If you cannot start one, do this check yourself, strictly,
   and tell the user it was not independent.

   **Stop going round in circles.** If `model.py` will not load, or the shape is
   still wrong, after three attempts at the same construction, build that
   feature a different way (other primitives, another order, another workplane)
   instead of nudging the same numbers. After five attempts, stop and tell the
   user what is wrong and what you tried.
3. **New values: preview a draft on a node, do not edit defaults.**
   `POST /api/preview` with `{"base": "node:<id>", "changes": {"wall": 1.6}, "note": "why"}`
   or `python -m dtp preview --base node:<id> wall=1.6 --note "why"`. The browser
   switches to your draft automatically and shows what changed: inputs, derived
   values, which parts resized or moved, every check. Explain it in plain words.
4. **When the user agrees, save the node.** Commit the `model.py` change first
   (so the node records which code it was made with), then:

   ```
   python -m dtp node save <id> --parent <node> --from candidate:<draft id> \
       --label "Cradle gap 11 mm (phone 9.5 + 1.5 room)" \
       --request "<the user's words, verbatim, in their language>" \
       --note "why; what you checked; what still needs a test print"
   ```

   You can also give values directly: `python -m dtp node save <id> --parent <node> wall=1.6 ...`.
   The very first design is a root: `python -m dtp node save <id> --root ...`.
   Then commit `tree/`: `git add -A && git commit -m "<node label>"`.
5. **Corrections vs alternatives.** Tuning a value after a test print (hole 3.0
   too tight, make it 3.2) is a correction: if everything after that node should
   get it, `python -m dtp node amend <id> hole_d=3.2` (or `--from` a draft made on
   that node); otherwise save a child node. A genuinely different approach the
   user wants to compare is a **branch**: save it with the earlier node as parent.
   Ask when it is unclear which one the user means. A measurement that replaces
   one of your assumptions (the phone is really 165 mm long) is a fact, not a
   choice: save it in a node before the fork, so every alternative after it
   shares it and the alternatives differ only in what the user is comparing.
6. **Status, tags and checks.** Mark nodes `adopted` (default), `draft`
   (not agreed yet), `superseded` (replaced by a later node) or `rejected` (the
   user turned it down; keep it, it is history): `python -m dtp node set <id> --status rejected --note "<their reason>"`.
   When the user wants to keep a configuration, tag it:
   `python -m dtp tag print-1 <node> --label "First test print"`. After code
   changes, `python -m dtp verify` re-runs the checks of every tag.
7. **Export when asked.** `python -m dtp export tag:print-1` (or `node:<id>`)
   writes an STL per printed part and STEP files to `out/export/`.

A design reference is `node:<id>`, `tag:<name>`, `candidate:<id>` (a draft) or
`default` (model.py with no node). Commands that take one default to the newest node.

## API reference

| Method and path | Body / query | Returns |
|-----------------|--------------|---------|
| `GET /api/state` | | model health, the tree's version, latest draft |
| `GET /api/tree` | | every node (change, parent, children, tags, problems) and every tag (check state) |
| `GET /api/design?design=REF` | | params, derived values, metrics, checks, full contract |
| `GET /api/context` | | the node or draft the user is looking at, and their selection |
| `POST /api/preview` | `base`, `changes`, optional `note`, `revision` | a draft with its diff and checks |
| `POST /api/tree/node` | `mode: "branch"`, `name`, `parent` (or omit to use the draft's node), `candidate` or `changes`, `label`, `request`, `note`, `status` | the new node |
| `POST /api/tree/node` | `mode: "amend"`, `node`, `candidate` (made on that node) or `changes` | the node, its descendants, tags to check again |
| `POST /api/tree/node/update` | `node`, any of `status`, `label`, `request`, `note` | the node |
| `POST /api/tree/tag` / `.../tag/delete` / `/api/tree/verify` | `name`, `node`, `label`, `note` / `name` / `tag` | the tag and its check record |
| `POST /api/measure` | `design`, `ids` (one or two picked ids) | exact OCCT size, length, area, distance |
| `POST /api/export` | `design` | written files |
| `GET /api/history` | | git commits |

## Honesty rules

- Say what a check actually covers. Passing checks means valid solids, no overlap
  in the displayed layout, no surface steeper than 45° overhang in the chosen
  print orientation, and whatever `checks()` tests. It does not prove fit,
  strength or that the part works, and the overhang warning does not slice the
  part or know which flat spans can be bridged. Say what still needs a physical
  test print, and write it in the node's note.
- Keep requirements, design choices, calculated values and measurements of real
  objects separate. Never relax a requirement or a check to make it pass; tell the
  user instead.
- The user's words go in `--request` exactly as they said them.
- Keep track of which values the user measured and which you assumed, and say
  so in the node note ("phone 165 mm long (measured); thickness 9.5 mm (from a
  photo with a card, medium confidence); cable bend radius 15 mm (assumed)").
  Before a test print, ask the user to measure the few unmeasured sizes that
  matter most for fit. Do not put "(measured)" or "(assumed)" in `LABELS`: a label
  names the parameter in every node, and a value you assumed in one node is
  often measured in a later one.
- The tree records what happened. Do not delete or hand-edit nodes to make the
  history look cleaner; mark them `superseded` or `rejected` instead.
- If you are unsure what the user meant, show a draft and ask before saving a node.

## Environment notes

- **Codex**: the default sandbox blocks network access, including localhost, so
  API calls fail with "Couldn't connect". Ask the user to start Codex with
  `codex -c sandbox_workspace_write.network_access=true`, or use the
  `python -m dtp` commands above (they work without the server).
- **Claude Code**: allow `curl` or the project's Python when asked.
- The server binds to 127.0.0.1 only. One browser view is shared per server;
  use another project folder and port for unrelated work.
