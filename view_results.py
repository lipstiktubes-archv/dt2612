"""Read an existing saved result without learning, ILC or instrument operations."""
import argparse
import json
from pathlib import Path
from comparison import load_run
from model_a_storage import _encode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', required=True, type=Path)
    parser.add_argument('--model', default='all', choices=('all','i','ii','iii','iv','v','vi','vii','viii','ix','x'))
    args = parser.parse_args()
    summary, settings, pairs, candidates = load_run(args.run)
    rows = [r for r in summary['table'] if args.model == 'all' or r['model'] == args.model]
    result = dict(status='saved_result_read_only', run=str(args.run.absolute()),
        archived_original_output=summary['output'], source=summary['source'], phase_mode=settings.phase_mode,
        model=args.model, loaded_model_count=len(candidates), input_pairs=len(pairs), table=rows,
        files={name:str(args.run/name) for name in ('comparison.png','toy-spectrum-am.png','table.csv','settings.json','SOURCE_PROVENANCE.json')},
        additional_fit_ILC_TX_notebook_calls=0)
    print(json.dumps(_encode(result), indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
