# DraftToPart

**Describe a part. Your coding agent builds it. The design tree remembers why.**

DraftToPart is a local workbench for designing 3D-printable parts together with
a coding agent you already use: Claude Code or Codex, signed in with your own
account. You describe what you need in plain words; the agent writes a
parametric CAD model in Python ([build123d](https://github.com/gumyr/build123d));
you check it in 3D in your browser, which rebuilds the moment the model changes.

![The workbench: design tree, 3D view, node and parameters](docs/img/workbench.png)

## The design tree

Traditional CAD keeps a tree of features and parts. DraftToPart keeps a tree of
**design decisions**, and treats CAD like programming: `model.py` is the code,
and every design you agree on is a node.

- **Node**: one design change on top of a parent node: the values it sets, a
  label, why, and your own words that asked for it. A node's design is the model
  defaults with every ancestor's change applied, so any node can be rebuilt.
- **Branch**: a new child of any node. Go back to an early version and try
  something else; later work on other lines stays out.
- **Tag**: a name on a node ("print-2"). Add, move or remove it any time; it
  remembers whether its checks passed, and asks to be checked again when the
  design under it changes.
- **Replace**: rewrite a node in place; every node after it follows.

The workbench draws the tree like a git graph on the left. Click any node to
rebuild it in 3D; hover it to see what changed and why. Edit a value and you get
a draft on that node, which you can save as a new branch or use to replace the
node. git records the code; the tree records the design.

## Quick start

You need [uv](https://docs.astral.sh/uv/) (it installs Python 3.11),
[Node.js](https://nodejs.org/) 18+, git, and Claude Code or Codex.

```sh
git clone https://github.com/chuck00lin/DraftToPart
python3 DraftToPart/create_project.py ~/parts/phone-stand --setup
cd ~/parts/phone-stand
.venv/bin/python -m dtp serve           # opens the guide in your browser
```

In a second terminal, in the same folder:

```sh
claude                                  # or: codex -c sandbox_workspace_write.network_access=true
```

Then tell it what to make, for example *"Design a desk stand for my phone. It is
78 mm wide and 9.5 mm thick with its case. Leave a gap for the charging cable and
make it print without supports."*

Each project is an independent folder with its own git history. The first time
you start a project's workbench, your browser opens the illustrated guide (the
design flow and a prompt cookbook, in English and 繁體中文); after that it opens
the workbench, and the guide stays at `/guide/`. Its source is in [`docs/`](docs/index.html).

## What is in a project

| Path | What it is |
|------|------------|
| `model.py` | The design code: `Params`, `derive()`, `build()`, `checks()`. Starts as an example box. |
| `tree/` | The design tree: one JSON file per node and per tag. Committed. |
| `AGENTS.md` | How the agent works here (Claude Code reads it via `CLAUDE.md`). |
| `REFERENCE.md` | How to measure your real objects, sizes of common objects, starting values for printing, fits and screws. |
| `dtp/` | The workbench: server, design tree, checks, 3D viewer, command line. |
| `tests/` | Acceptance tests; by default every node must build and every tag must pass. |

Command line (works without the server, so agents in strict sandboxes can use it):

```sh
python -m dtp tree                       # print the design tree
python -m dtp preview --base node:ID wall=1.6 --note "why"
python -m dtp node save ID --parent NODE --from candidate:ID --label "..." --request "<your words>"
python -m dtp node amend ID hole_d=3.2   # replace a node; descendants follow
python -m dtp tag print-2 NODE           # name a node, run and record its checks
python -m dtp view | check | export tag:print-2
```

## What the checks mean

Every design is checked for valid solids and for parts that overlap, plus the
checks the agent writes for your requirements. Every printed part also gets an
overhang warning: in the way up it will be printed (`PRINT_UP` in `model.py`),
surfaces facing down more than 45° from vertical will sag or need support, and
clicking the warning shows them in the 3D view. Passing checks is a floor, not a
test print: it does not prove fit, strength or printability, and the agent is
instructed to say what still needs a physical test. Real objects you mention (a
phone, a jar, a plug) are modelled as see-through reference parts that are
checked for overlap but never exported.

## Status

Beta. Developed and tested on macOS with Claude Code; Codex works with network
access enabled for localhost. Linux should work; Windows is untested. The
workbench binds to 127.0.0.1 only and has no login.

## License

MIT. Built on [build123d](https://github.com/gumyr/build123d),
[OCCT](https://dev.opencascade.org/), [ocp-tessellate](https://github.com/bernhard-42/ocp-tessellate)
and [three-cad-viewer](https://github.com/bernhard-42/three-cad-viewer).
