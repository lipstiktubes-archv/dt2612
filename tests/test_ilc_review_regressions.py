"""Independent-review regressions: four samples, at most two observations."""
from dataclasses import replace
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from data_contract import grouped_split
from dpd_common import DigitalLimits
from ilc import StopLatch, run_ilc
from ilc_demo import linear_toy_callbacks, toy_inputs
from ilc_storage import iter_records, load_record


def arguments(tmp_path, **overrides):
    config, target, initial = toy_inputs(samples=4, sample_rate_hz=1e6, amplitude=0.1, seed=7)
    measure, update = linear_toy_callbacks(gain=1, step=0.5)
    args = dict(target=target, initial_drive=initial, measure=measure, update=update,
                config=config, limits=DigitalLimits(0.5, 0.3), max_iterations=2,
                max_seconds=30, max_observations=2, observation_cost=1,
                max_observation_cost=2, tolerance_mse=0, worsening_factor=2,
                selection='best_observed', latch=StopLatch(), stop_requested=lambda: False,
                output_dir=tmp_path / 'run', update_rule_id='review-only', clock=lambda: 0)
    args.update(overrides)
    return args


def mutate(record):
    record.iq.setflags(write=True)
    record.iq[:] = 9


def verify_archive(result):
    directory = Path(result.history_path).parent
    summary = json.loads((directory / 'summary.json').read_text())
    assert summary['status'] == result.status
    assert summary['reason'] == result.reason
    assert summary['accepted_observations'] == result.accepted_observations
    if result.selected_drive is not None:
        saved = load_record(directory / summary['selected_drive'])
        np.testing.assert_array_equal(saved.iq, result.selected_drive.iq)
    records = list(iter_records(directory))
    assert len(records) == len({r.record_id for r in records})
    grouped_split(records, seed=0)
    return records


@pytest.mark.parametrize('selection', ['best_observed', 'last_observed'])
def test_update_mutation_cannot_rewrite_observed_teacher(tmp_path, selection):
    def update(target, drive, observed, iteration):
        for record in (target, drive, observed):
            mutate(record)
        return np.full(4, 9+0j)

    result = run_ilc(**arguments(tmp_path, selection=selection, update=update))
    assert result.status == 'error' and result.accepted_observations == 1
    assert np.max(np.abs(result.selected_drive.iq)) == 0
    assert np.max(np.abs(result.best_observed_drive.iq)) == 0
    assert np.max(np.abs(result.last_observed_drive.iq)) == 0
    verify_archive(result)


def test_measure_mutation_is_not_accepted_as_canonical_drive(tmp_path):
    measure, _ = linear_toy_callbacks(gain=1, step=0.5)

    def corrupt(drive):
        mutate(drive)
        return measure(drive)

    result = run_ilc(**arguments(tmp_path, measure=corrupt))
    assert result.status == 'error'
    assert result.accepted_observations == 0 and result.selected_drive is None
    assert np.max(np.abs(result.unobserved_candidate.iq)) == 0
    verify_archive(result)


def test_stop_closure_cannot_mutate_original_inputs_after_entry(tmp_path):
    args = arguments(tmp_path)
    original_target = args['target'].iq.copy()

    def stop():
        mutate(args['target'])
        mutate(args['initial_drive'])
        return False

    args['stop_requested'] = stop
    result = run_ilc(**args)
    assert result.status == 'iteration_budget' and result.accepted_observations == 2
    records = verify_archive(result)
    np.testing.assert_array_equal(records[0].iq, original_target)
    np.testing.assert_array_equal(records[1].iq, np.zeros(4))


