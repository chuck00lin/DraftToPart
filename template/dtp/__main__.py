"""Command line for the workbench. Run from the project folder:

  python -m dtp serve [--port 8765] [--no-browser]   start the workbench (first start opens the guide)
  python -m dtp tree                         print the design tree
  python -m dtp check [design]               build, run checks, print a summary (exit 1 on failure)
  python -m dtp view [design]                render iso/front/right/top PNGs to out/views/ to look at
  python -m dtp contract [design]            print the full design contract as JSON
  python -m dtp export [design]              write STEP + STL files to out/export/
  python -m dtp preview [--base DESIGN] [--note WHY] name=value ...   a draft, shown in the browser

  python -m dtp node save ID (--parent NODE | --root) [--from candidate:ID] [name=value ...]
                          --label "..." [--request "<the user's words>"] [--note "why"] [--status S]
  python -m dtp node amend ID [--from candidate:ID] [name=value ...] [--label/--request/--note]
  python -m dtp node set ID [--status S] [--label/--request/--note]
  python -m dtp tag NAME NODE [--label "..."] [--note "..."]   add or move a tag (runs the checks)
  python -m dtp tag --delete NAME
  python -m dtp verify [TAG ...]             run the checks again for tags (all tags if none given)

A design is "default" (the defaults in model.py), node:<id>, tag:<name>,
candidate:<id> (a preview), or a bare node id or tag name. Without one, the
newest node is used.
"""
import argparse
import json
import sys
from dataclasses import asdict

from . import contract, designs, geometry, loader, tree


def _value(text):
    try:
        return json.loads(text)
    except ValueError:
        return text


def _changes(parser, items):
    changes = {}
    for item in items:
        if '=' not in item:
            parser.error(f'expected name=value, got {item}')
        key, value = item.split('=', 1)
        changes[key] = _value(value)
    return changes


