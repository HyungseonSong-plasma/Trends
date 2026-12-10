"""Read-only lifecycle CLI: snapshot, history, independence, roadmap."""
import argparse
import json
from pathlib import Path
from conformance import load, require
from versioning import snapshot, delta, records, history
from independence import assess
from improvements import inspect_roadmap


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('snapshot', 'delta', 'history', 'independence', 'roadmap'))
    parser.add_argument('inputs', type=Path, nargs='+')
    parser.add_argument('--workspace', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        inputs = [p.resolve() for p in args.inputs]
        output = args.output.resolve()
        require(not any(output == p or (p.is_dir() and output.is_relative_to(p)) for p in inputs), 'output overlaps inputs')
        if args.mode == 'history':
            result = history([records(p) for p in inputs])
        elif args.mode == 'delta':
            require(len(inputs) == 2, 'delta needs two directories')
            result = delta(*(snapshot(p) for p in inputs))
        else:
            require(len(inputs) == 1, 'one input required')
            if args.mode == 'snapshot':
                result = snapshot(inputs[0])
            else:
                require(args.workspace is not None, 'workspace required')
                result = (assess if args.mode == 'independence' else inspect_roadmap)(load(inputs[0]), args.workspace.resolve())
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open('x', encoding='utf-8') as stream:
            json.dump(result, stream, indent=2, ensure_ascii=False, allow_nan=False)
            stream.write('\n')
        print(result.get('status', 'RECORDED'))
        if result.get('status') in ('NEEDS_REVIEW', 'REVIEW_REQUIRED'):
            return 1
        return 0
    except (ValueError, TypeError, KeyError, OSError, SyntaxError) as exc:
        parser.exit(2, f'lifecycle: {exc}\n')


if __name__ == '__main__':
    raise SystemExit(main())