def test_retained_callback_records_cannot_change_internal_snapshots(tmp_path):
    args = arguments(tmp_path)
    measure, update = args['measure'], args['update']
    retained = []

    def capture(drive):
        observation = measure(drive)
        retained.extend((drive, observation))
        return observation

    def change_retained(target, drive, observed, iteration):
        for record in retained:
            mutate(record)
        return update(target, drive, observed, iteration)

    args.update(measure=capture, update=change_retained)
    result = run_ilc(**args)
    assert result.accepted_observations == 2
    records = verify_archive(result)
    np.testing.assert_array_equal(records[2].iq, np.zeros(4))
    for record in retained:
        mutate(record)
    verify_archive(result)


@pytest.mark.parametrize('boundary', ['measure', 'update', 'stop-first', 'stop-after-measure'])
def test_live_latch_stops_all_later_callbacks(tmp_path, boundary):
    args = arguments(tmp_path)
    original_measure, original_update = args['measure'], args['update']
    calls = []
    stop_count = 0
    tripped_at = []

    def trip():
        args['latch'].trip('review live trip')
        tripped_at.append(len(calls))

    def measure(drive):
        calls.append('measure')
        observation = original_measure(drive)
        if boundary == 'measure':
            trip()
        return observation

    def update(*values):
        calls.append('update')
        candidate = original_update(*values)
        if boundary == 'update':
            trip()
        return candidate

    def stop():
        nonlocal stop_count
        calls.append('stop')
        stop_count += 1
        if boundary == 'stop-first' or (boundary == 'stop-after-measure' and stop_count == 2):
            trip()
        return False

    def clock():
        calls.append('clock')
        return 0

    args.update(measure=measure, update=update, stop_requested=stop, clock=clock)
    result = run_ilc(**args)
    assert tripped_at and len(calls) == tripped_at[0], calls
    assert result.status == 'latched' and result.reason == 'review live trip'
    assert result.accepted_observations == (1 if boundary in ('update', 'stop-after-measure') else 0)
    assert result.measurement_attempts == (0 if boundary == 'stop-first' else 1)
    verify_archive(result)


def test_stop_true_and_trip_preserves_trip_reason(tmp_path):
    args = arguments(tmp_path)

    def stop():
        args['latch'].trip('side effect reason')
        return True

    args['stop_requested'] = stop
    result = run_ilc(**args)
    assert result.status == 'latched' and result.reason == 'side effect reason'
    assert args['latch'].reason == 'side effect reason'
    assert result.measurement_attempts == 0
    verify_archive(result)


@pytest.mark.parametrize('collision', ['target', 'initial', 'current', 'next', 'future'])
def test_observation_ids_cannot_collide_with_lifecycle(tmp_path, collision):
    args = arguments(tmp_path)
    measure = args['measure']

    def capture(drive):
        ids = dict(target=args['target'].record_id, initial=args['initial_drive'].record_id,
                   current=drive.record_id, next=f'{drive.ilc_trajectory_id}-drive-1',
                   future=f'{drive.ilc_trajectory_id}-drive-999')
        return replace(measure(drive), record_id=ids[collision])

    args['measure'] = capture
    result = run_ilc(**args)
    assert result.status == 'error' and result.accepted_observations == 0
    assert result.measurement_attempts == 1
    records = verify_archive(result)
    assert len(records) == 1
    # Conflicting callback metadata must not become an ordinary archived IQRecord.
    directory = Path(result.history_path).parent
    record_ids = [json.loads(p.read_text())['record_id'] for p in directory.glob('record-*.json')]
    assert len(record_ids) == len(set(record_ids))


@pytest.mark.parametrize('input_name,index', [('target', 0), ('initial_drive', 0), ('target', 1), ('initial_drive', 1)])
def test_input_ids_cannot_claim_generated_drive_namespace(tmp_path, monkeypatch, input_name, index):
    monkeypatch.setattr('ilc.uuid.uuid4', lambda: SimpleNamespace(hex='review-fixed'))
    args = arguments(tmp_path)
    args[input_name] = replace(args[input_name], record_id=f'ilc-review-fixed-drive-{index}')
    result = run_ilc(**args)
    assert result.status == 'error' and result.measurement_attempts == 0
    assert result.accepted_observations == 0
    verify_archive(result)


