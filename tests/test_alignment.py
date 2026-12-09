"""New alignment-only synthetic tests; no ILC/model fitting or hardware."""
from dataclasses import asdict, replace
import json
import numpy as np
import pytest
from alignment import AmbiguousAlignment, apply, fit_calibration, load_manifest, save_manifest
from data_contract import IQRecord
from metrics import ComparisonSpec, nmse


def records(*, seed=7, samples=64, lag=3, gain=1.7*np.exp(0.4j), label='cal'):
    rng = np.random.default_rng(seed)
    x = rng.normal(size=samples) + 1j*rng.normal(size=samples)
    y = np.full(samples, 999+111j, complex)  # Deliberately invalid acquisition edges.
    a, b = max(0, -lag), min(samples, samples-lag)
    y[a+lag:b+lag] = gain*x[a:b]
    target = IQRecord(record_id=f'{label}-target', role='target', iq=x, provenance='mock',
        waveform_id=label, capture_group_id=label, operating_point_id='synthetic-only',
        sample_rate_hz=1e6, units='reference-arbitrary', reference_plane='reference-plane',
        valid_start=0, valid_stop=samples, alignment_rule_id='identity-v1', alignment_basis='none',
        delay_samples=0, phase_rad=0, applied_gain=1, target_linear_gain=1,
        normalization_history=('synthetic source; no scaling',), source_path=f'generated:{label}:x',
        source_format='complex128', trigger_or_time='synthetic')
    drive = replace(target, record_id=f'{label}-drive', role='drive', iq=0.1*x)
    observed = replace(target, record_id=f'{label}-output', role='observed_pa_output', iq=y,
        corresponding_drive_id=drive.record_id, units='receiver-arbitrary', reference_plane='receiver-plane',
        source_path=f'generated:{label}:y')
    return target, observed, drive


def fit_args(**changes):
    args = dict(manifest_id='synthetic-fixed', basis='calibration', pilot=(12, 44), allowed_lags=(-5, 5),
                min_samples=8, min_abs_gain=1e-8, min_correlation=0.999, ambiguity_tolerance=1e-12)
    args.update(changes)
    return args


def fit(rows, **changes):
    return fit_calibration(rows[0], rows[1], **fit_args(**changes))


def metric(pair):
    return nmse(pair.target, pair.observed, pair.drive, comparison=ComparisonSpec(
        pair.target.record_id, pair.drive.record_id, pair.observed.record_id,
        (pair.target.valid_start, pair.target.valid_stop)))


@pytest.mark.parametrize('lag', [-4, 0, 3])
@pytest.mark.parametrize('gain', [1.7*np.exp(0.4j), 0.7-0.4j])
def test_known_delay_gain_phase_crop_metrics_and_raw_preservation(tmp_path, lag, gain):
    rows = records(lag=lag, gain=gain)
    before = [(r.iq.tobytes(), asdict(r) | {'iq': None}) for r in rows]
    manifest = fit(rows)
    assert manifest.lag_samples == lag
    assert manifest.forward_gain == pytest.approx(gain, abs=1e-14)
    save_manifest(manifest, tmp_path / 'manifest.json')
    restored = load_manifest(tmp_path / 'manifest.json')
    assert restored == manifest
    pair = apply(restored, *rows, output_id_prefix='aligned')
    a, b = max(0, -lag), min(64, 64-lag)
    np.testing.assert_array_equal(pair.target.iq, rows[0].iq[a:b])
    np.testing.assert_allclose(pair.observed.iq, rows[0].iq[a:b], atol=1e-14)
    np.testing.assert_array_equal(pair.drive.iq, rows[2].iq[a:b])
    assert pair.audit['reference_interval'] == [a, b]
    assert pair.audit['observation_interval'] == [a+lag, b+lag]
    assert pair.target.iq.size == pair.observed.iq.size == pair.drive.iq.size == 64-abs(lag)
    assert pair.observed.valid_start == 0 and pair.observed.valid_stop == b-a
    assert pair.observed.delay_samples == lag
    assert pair.observed.phase_rad == pytest.approx(np.angle(1/gain))
    assert pair.observed.applied_gain == pytest.approx(abs(1/gain))
    assert pair.observed.units == pair.target.units
    assert pair.observed.reference_plane == pair.target.reference_plane
    assert pair.observed.corresponding_drive_id == pair.drive.record_id
    assert pair.observed.normalization_history[:-1] == rows[1].normalization_history
    score = metric(pair)
    assert score['status'] == 'evaluated' and score['gain_fit'] is False
    assert score['nmse_db'] < -280
    for row, (iq, metadata) in zip(rows, before):
        assert row.iq.tobytes() == iq
        assert (asdict(row) | {'iq': None}) == metadata
        assert not np.shares_memory(row.iq, pair.observed.iq)
    json.dumps(pair.audit, allow_nan=False)


