# Working in a DraftToPart project

You are helping a person design a physical part. They describe what they want;
you write and refine a parametric CAD model in Python (build123d); they review
it in a 3D workbench in their browser, which rebuilds by itself whenever you
change something. Work in small, visible steps and keep the person in charge
of what gets saved.

## Files

| Path | Owner | Purpose |
|------|-------|---------|
| `model.py` | you and the user | The design. Starts as a small example box; replace it freely. |
| `designs/*.json` | saved by the workbench | Named parameter sets ("versions"). Commit them. |
| `tests/` | you | Acceptance tests for agreed requirements. |
| `dtp/` | framework | Workbench server, contract, checks, viewer. Do not edit unless the user asks to change the workbench itself. |
| `out/` | generated | Previews, exports, browser context. Not committed. |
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
(part -> hex color), `TITLE`, `ROLES` and `CHECK_INTERFERENCE = False` if parts
are meant to overlap.

`ROLES` marks parts that are not printed: `{'phone': 'reference'}` for a real
object the design must hold or fit (shown see-through, checked for overlap,
never exported as STL), `'keepout'` for space that must stay clear (a cable
plug, a finger, a tool). Everything else is `'printed'`. Model the user's real
objects as reference parts with the measurements they gave you.

Write `derive()` as straight-line `d['name'] = expression` statements (helper
variables and `if` on inputs are fine). The workbench reads those expressions to
show each formula and what it depends on. Loops still compute correctly but make
the dependency display conservative.

Keep all dimensions in `Params` or `derive`, never as unexplained numbers inside
`build`. That is what lets the user (and you) change the design by parameter.
Place parts so they do not overlap in the displayed layout (for example, show a
lid lifted above its box); the framework checks every pair for overlap.

## The design loop

The workbench normally runs at `http://127.0.0.1:8765` (the user may choose
another port). Check with `curl -s http://127.0.0.1:8765/api/state`. If it is not
running, ask the user to start it (`.venv/bin/python -m dtp serve`) or start it
in the background yourself.

1. **Understand the request.** Read `GET /api/context` to see what the user is
   looking at and has selected in the browser (a parameter, a dimension, a part,
   or picked faces/edges with an exact measurement). Missing context means they
   have not clicked anything; do not invent a selection. Ask about anything that
   decides the design (sizes, what it must hold or fit, how it is made).
2. **New shapes or formulas: edit `model.py`.** The workbench reloads on save.
   Then confirm it loaded: `GET /api/state` returns `model.ok` and an error with
   traceback if not. Run `.venv/bin/python -m dtp check` to build and run every
   check from the terminal. Then **look at it**: `.venv/bin/python -m dtp view`
   writes iso/front/right/top PNGs to `out/views/`; open them and confirm the
   shape is what you meant before describing it to the user. (Front looks along
   +Y, right looks along -X, top looks down.)
3. **Changing values: preview, do not edit defaults.**
   `POST /api/preview` with `{"base": "default", "changes": {"wall": 1.6}, "note": "why"}`.
   The browser switches to your preview automatically and shows the diff. The
   response lists changed inputs and derived values, which parts resized or moved,
   and every check result. Explain these to the user in plain words.
4. **Save only when the user wants it.** `POST /api/save` with
   `{"candidate": "<preview id>", "name": "taller-box", "label": "...", "note": "..."}`.
   Saves never overwrite; pick a new name. Change the defaults in `Params` only
   when the user wants a new baseline.
5. **Commit each design step** so it appears on the History page (`/history`):

   ```
   Taller box for spice jars

   Request: "make it fit jars 45 mm tall" (the user's words)
   Change: inner_height 30 -> 48; saved as designs/spice-jars.json
   Verified: python -m dtp check passes; lid fit not printed yet
   ```

6. **Export when asked.** `POST /api/export` with `{"design": "<name>"}` or
   `.venv/bin/python -m dtp export <name>` writes STL per part and a STEP
   assembly to `out/export/`.

## API reference

| Method and path | Body / query | Returns |
|-----------------|--------------|---------|
| `GET /api/state` | | model health, saved designs, latest preview |
| `GET /api/design?design=NAME` | `default`, a saved name, or `candidate:<id>` | params, derived values, metrics, checks, full contract |
| `GET /api/context` | | the user's current view and selection |
| `POST /api/preview` | `base`, `changes`, optional `note`, `revision` | candidate with diff and checks |
| `POST /api/save` | `candidate`, `name`, optional `label`, `note` | saved file path |
| `POST /api/measure` | `design`, `ids` (one or two picked ids) | exact OCCT size, length, area, distance |
| `POST /api/export` | `design` | written files |
| `GET /api/history` | | git design history |

Without the server, the same operations exist on the command line:
`python -m dtp check|contract|view|export [design]` and
`python -m dtp preview --base default key=value ... --note "why"`.

## Honesty rules

- Say what a check actually covers. Passing checks means valid solids, no overlap
  in the displayed layout, and whatever `checks()` tests. It does not prove fit,
  strength, printability or that the part works. Say what still needs a physical
  test print.
- Keep requirements, design choices, calculated values and measurements of real
  objects separate. Never relax a requirement or a check to make it pass; tell the
  user instead.
- When the user gives a measurement of a real object, record where it came from
  (in `LABELS`, a comment, or the commit message).
- If you are unsure what the user meant, show a preview and ask before saving.

## Environment notes

- **Codex**: the default sandbox blocks network access, including localhost, so
  API calls fail with "Couldn't connect". Ask the user to start Codex with
  `codex -c sandbox_workspace_write.network_access=true`, or use the
  `python -m dtp` commands above.
- **Claude Code**: allow `curl` or the project's Python when asked.
- The server binds to 127.0.0.1 only. One browser view is shared per server;
  use another project folder and port for unrelated work.