@pytest.mark.parametrize('boundary', ['final-measure', 'update'])
def test_stop_side_effect_checked_at_return_even_at_budget_end(tmp_path, boundary):
    args = arguments(tmp_path, max_iterations=1 if boundary == 'final-measure' else 2)
    measure, update = args['measure'], args['update']
    requested = False
    measures = []

    def capture(drive):
        nonlocal requested
        measures.append(drive.record_id)
        if boundary == 'final-measure':
            requested = True
        return measure(drive)

    def step(*values):
        nonlocal requested
        requested = True
        return update(*values)

    args.update(measure=capture, update=step, stop_requested=lambda: requested)
    result = run_ilc(**args)
    assert result.status == 'stopped' and len(measures) == 1
    assert result.accepted_observations == 1
    verify_archive(result)


@pytest.mark.parametrize('boundary', ['measure', 'update'])
def test_trip_then_callback_exception_preserves_original_reason(tmp_path, boundary):
    args = arguments(tmp_path)

    def fail(*values):
        args['latch'].trip('original trip')
        raise RuntimeError('secondary callback exception')

    args[boundary] = fail
    result = run_ilc(**args)
    assert result.status == 'latched' and result.reason == 'original trip'
    assert args['latch'].reason == 'original trip'
    assert result.accepted_observations == (1 if boundary == 'update' else 0)
    verify_archive(result)


@pytest.mark.parametrize('first_sample', [0, 12345])
def test_injected_clock_trip_cannot_enter_any_more_callbacks(tmp_path, first_sample):
    args = arguments(tmp_path)
    calls = []

    def clock():
        calls.append('clock')
        args['latch'].trip('clock trip')
        return first_sample

    args.update(clock=clock, stop_requested=lambda: calls.append('stop'),
                measure=lambda drive: calls.append('measure'), update=lambda *values: calls.append('update'))
    result = run_ilc(**args)
    assert calls == ['clock']
    assert result.status == 'latched' and result.reason == 'clock trip'
    assert result.elapsed_seconds == 0
    directory = Path(result.history_path).parent
    assert json.loads((directory / 'summary.json').read_text())['elapsed_seconds'] == 0
    final = json.loads(Path(result.history_path).read_text().splitlines()[-1])
    assert final['kind'] == 'final' and final['elapsed_seconds'] == 0
    verify_archive(result)


@pytest.mark.parametrize('successful_samples', [0, 1, 2])
@pytest.mark.parametrize('trip_before_exception', [False, True])
def test_clock_exception_elapsed_uses_only_returned_samples(tmp_path, successful_samples, trip_before_exception):
    args = arguments(tmp_path)
    calls = []

    def clock():
        calls.append('clock')
        if len(calls) > successful_samples:
            if trip_before_exception:
                args['latch'].trip('clock exception trip')
            raise RuntimeError('clock failed before returning sample')
        return 12345 + 2 * (len(calls) - 1)

    other_calls = []
    args.update(clock=clock, stop_requested=lambda: False,
                measure=lambda drive: other_calls.append('measure'),
                update=lambda *values: other_calls.append('update'))
    result = run_ilc(**args)
    assert len(calls) == successful_samples + 1 and not other_calls
    assert result.status == ('latched' if trip_before_exception else 'error')
    assert result.reason == ('clock exception trip' if trip_before_exception else
                             'RuntimeError: clock failed before returning sample')
    expected_elapsed = 2 if successful_samples == 2 else 0
    assert result.elapsed_seconds == expected_elapsed
    directory = Path(result.history_path).parent
    summary = json.loads((directory / 'summary.json').read_text())
    final = json.loads(Path(result.history_path).read_text().splitlines()[-1])
    assert summary['elapsed_seconds'] == final['elapsed_seconds'] == expected_elapsed
    verify_archive(result)
