"""Targeted standalone ILC contracts; no full suite, grid or Model A training."""
from dataclasses import replace
import json
from pathlib import Path
import numpy as np
import pytest
from data_contract import grouped_split
from dpd_common import DigitalLimits
from ilc import run_ilc, StopLatch
from ilc_demo import toy_inputs, linear_toy_callbacks
from ilc_storage import iter_records, load_record


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def setup_run(tmp_path, **overrides):
    config, target, initial = toy_inputs(samples=32, sample_rate_hz=1e6, amplitude=0.1, seed=7)
    measure, update = linear_toy_callbacks(gain=0.8+0.2j, step=0.5)
    args = dict(target=target, initial_drive=initial, measure=measure, update=update,
        config=config, limits=DigitalLimits(0.5, 0.3), max_iterations=64,
        max_seconds=30, max_observations=64, observation_cost=2,
        max_observation_cost=128, tolerance_mse=1e-14, worsening_factor=1.01,
        selection='best_observed', latch=StopLatch(), stop_requested=lambda: False,
        output_dir=tmp_path / 'run', update_rule_id='test-only-fixed-step')
    args.update(overrides)
    return args


def events(result):
    return [json.loads(line) for line in Path(result.history_path).read_text().splitlines()]


def summary(result):
    return json.loads((Path(result.history_path).parent / 'summary.json').read_text())


@pytest.mark.parametrize('gain,step', [(1+0j, 1), (0.8+0.2j, 0.5)])
def test_linear_convergence_roundtrip_correspondence(tmp_path, gain, step):
    seen = []
    measure, update = linear_toy_callbacks(gain=gain, step=step)

    def capture(drive):
        seen.append((drive.record_id, drive.iq.copy()))
        return measure(drive)

    args = setup_run(tmp_path, measure=capture, update=update)
    result = run_ilc(**args)
    assert result.status == 'converged'
    assert result.measurement_attempts == result.accepted_observations == len(seen)
    np.testing.assert_allclose(result.selected_drive.iq, args['target'].iq / gain, atol=2e-6)
    assert result.selected_drive.record_id != args['target'].record_id
    rows = [e for e in events(result) if e['kind'] == 'accepted_observation']
    errors = [e['mse'] for e in rows]
    assert all(b < a for a, b in zip(errors, errors[1:]))
    for (drive_id, iq), row in zip(seen, rows):
        drive = load_record(Path(result.history_path).parent / row['drive'])
        output = load_record(Path(result.history_path).parent / row['observation'])
        assert drive.record_id == output.corresponding_drive_id == drive_id
        np.testing.assert_array_equal(drive.iq, iq)
        np.testing.assert_array_equal(output.iq, gain * iq)
        assert drive.ilc_trajectory_id == output.ilc_trajectory_id == result.trajectory_id
    saved = load_record(Path(result.history_path).parent / summary(result)['selected_drive'])
    np.testing.assert_array_equal(saved.iq, result.selected_drive.iq)
    assert saved.record_id == result.selected_drive.record_id
    assert saved.ilc_trajectory_id == result.selected_drive.ilc_trajectory_id


@pytest.mark.parametrize('limits,initial', [
    (DigitalLimits(), None), (DigitalLimits(0.05, 0.04), 'over'),
    (DigitalLimits(1, 0.01), 'over')])
def test_fail_closed_before_first_measurement(tmp_path, limits, initial):
    calls = []
    args = setup_run(tmp_path, limits=limits, measure=lambda drive: calls.append(drive))
    if initial:
        args['initial_drive'] = replace(args['initial_drive'], iq=np.full(32, 0.1+0j))
    result = run_ilc(**args)
    assert result.status == 'error' and result.selected_drive is None
    assert result.measurement_attempts == 0 and not calls
    assert args['latch'].tripped
    assert summary(result)['reason']


def test_update_limit_checked_before_next_callback(tmp_path):
    result = run_ilc(**setup_run(tmp_path, update=lambda *a: np.ones(32, complex)))
    assert result.status == 'error' and result.measurement_attempts == 1
    assert result.unobserved_candidate is not None
    assert result.selected_drive.record_id == result.last_observed_drive.record_id
    assert result.selected_drive.record_id != result.unobserved_candidate.record_id
    np.testing.assert_array_equal(result.unobserved_candidate.iq, np.ones(32))


