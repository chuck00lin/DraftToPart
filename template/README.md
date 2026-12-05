# My DraftToPart project

A parametric CAD project you design together with a coding agent.

```sh
.venv/bin/python -m dtp serve      # opens http://127.0.0.1:8765 in your browser
claude                             # or: codex -c sandbox_workspace_write.network_access=true
```

Then tell your agent what you want to make. The first start opens the guide;
it stays at http://127.0.0.1:8765/guide/ while the workbench runs.

- `model.py` is the design code (starts as an example box).
- `REFERENCE.md` tells your agent how to measure your real objects and which
  starting values to use for printing, fits and screws.
- `tree/` is the design tree: every agreed design change is a node, and tags
  name the configurations you want to keep. Commit it.
- `.venv/bin/python -m dtp tree` prints the tree; `... check` builds the newest
  node and runs its checks.
- `.venv/bin/python -m dtp export tag:<name>` writes STL and STEP files to `out/export/`.
