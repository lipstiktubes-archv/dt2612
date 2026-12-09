"""Read back real standalone/notebook artifacts and emit numeric verification."""
import argparse
import json
from pathlib import Path
import xml.etree.ElementTree as ET
import numpy as np
from ilc_storage import load_record, iter_records, write_json


def verify_trajectory(directory, *, gain, step):
    directory = Path(directory).resolve()
    summary = json.loads((directory / 'summary.json').read_text())
    events = [json.loads(line) for line in (directory / 'events.jsonl').read_text().splitlines()]
    rows = [e for e in events if e['kind'] == 'accepted_observation']
    target = next(iter_records(directory))
    assert summary['mode'] == 'mock' and summary['measured'] is False
    assert summary['status'] == 'converged'
    assert summary['accepted_observations'] == len(rows)
    assert summary['measurement_attempts'] == sum(e['kind'] == 'measurement_start' for e in events)
    assert summary['completed_observations'] == sum(e['kind'] == 'measurement_return' for e in events)
    for row in rows:
        drive = load_record(directory / row['drive'])
        output = load_record(directory / row['observation'])
        assert output.corresponding_drive_id == drive.record_id
        assert output.ilc_trajectory_id == drive.ilc_trajectory_id == summary['trajectory_id']
        np.testing.assert_array_equal(output.iq, gain * drive.iq)
    errors = [r['mse'] for r in rows]
    expected_ratio = float(abs(1 - step * gain) ** 2)
    ratios = np.asarray(errors[1:]) / np.asarray(errors[:-1])
    np.testing.assert_allclose(ratios, expected_ratio, rtol=1e-8, atol=1e-12)
    selected = load_record(directory / summary['selected_drive'])
    final_drive_error = float(np.max(np.abs(selected.iq - target.iq / gain)))
    assert errors[-1] <= 1e-14 and final_drive_error < 2e-6
    assert summary['unobserved_candidate_id'] is None
    stream_count = sum(1 for _ in iter_records(directory))
    assert stream_count == 1 + 2 * len(rows)
    return dict(directory=str(directory), trajectory_id=summary['trajectory_id'],
        status=summary['status'], measurement_attempts=summary['measurement_attempts'],
        elapsed_seconds=summary['elapsed_seconds'], observation_cost_spent=summary['observation_cost_spent'],
        initial_mse=errors[0], final_mse=errors[-1], expected_mse_ratio=expected_ratio,
        observed_mse_ratio_min=float(ratios.min()), observed_mse_ratio_max=float(ratios.max()),
        max_selected_drive_error_vs_x_over_toy_gain=final_drive_error,
        streamed_contract_record_count=stream_count, selected_drive_metadata=summary['selected_drive'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--trajectory-dir', action='append', required=True)
    parser.add_argument('--pytest-xml', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    suites = list(ET.parse(args.pytest_xml).getroot().iter('testsuite'))
    tests = sum(int(s.attrib['tests']) for s in suites)
    failures = sum(int(s.attrib['failures']) + int(s.attrib['errors']) for s in suites)
    assert tests == 35 and failures == 0
    evidence = dict(scope='synthetic/mock only; no PA or Model A training',
        tests=tests, failures=failures, pytest_xml=str(args.pytest_xml.resolve()),
        trajectories=[verify_trajectory(p, gain=0.8+0.2j, step=0.5) for p in args.trajectory_dir])
    write_json(args.output, evidence)
    print(json.dumps(evidence, indent=2))


if __name__ == '__main__':
    main()