@pytest.mark.parametrize('overrides,status,count', [
    ({'max_iterations': 0}, 'iteration_budget', 0),
    ({'max_iterations': 2}, 'iteration_budget', 2),
    ({'max_observations': 0}, 'observation_budget', 0),
    ({'max_observations': 2}, 'observation_budget', 2),
    ({'max_observation_cost': 0}, 'cost_budget', 0),
    ({'max_observation_cost': 3}, 'cost_budget', 1),
    ({'max_observation_cost': 4}, 'cost_budget', 2)])
def test_count_cost_budgets(tmp_path, overrides, status, count):
    args = setup_run(tmp_path, **overrides)
    result = run_ilc(**args)
    assert result.status == status and result.measurement_attempts == count
    assert result.observation_cost_spent == count * 2
    assert not args['latch'].tripped
    if count:
        assert result.unobserved_candidate is None


def test_time_budget_before_callback(tmp_path):
    clock = Clock()

    def stop():
        clock.now = 31
        return False

    result = run_ilc(**setup_run(tmp_path, clock=clock, stop_requested=stop))
    assert result.status == 'time_budget' and result.measurement_attempts == 0


def test_late_capture_archived_not_selected(tmp_path):
    clock = Clock()
    measure, _ = linear_toy_callbacks(gain=1, step=1)

    def slow(drive):
        clock.now += 31
        return measure(drive)

    result = run_ilc(**setup_run(tmp_path, clock=clock, measure=slow))
    assert result.status == 'time_budget' and result.completed_observations == 1
    assert result.accepted_observations == 0 and result.selected_drive is None
    assert result.elapsed_seconds == 31
    assert any(e['kind'] == 'measurement_return' for e in events(result))


def test_update_timeout_keeps_observed_selection(tmp_path):
    clock = Clock()

    def slow_update(target, drive, observed, iteration):
        clock.now += 31
        return drive.iq + 0.01

    result = run_ilc(**setup_run(tmp_path, clock=clock, update=slow_update))
    assert result.status == 'time_budget' and result.measurement_attempts == 1
    assert result.unobserved_candidate.record_id != result.selected_drive.record_id


@pytest.mark.parametrize('selection,expected_index', [('best_observed', 0), ('last_observed', 1)])
def test_worsening_and_selection(tmp_path, selection, expected_index):
    result = run_ilc(**setup_run(tmp_path, selection=selection,
        update=lambda target, drive, observed, i: drive.iq - target.iq))
    assert result.status == 'worsened' and result.accepted_observations == 2
    rows = [e for e in events(result) if e['kind'] == 'accepted_observation']
    assert summary(result)['selected_drive'] == rows[expected_index]['drive']


@pytest.mark.parametrize('failure', ['nan-update', 'communication', 'nan-observation', 'interrupt'])
def test_errors_archive_and_latch(tmp_path, failure):
    args = setup_run(tmp_path)
    if failure == 'nan-update':
        args['update'] = lambda *a: np.full(32, complex(np.nan, 0))
    else:
        def fail(drive):
            if failure == 'communication':
                raise ConnectionError('mock timeout')
            if failure == 'interrupt':
                raise KeyboardInterrupt('mock user interrupt')
            return replace(drive, role='observed_pa_output', iq=np.full(32, complex(np.nan, 0)),
                           corresponding_drive_id=drive.record_id)
        args['measure'] = fail
    result = run_ilc(**args)
    assert result.status == ('interrupted' if failure == 'interrupt' else 'error')
    assert args['latch'].tripped and result.measurement_attempts == 1
    assert result.observation_cost_spent == 2
    assert summary(result)['reason'] and events(result)[-1]['kind'] == 'final'
    if failure == 'nan-update':
        assert result.selected_drive is not None
        raw = next((tmp_path / 'run').glob('candidate-*.bin'))
        assert np.any(np.isnan(np.frombuffer(raw.read_bytes(), dtype='<f8')))


def test_stop_latch_reentry_and_explicit_reset(tmp_path):
    latch = StopLatch()
    args = setup_run(tmp_path, latch=latch, stop_requested=lambda: True)
    result = run_ilc(**args)
    assert result.status == 'stopped' and result.measurement_attempts == 0
    args.update(stop_requested=lambda: False, output_dir=tmp_path / 'rerun')
    result = run_ilc(**args)
    assert result.status == 'latched' and result.measurement_attempts == 0
    with pytest.raises(ValueError):
        latch.manual_reset(acknowledgement='automatic')
    latch.manual_reset(acknowledgement='mock-only manual reset')
    args['output_dir'] = tmp_path / 'manual-reset'
    assert run_ilc(**args).status == 'converged'


