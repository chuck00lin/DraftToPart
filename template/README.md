# My DraftToPart project

A parametric CAD project you design together with a coding agent.

```sh
.venv/bin/python -m dtp serve      # workbench at http://127.0.0.1:8765
claude                             # or: codex -c sandbox_workspace_write.network_access=true
```

Then tell your agent what you want to make. The guide is at
http://127.0.0.1:8765/guide/ while the workbench runs.

- `model.py` is the design (starts as an example box).
- `designs/` holds saved versions; commit them.
- `.venv/bin/python -m dtp check` builds the design and runs its checks.
- `.venv/bin/python -m dtp export <design>` writes STL and STEP files to `out/export/`.
