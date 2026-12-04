"""Command line for the workbench. Run from the project folder:

  python -m dtp serve [--port 8765]          start the browser workbench
  python -m dtp check [design]               build, run checks, print a summary (exit 1 on failure)
  python -m dtp contract [design]            print the full design contract as JSON
  python -m dtp preview [--base NAME] key=value ...   preview a change without the server
  python -m dtp export [design]              write STEP + STL files to out/export/
  python -m dtp view [design]                render iso/front/right/top PNGs to out/views/ to look at

A design is "default" (the defaults in model.py), a saved name from designs/,
or "candidate:<id>" for a preview.
"""
import argparse
import json
import sys

from . import designs, geometry, loader


def _value(text):
    try:
        return json.loads(text)
    except ValueError:
        return text


def main(argv=None):
    parser = argparse.ArgumentParser(prog='python -m dtp', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    serve = sub.add_parser('serve')
    serve.add_argument('--port', type=int, default=8765)
    for name in ('check', 'contract', 'export', 'view'):
        command = sub.add_parser(name)
        command.add_argument('design', nargs='?', default=designs.DEFAULT)
    preview = sub.add_parser('preview')
    preview.add_argument('--base', default=designs.DEFAULT)
    preview.add_argument('--note', default='')
    preview.add_argument('changes', nargs='+', help='parameter=value (JSON values: 12.5, true, "text")')
    args = parser.parse_args(argv)

    if args.command == 'serve':
        from .server import serve as run
        run(args.port)
        return 0

    project = loader.PROJECT
    try:
        model = project.model()
    except loader.ModelError as error:
        print(f'MODEL ERROR: {error}\n{error.detail}', file=sys.stderr)
        return 2

    if args.command == 'preview':
        changes = {}
        for item in args.changes:
            if '=' not in item:
                parser.error(f'expected parameter=value, got {item}')
            key, value = item.split('=', 1)
            changes[key] = _value(value)
        result = designs.preview(project, model, dict(base=args.base, changes=changes, note=args.note, source='agent'))
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0 if result['passed'] else 1

    params, meta = designs.resolve(project, model, args.design)
    evaluation = geometry.evaluate(model, params)
    if args.command == 'contract':
        print(json.dumps(dict(meta, **evaluation.summary()), indent=2, ensure_ascii=False))
        return 0
    if args.command == 'view':
        from .render import render_views
        folder = project.out / 'views' / f'{args.design.replace(":", "-")}-{evaluation.revision[:8]}'
        for path in render_views(evaluation, folder):
            print(path.relative_to(project.root))
        return 0
    if args.command == 'export':
        folder = project.out / 'export' / f'{args.design.replace(":", "-")}-{evaluation.revision[:8]}'
        for path in geometry.export(evaluation, folder):
            print(path.relative_to(project.root))
        if not evaluation.passed:
            print('WARNING: some checks failed; see design.json in the export folder', file=sys.stderr)
        return 0
    # check
    print(f'{meta["label"]}  revision {evaluation.revision}')
    for name, metric in evaluation.metrics.items():
        size = ' x '.join(f'{metric["bbox"][i + 3] - metric["bbox"][i]:.2f}' for i in range(3))
        print(f'  part {name:20s} {size} mm   volume {metric["volume"]:.1f} mm3')
    for check in evaluation.checks:
        mark = 'PASS' if check['passed'] else ('FAIL' if check['severity'] == 'error' else 'WARN')
        print(f'  {mark}  {check["label"]}' + (f'  ({check["detail"]})' if check['detail'] else ''))
    for note in meta.get('notes', []):
        print(f'  NOTE  {note}')
    print('All checks passed.' if evaluation.passed else 'Some checks failed.')
    return 0 if evaluation.passed else 1


if __name__ == '__main__':
    sys.exit(main())