def test_fixed_output_reuse_is_rejected(tmp_path):
    measure, _ = linear_toy_callbacks(gain=1, step=0.5)
    fixed = []

    def stale(drive):
        if not fixed:
            fixed.append(measure(drive))
        return fixed[0]

    result = run_ilc(**setup_run(tmp_path, measure=stale))
    assert result.status == 'error' and result.measurement_attempts == 2
    assert result.accepted_observations == 1
    assert 'Reused observation ID' in result.reason


@pytest.mark.parametrize('change', ['drive_id', 'trajectory', 'units', 'gain', 'measured', 'config'])
def test_contract_mismatch(tmp_path, change):
    args = setup_run(tmp_path)
    measure = args['measure']
    if change == 'config':
        args['config'] = replace(args['config'], acquisition_samples=16)
    else:
        def wrong(drive):
            obs = measure(drive)
            if change == 'drive_id':
                return replace(obs, corresponding_drive_id='different-drive')
            if change == 'trajectory':
                return replace(obs, ilc_trajectory_id='foreign-trajectory')
            if change == 'units':
                return replace(obs, units='volts')
            if change == 'gain':
                return replace(obs, applied_gain=2)
            return replace(obs, provenance='measured')
        args['measure'] = wrong
    result = run_ilc(**args)
    assert result.status == 'error' and result.accepted_observations == 0


def test_trajectory_group_leakage_and_lazy_records(tmp_path):
    result = run_ilc(**setup_run(tmp_path))
    iterator = iter_records(tmp_path / 'run')
    assert iter(iterator) is iterator
    records = list(iterator)
    assert {r.ilc_trajectory_id for r in records} == {result.trajectory_id}
    # Deliberately disjoint waveform/capture IDs still group by trajectory.
    independent_labels = [replace(r, waveform_id=f'w-{i}', capture_group_id=f'c-{i}')
                          for i, r in enumerate(records)]
    split = grouped_split(independent_labels, seed=0)
    assert split['independent_groups'] == 1 and split['status'] == 'unevaluated'


def test_archive_no_overwrite(tmp_path):
    args = setup_run(tmp_path)
    run_ilc(**args)
    with pytest.raises(FileExistsError):
        run_ilc(**args)


def test_model_a_teacher_contract_without_training(tmp_path):
    from model_a import ReferencePair
    result = run_ilc(**setup_run(tmp_path))
    target = next(iter_records(tmp_path / 'run'))
    pair = ReferencePair(target, result.selected_drive, 'synthetic_teacher')
    assert pair.target.role == 'target' and pair.reference_drive.role == 'drive'
    assert pair.target.ilc_trajectory_id == pair.reference_drive.ilc_trajectory_id
    with pytest.raises(ValueError, match='Teacher kind/provenance mismatch'):
        ReferencePair(target, result.selected_drive, 'recorded_ilc_drive')
    with pytest.raises(ValueError):
        ReferencePair(target, target, 'synthetic_teacher')


def test_rejected_foreign_capture_not_in_training_iterator(tmp_path):
    measure, _ = linear_toy_callbacks(gain=1, step=0.5)

    def wrong(drive):
        return replace(measure(drive), ilc_trajectory_id='foreign')

    result = run_ilc(**setup_run(tmp_path, measure=wrong))
    assert result.status == 'error'
    records = list(iter_records(tmp_path / 'run'))
    assert len(records) == 1 and records[0].role == 'target'
    assert records[0].ilc_trajectory_id == result.trajectory_id


def test_stop_after_capture_does_not_update(tmp_path):
    measured = []
    measure, _ = linear_toy_callbacks(gain=1, step=0.5)

    def capture(drive):
        measured.append(drive.record_id)
        return measure(drive)

    def forbidden_update(*args):
        raise AssertionError('stop must be checked before update')

    result = run_ilc(**setup_run(tmp_path, measure=capture, update=forbidden_update,
                                stop_requested=lambda: bool(measured)))
    assert result.status == 'stopped' and result.accepted_observations == 1
    assert result.unobserved_candidate is None and result.selected_drive is not None