@pytest.mark.parametrize('basis', ['calibration', 'train'])
def test_fixed_manifest_statistics_invariant_to_test_targets(tmp_path, basis):
    calibration = records()
    plan = fit(calibration, basis=basis)
    before = asdict(plan)
    test = records(seed=29, label='test')
    aligned = apply(plan, *test, output_id_prefix='test-aligned')
    changed = (replace(test[0], iq=20*test[0].iq), test[1], test[2])
    altered = apply(plan, *changed, output_id_prefix='test-altered')
    np.testing.assert_array_equal(aligned.observed.iq, altered.observed.iq)
    assert metric(altered)['nmse_db'] > -1
    assert asdict(plan) == before
    save_manifest(plan, tmp_path / 'frozen.json')
    assert load_manifest(tmp_path / 'frozen.json') == plan
    # Calibration outside the pilot must not enter lag/gain statistics either.
    x, y, d = calibration
    xx, yy = x.iq.copy(), y.iq.copy()
    xx[:7], xx[50:] = 300, -200
    yy[:7], yy[50:] = -700, 500
    assert fit((replace(x, iq=xx), replace(y, iq=yy), d), basis=basis) == plan


@pytest.mark.parametrize('basis', ['validation', 'test', 'common_pilot', 'none'])
def test_test_partition_fitting_forbidden(basis):
    with pytest.raises(ValueError, match='forbidden'):
        fit(records(), basis=basis)


@pytest.mark.parametrize('kind', ['constant', 'tone', 'repeated', 'peak-tie'])
def test_ambiguous_pilots_rejected(kind):
    x, y, d = records(lag=0)
    if kind == 'constant':
        iq = np.ones(64, complex)
    elif kind == 'tone':
        iq = np.exp(0.3j*np.arange(64))
    elif kind == 'repeated':
        iq = np.tile(np.array([1+1j, 2-1j, -1-2j, 3+1j]), 16)
    else:
        # Two identical copies of an otherwise aperiodic explicit pilot.
        iq = x.iq.copy()
        yy = y.iq.copy()
        yy[8:16] = yy[24:32] = iq[8:16]
        with pytest.raises(AmbiguousAlignment, match='peak tie'):
            fit((x, replace(y, iq=yy), d), pilot=(8, 16), allowed_lags=(0, 16))
        return
    with pytest.raises(AmbiguousAlignment, match='Ambiguous'):
        fit((replace(x, iq=iq), replace(y, iq=2*iq), d))


@pytest.mark.parametrize('failure', ['rate', 'length', 'nan', 'zero-reference', 'zero-observed',
                                    'short', 'context', 'outside-range', 'near-zero-gain', 'fractional-lag'])
def test_invalid_fit_inputs(failure):
    rows = list(records())
    options = {}
    if failure == 'rate':
        rows[1] = replace(rows[1], sample_rate_hz=2e6)
    elif failure == 'length':
        rows[1] = replace(rows[1], iq=rows[1].iq[:-1], valid_stop=63)
    elif failure == 'nan':
        rows[1].iq.setflags(write=True)
        rows[1].iq[20] = np.nan
    elif failure == 'zero-reference':
        rows[0] = replace(rows[0], iq=np.zeros(64, complex))
    elif failure == 'zero-observed':
        rows[1] = replace(rows[1], iq=np.zeros(64, complex))
    elif failure == 'short':
        options['pilot'] = (12, 16)
    elif failure == 'context':
        options['pilot'] = (0, 32)
    elif failure == 'outside-range':
        rows = records(lag=8)
    elif failure == 'near-zero-gain':
        rows = records(gain=1e-12+0j)
    else:
        options['allowed_lags'] = (-2.5, 3)
    with pytest.raises(ValueError):
        fit(rows, **options)


def test_valid_interval_intersection_excludes_all_real_edges():
    plan = fit(records())
    x, y, d = records(seed=15, label='validation')
    rows = (replace(x, valid_start=5, valid_stop=59), replace(y, valid_start=12, valid_stop=60),
            replace(d, valid_start=8, valid_stop=57))
    pair = apply(plan, *rows, output_id_prefix='crop')
    assert pair.audit['reference_interval'] == [9, 57]
    assert pair.audit['observation_interval'] == [12, 60]
    assert pair.audit['excluded_observation'] == [[0, 12], [60, 64]]
    assert pair.observed.iq.size == 48
    assert metric(pair)['nmse_db'] < -280


@pytest.mark.parametrize('failure', ['rate', 'length', 'units', 'plane', 'drive-id', 'short', 'double-apply', 'nan'])
def test_apply_contract_rejections(failure):
    plan = fit(records())
    rows = list(records(seed=19, label='test'))
    if failure == 'rate':
        rows = [replace(r, sample_rate_hz=2e6) for r in rows]
    elif failure == 'length':
        rows = [replace(r, iq=r.iq[:-1], valid_stop=63) for r in rows]
    elif failure == 'units':
        rows[1] = replace(rows[1], units='wrong')
    elif failure == 'plane':
        rows[1] = replace(rows[1], reference_plane='wrong')
    elif failure == 'drive-id':
        rows[1] = replace(rows[1], corresponding_drive_id='wrong')
    elif failure == 'short':
        rows[1] = replace(rows[1], valid_start=60)
    elif failure == 'double-apply':
        pair = apply(plan, *rows, output_id_prefix='first')
        rows = [pair.target, pair.observed, pair.drive]
    else:
        rows[1].iq.setflags(write=True)
        rows[1].iq[1] = np.nan
    with pytest.raises(ValueError):
        apply(plan, *rows, output_id_prefix='bad')