def main(argv=None):
    parser = argparse.ArgumentParser(prog='python -m dtp', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    serve = sub.add_parser('serve')
    serve.add_argument('--port', type=int, default=8765)
    serve.add_argument('--no-browser', action='store_true', help='do not open a browser tab')
    sub.add_parser('tree')
    for name in ('check', 'contract', 'export', 'view'):
        command = sub.add_parser(name)
        command.add_argument('design', nargs='?', default=None)
    preview = sub.add_parser('preview')
    preview.add_argument('--base', default=None)
    preview.add_argument('--note', default='')
    preview.add_argument('changes', nargs='+', help='name=value (JSON values: 12.5, true, "text")')
    node = sub.add_parser('node')
    node.add_argument('action', choices=('save', 'amend', 'set'))
    node.add_argument('id')
    node.add_argument('changes', nargs='*', help='name=value')
    node.add_argument('--parent')
    node.add_argument('--root', action='store_true', help='a new root: changes are measured against the model.py defaults')
    node.add_argument('--from', dest='source', help='candidate:<id> of a preview to save')
    for option in ('label', 'request', 'note', 'status'):
        node.add_argument('--' + option)
    tag = sub.add_parser('tag')
    tag.add_argument('name')
    tag.add_argument('node', nargs='?')
    tag.add_argument('--label')
    tag.add_argument('--note')
    tag.add_argument('--delete', action='store_true')
    verify = sub.add_parser('verify')
    verify.add_argument('tags', nargs='*')
    args, extra = parser.parse_known_args(argv)
    # name=value pairs may come after options (node save ID --parent P wall=2 --label ...)
    stray = [item for item in extra if '=' not in item or item.startswith('-')]
    if stray or (extra and args.command != 'node'):
        parser.error(f'unrecognized arguments: {" ".join(stray or extra)}')
    if args.command == 'node':
        args.changes = list(args.changes) + extra

    if args.command == 'serve':
        from .server import serve as run
        run(args.port, open_browser=not args.no_browser)
        return 0

    project = loader.PROJECT
    try:
        model = project.model()
    except loader.ModelError as error:
        print(f'MODEL ERROR: {error}\n{error.detail}', file=sys.stderr)
        return 2
    try:
        return _run(parser, args, project, model)
    except ValueError as error:
        print(f'ERROR: {error}', file=sys.stderr)
        return 2


def _latest_or_default(project, model):
    latest = tree.view(project, model)['latest']
    return f'node:{latest}' if latest else designs.DEFAULT


def _run(parser, args, project, model):
    if args.command == 'tree':
        print(tree.outline(project, model))
        return 0

    if args.command == 'node':
        return _node(parser, args, project, model)

    if args.command == 'tag':
        if args.delete:
            print(json.dumps(tree.delete_tag(project, args.name)))
            return 0
        if not args.node:
            parser.error('give the node to pin the tag to: python -m dtp tag NAME NODE')
        saved = tree.save_tag(project, model, args.name, args.node, args.label or '', args.note)
        verified = saved['verified']
        print(f'tag {args.name} -> {args.node}: ' + ('checks pass' if verified['passed'] else 'checks FAIL: ' + '; '.join(verified['failed'])))
        return 0 if verified['passed'] else 1

    if args.command == 'verify':
        names = args.tags or list(tree.tags(project))
        failed = 0
        for name in names:
            verified = tree.verify_tag(project, model, name)['verified']
            failed += not verified['passed']
            print(f'{name}: ' + ('checks pass' if verified['passed'] else 'checks FAIL: ' + '; '.join(verified['failed'])))
        return 1 if failed else 0

    if args.command == 'preview':
        base = args.base or _latest_or_default(project, model)
        result = designs.preview(project, model, dict(base=base, changes=_changes(parser, args.changes), note=args.note, source='agent'))
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0 if result['passed'] else 1

    ref = args.design or _latest_or_default(project, model)
    params, meta = designs.resolve(project, model, ref)
    evaluation = geometry.evaluate(model, params)
    if args.command == 'contract':
        print(json.dumps(dict(meta, **evaluation.summary()), indent=2, ensure_ascii=False))
        return 0
    if args.command in ('view', 'export'):
        folder = project.out / ('views' if args.command == 'view' else 'export') / f'{meta["name"].replace(":", "-")}-{evaluation.revision[:8]}'
        if args.command == 'view':
            from .render import render_views
            written = render_views(evaluation, folder)
        else:
            written = geometry.export(evaluation, folder)
        print(f'{meta["label"]} ({meta["name"]})')
        for path in written:
            print(path.relative_to(project.root))
        if args.command == 'export' and not evaluation.passed:
            print('WARNING: some checks failed; see design.json in the export folder', file=sys.stderr)
        return 0
    # check
    print(f'{meta["label"]} ({meta["name"]})  revision {evaluation.revision}')
    for name, metric in evaluation.metrics.items():
        size = ' x '.join(f'{metric["bbox"][i + 3] - metric["bbox"][i]:.2f}' for i in range(3))
        role = '' if metric.get('role', 'printed') == 'printed' else f'  [{metric["role"]}]'
        print(f'  part {name:20s} {size} mm   volume {metric["volume"]:.1f} mm3{role}')
    for check in evaluation.checks:
        mark = 'PASS' if check['passed'] else ('FAIL' if check['severity'] == 'error' else 'WARN')
        print(f'  {mark}  {check["label"]}' + (f'  ({check["detail"]})' if check['detail'] else ''))
    for note in meta.get('notes', []):
        print(f'  NOTE  {note}')
    warnings = sum(1 for c in evaluation.checks if not c['passed'] and c['severity'] != 'error')
    if not evaluation.passed:
        print('Some checks failed.')
    elif warnings:
        print(f'No check failed; {warnings} warning{"s" if warnings != 1 else ""} above.')
    else:
        print('All checks passed.')
    return 0 if evaluation.passed else 1


def _node(parser, args, project, model):
    changes = _changes(parser, args.changes)
    if args.action == 'set':
        if changes or args.source:
            parser.error('node set only changes status, label, request or note; use node amend to change values')
        record = tree.update_node(project, args.id, args.status, args.label, args.request, args.note)
        print(json.dumps({k: record[k] for k in ('id', 'label', 'status')}, ensure_ascii=False))
        return 0
    library = tree.catalog(project)
    if args.action == 'save':
        if args.root == bool(args.parent):
            parser.error('give exactly one of --parent NODE or --root')
        base_node = args.parent
    else:
        base_node = args.id
    if args.source:
        if not args.source.startswith('candidate:'):
            parser.error('--from takes a preview: candidate:<id>')
        params, base_meta = designs.resolve(project, model, args.source)
        if args.action == 'amend' and base_meta.get('node') != args.id:
            raise ValueError(f'that preview was made on {base_meta.get("node") or "the defaults"}, not on {args.id}')
        params = contract.coerce(model, {**asdict(params), **changes})[0]
    else:
        base = tree.compose(model, base_node, library)[0] if base_node else model.Params()
        params = contract.coerce(model, {**asdict(base), **changes})[0]
    if args.action == 'save':
        record = tree.save_node(project, model, args.id, params, args.parent, args.label or '', args.request or '',
                                args.note or '', args.status or 'adopted')
        print(f'node {record["id"]} saved on {record["parent"] or "the defaults (a new root)"}: sets '
              + (json.dumps(record['params'], ensure_ascii=False) if record['params'] else 'nothing (the model.py defaults)'))
    else:
        record = tree.amend_node(project, model, args.id, params, args.label, args.request, args.note)
        print(f'node {record["id"]} amended: sets {json.dumps(record["params"], ensure_ascii=False)}; '
              f'{len(record["descendants"])} descendant(s) follow: {", ".join(record["descendants"]) or "none"}')
        if args.status:
            tree.update_node(project, args.id, args.status)
    return 0


if __name__ == '__main__':
    sys.exit(main())
