"""Hash only owned deliverables/runs, never kernel-runtime credential files.

Creation is exclusive; later invocations only verify the existing manifest.
This does not rerun a model, ILC, pytest or Notebook.
"""
from hashlib import sha256
from pathlib import Path
import argparse


ROOT = Path(__file__).resolve().parents[2]
ARTIFACTS = ROOT / 'artifacts' / 'comparison'
MANIFEST = ARTIFACTS / 'SHA256SUMS'


def digest(path):
    with path.open('rb') as handle:
        h = sha256()
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', default='SHA256SUMS')
    parser.add_argument('--include-workflow', action='store_true')
    parser.add_argument('--include-final', action='store_true')
    args = parser.parse_args()
    if Path(args.manifest).name != args.manifest:
        raise ValueError('Manifest must be an owned artifact basename')
    manifest = ARTIFACTS / args.manifest
    sources = [ROOT / name for name in (
        'comparison.py', 'comparison.ipynb', 'execute_comparison_notebook.py',
        'tests/test_comparison.py', 'COMPARISON_REPORT.ko.md')]
    sources.extend(ARTIFACTS / name for name in (
        'check_artifacts.py', 'validation.txt', 'comparison.executed.ipynb', 'latest-run.json'))
    sources.extend(p for p in (ARTIFACTS / 'runs').rglob('*') if p.is_file())
    if args.include_workflow:
        sources.extend(ARTIFACTS / name for name in (
            'mock_workflow.py', 'latest-workflow.json', 'comparison.workflow.executed.ipynb',
            'validation-workflow.txt', 'SHA256SUMS'))
        sources.extend(p for p in (ARTIFACTS / 'workflow-runs').rglob('*') if p.is_file())
    if args.include_final:
        if not args.include_workflow:
            raise ValueError('Final snapshot includes workflow evidence too')
        sources.extend((ROOT / 'README.md', ARTIFACTS / 'latest-final-workflow.json',
            ARTIFACTS / 'comparison.final.executed.ipynb', ARTIFACTS / 'validation-final.txt',
            ARTIFACTS / 'WORKFLOW_SHA256SUMS'))
        preserved = 0
        for line in (ARTIFACTS / 'WORKFLOW_SHA256SUMS').read_text().splitlines():
            expected, relative = line.split('  ', 1)
            if relative.startswith('artifacts/comparison/runs/'):
                assert digest(ROOT / relative) == expected, f'Original comparison/checkpoint changed: {relative}'
                preserved += 1
        assert preserved > 0
        print(f'Original comparison/checkpoint files unchanged against prior manifest: {preserved}')
    sources = sorted(set(sources))
    if not manifest.exists():
        with manifest.open('x') as handle:
            for path in sources:
                handle.write(f'{digest(path)}  {path.relative_to(ROOT)}\n')
    entries = []
    for line in manifest.read_text().splitlines():
        expected, relative = line.split('  ', 1)
        path = ROOT / relative
        assert path in sources, f'Unexpected manifest target: {relative}'
        assert digest(path) == expected, f'Checksum mismatch: {relative}'
        entries.append(path)
    assert len(entries) == len(set(entries)) == len(sources)
    print(f'Verified {len(entries)} exact deliverable/checkpoint SHA256 entries; kernel-runtime excluded.')
    print(f'Manifest SHA256: {digest(manifest)}')
    print(f'Report SHA256: {digest(ROOT / "COMPARISON_REPORT.ko.md")}')


if __name__ == '__main__':
    main()
