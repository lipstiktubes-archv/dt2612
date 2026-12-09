"""Independent phase-wrapper targets; never run the existing full suite."""
from dataclasses import replace
import json

import numpy as np
import pytest

from data_contract import IQRecord
from dpd_common import DigitalLimits
from model_a import ModelConfig, ReferencePair
import residual
from phase_residual import (PhaseResidualConfig, fit, apply, basis, save_state, load_state)


LIMITS = DigitalLimits(peak=3, rms=2)


def dataset(samples=48):
    pairs, split = [], dict(status='partitioned_not_scored')
    for i, part in enumerate(residual.PARTITIONS):
        rng = np.random.default_rng(10+i)
        x = .15*(rng.normal(size=samples)+1j*rng.normal(size=samples))
        t = .8*x+.025*(np.tanh(3*x.real)+1j*np.tanh(2*x.imag))
        record = IQRecord(record_id=f'{part}-x', role='target', iq=x, provenance='mock',
            waveform_id=part, capture_group_id=part, operating_point_id='synthetic-only',
            sample_rate_hz=1e6, units='target-arbitrary', reference_plane='target-plane',
            valid_start=0, valid_stop=samples, alignment_rule_id='identity-v1', alignment_basis='none',
            delay_samples=0, phase_rad=0, applied_gain=1, target_linear_gain=1,
            normalization_history=('synthetic raw',), source_path=f'generated:{part}:x',
            source_format='complex128', trigger_or_time='synthetic')
        teacher = replace(record, record_id=f'{part}-t', role='drive', iq=t,
            units='drive-arbitrary', reference_plane='drive-plane')
        pairs.append(ReferencePair(record, teacher, 'synthetic_teacher'))
        split[part] = [record.record_id, teacher.record_id]
    return pairs, split


def config(mode='off', **changes):
    nn = residual.ResidualConfig(gmp=ModelConfig(gmp_memory=2, gmp_powers=(0, 2),
        cross_lags=(1,), hidden_nodes=(), feature_taps=1, output_taps=1),
        history_taps=2, hidden_width=5, seed=31, epochs=8, patience=4)
    return PhaseResidualConfig(residual=nn, phase_mode=mode, zero_response_assumed=True, **changes)


@pytest.fixture(scope='module')
def fitted():
    pairs, split = dataset()
    return pairs, split, {m:fit(pairs, config(m), split=split, limits=LIMITS) for m in ('off','on')}


def test_small_off_exact_existing_residual(fitted):
    pairs, split, states = fitted
    original = residual.fit(pairs, config().residual, split=split, limits=LIMITS)
    state = states['off']
    for key in residual.PARAMETERS:
        np.testing.assert_array_equal(state.nn.parameters[key], original.parameters[key])
    for name in ('feature_mean','feature_rms','residual_rms'):
        np.testing.assert_array_equal(getattr(state.nn,name), getattr(original,name))
    assert state.nn.audit['selected_epoch'] == original.audit['selected_epoch']
    assert state.nn.audit['trace'] == original.audit['trace']
    np.testing.assert_array_equal(apply(pairs[-1].target, state).iq,
                                  residual.apply(pairs[-1].target, original).iq)


def test_small_on_full_dependency_history_and_raw_bypass(fitted):
    pairs, _, states = fitted
    target = pairs[-1].target
    before = target.iq.tobytes()
    state = states['on']
    b = basis(target, state)
    assert b.context.history.shape[1] == state.config.residual.memory_guard+1
    expected = target.iq[b.sample_indices[:, None]-np.arange(b.context.history.shape[1])]
    np.testing.assert_allclose(abs(b.context.history), abs(expected), atol=1e-14)
    np.testing.assert_allclose(apply(target,state).iq, b.u0+apply(target,state).delta, atol=0)
    np.testing.assert_array_equal(apply(target,state,residual_enabled=False).iq, b.u0)
    assert target.iq.tobytes() == before
    np.testing.assert_array_equal(states['off'].nn.front.coefficients, state.nn.front.coefficients)


@pytest.mark.parametrize('dtype,tol', [(np.complex64, 3e-7), (np.complex128, 3e-14)])
@pytest.mark.parametrize('theta', [.31, -1.7, np.pi, -np.pi])
def test_same_fitted_on_state_stable_rotation(fitted, dtype, tol, theta):
    pairs, _, states = fitted
    x = pairs[-1].target.iq.astype(dtype)
    target = replace(pairs[-1].target, iq=x)
    phase = dtype(np.exp(1j*theta))
    a, b = apply(target,states['on']), apply(replace(target,iq=(x*phase).astype(dtype)),states['on'])
    np.testing.assert_allclose(b.iq, a.iq*phase, atol=tol, rtol=tol)
    np.testing.assert_array_equal(a.sample_indices,b.sample_indices)


def test_origin_bias_and_current_zero_memory_nonzero(fitted):
    pairs, _, states = fitted
    state = states['on']
    target = pairs[-1].target
    zero = replace(target, iq=np.zeros_like(target.iq))
    params = dict(state.nn.parameters)
    params['b2'] = np.array([.4,-.3])
    biased = replace(state,nn=replace(state.nn,parameters=params))
    np.testing.assert_array_equal(apply(zero,biased).iq, 0)
    x = np.zeros_like(target.iq)
    x[10] = .2j
    delayed = replace(target,iq=x)
    b = basis(delayed,state)
    n = np.flatnonzero(b.sample_indices == 11)[0]
    assert b.context.active_mask[n] and b.context.anchor_index[n] == 1
    assert abs(apply(delayed,biased).delta[n]) > 0
    unassumed = fit(pairs, replace(config('on'),zero_response_assumed=False),split=fitted[1],limits=LIMITS)
    with pytest.raises(ValueError,match='Invalid ON'):
        apply(zero,unassumed)


def test_mode_lock_and_nonpickle_roundtrip(fitted,tmp_path):
    pairs, _, states = fitted
    for mode,state in states.items():
        path = save_state(state,tmp_path/f'{mode}.npz')
        loaded = load_state(path,expected_phase_mode=mode)
        np.testing.assert_array_equal(apply(pairs[-1].target,loaded).iq,apply(pairs[-1].target,state).iq)
        assert loaded.manifest == state.manifest
        for archive in (path,path.with_suffix('.nn.npz'),path.with_suffix('.nn.front.npz')):
            with np.load(archive,allow_pickle=False) as arrays:
                assert not any(arrays[k].dtype.hasobject for k in arrays.files)
        other = 'on' if mode=='off' else 'off'
        with pytest.raises(ValueError,match='mode'):
            apply(pairs[-1].target,state,phase_mode=other)
        with pytest.raises(ValueError,match='mode'):
            load_state(path,expected_phase_mode=other)
        with pytest.raises(ValueError,match='contract'):
            apply(pairs[-1].target,replace(state,config=replace(state.config,phase_mode=other)))
        with np.load(path.with_suffix('.nn.npz'),allow_pickle=False) as arrays:
            corrupted = {k:arrays[k].copy() for k in arrays.files}
        corrupted['b2'][0] += .1
        np.savez(path.with_suffix('.nn.npz'),**corrupted)
        with pytest.raises(ValueError,match='integrity'):
            load_state(path)


def test_fit_only_statistics_test_teacher_and_frozen_front(fitted):
    pairs, split, states = fitted
    pairs = list(pairs)
    p = pairs[-1]
    pairs[-1] = ReferencePair(replace(p.target,iq=100*p.target.iq),
        replace(p.reference_drive,iq=100*p.reference_drive.iq),'synthetic_teacher')
    changed = fit(pairs,config('on'),split=split,limits=LIMITS)
    state = states['on']
    for key in residual.PARAMETERS:
        np.testing.assert_array_equal(changed.nn.parameters[key],state.nn.parameters[key])
    np.testing.assert_array_equal(changed.nn.feature_mean,state.nn.feature_mean)
    assert changed.nn.audit['trace'] == state.nn.audit['trace']
    pairs, split = dataset()
    p = pairs[2]
    pairs[2] = ReferencePair(replace(p.target,iq=.4*p.target.iq),
        replace(p.reference_drive,iq=.2*p.reference_drive.iq),'synthetic_teacher')
    changed = fit(pairs,config('on'),split=split,limits=LIMITS)
    for name in ('feature_mean','feature_rms','residual_rms'):
        np.testing.assert_array_equal(getattr(changed.nn,name),getattr(state.nn,name))
    np.testing.assert_array_equal(changed.nn.front.coefficients,state.nn.front.coefficients)
    # Changing the residual teacher cannot refit the front or change raw input anchor.
    pairs, split = dataset()
    p = pairs[1]
    pairs[1] = ReferencePair(p.target,replace(p.reference_drive,iq=.9*p.reference_drive.iq),'synthetic_teacher')
    changed = fit(pairs,config('on'),split=split,limits=LIMITS)
    np.testing.assert_array_equal(changed.nn.front.coefficients,state.nn.front.coefficients)
    np.testing.assert_array_equal(basis(p.target,changed).context.q,basis(p.target,state).context.q)


def test_failclosed_limits_contract_and_group_leakage(fitted):
    pairs, split, states = fitted
    state = states['on']
    target = pairs[-1].target
    before = target.iq.tobytes()
    limited = replace(state,nn=replace(state.nn,limits=DigitalLimits(peak=1e-8,rms=1e-8)))
    for enabled in (False,True):
        with pytest.raises(ValueError,match='limit'):
            apply(target,limited,residual_enabled=enabled)
    assert target.iq.tobytes()==before
    for bad in [replace(target,units='wrong'),replace(target,target_linear_gain=2),
                replace(target,valid_start=target.valid_stop-1)]:
        with pytest.raises(ValueError):
            apply(bad,state)
    with pytest.raises(ValueError):
        replace(target,iq=target.iq*complex(np.nan))
    pairs, split = dataset()
    p = pairs[-1]
    pairs[-1] = ReferencePair(replace(p.target,waveform_id=pairs[0].target.waveform_id),
        replace(p.reference_drive,waveform_id=pairs[0].target.waveform_id),'synthetic_teacher')
    with pytest.raises(ValueError,match='leakage'):
        fit(pairs,config('on'),split=split,limits=LIMITS)


def test_teacher_free_signature_and_lowenergy(fitted):
    import inspect
    assert 'teacher' not in inspect.signature(apply).parameters
    assert PhaseResidualConfig().phase_mode == 'off'
    pairs, split, _ = fitted
    state = fit(pairs,config('on',tau=1.),split=split,limits=LIMITS)
    b = basis(pairs[-1].target,state)
    assert np.all(b.context.lowenergy) and np.all(b.context.active_mask)
    assert np.any(b.context.q != 1)
    json.dumps(state.manifest,allow_nan=False)


def test_frozen_apply_stats_checkpoint_and_teacher_mask_causality(fitted):
    import phase_residual as module
    from phase_normalize import encode_target, restore_phase
    pairs, _, states = fitted
    state = states['on']
    snapshot = [a.tobytes() for a in (state.nn.feature_mean,state.nn.feature_rms,
        state.nn.front.coefficients,*state.nn.parameters.values())]
    p = pairs[-1]
    raw = module._raw_basis(p.target,state.nn.front,state.config)
    cropped_teacher = replace(p.reference_drive,valid_start=10,valid_stop=40,iq=.4*p.reference_drive.iq)
    cropped = module._raw_basis(p.target,state.nn.front,state.config,cropped_teacher)
    offsets = cropped.sample_indices-raw.sample_indices[0]
    np.testing.assert_array_equal(cropped.context.q,raw.context.q[offsets])
    np.testing.assert_array_equal(cropped.context.related,raw.context.related[offsets])
    # Label is formed in raw coordinates, restored once, then raw u0 is added.
    s = encode_target(p.reference_drive.iq[raw.sample_indices],raw.u0,raw.context)
    np.testing.assert_allclose(raw.u0+restore_phase(s,raw.context),p.reference_drive.iq[raw.sample_indices],atol=3e-14)
    apply(p.target,state)
    after = [a.tobytes() for a in (state.nn.feature_mean,state.nn.feature_rms,
        state.nn.front.coefficients,*state.nn.parameters.values())]
    assert snapshot==after
    trace = state.nn.audit['trace']
    best_loss,best_epoch = trace[0]['validation_loss'],0
    for row in trace[1:]:
        if row['validation_loss'] < best_loss-state.config.residual.min_delta:
            best_loss,best_epoch = row['validation_loss'],row['epoch']
    assert best_epoch==state.nn.audit['selected_epoch']


def test_extra_front_dependency_and_boundaries_for_x_only(fitted):
    pairs, _, states = fitted
    base = config('on')
    cfg = replace(base,residual=replace(base.residual,inputs='x',history_taps=1))
    import phase_residual as module
    target = replace(pairs[-1].target,valid_start=4,valid_stop=40)
    raw = module._raw_basis(target,states['on'].nn.front,cfg)
    assert raw.sample_indices[0] == 4+cfg.residual.gmp.memory_guard
    assert raw.context.history.shape[1] == cfg.residual.gmp.memory_guard+1
    x = np.zeros_like(target.iq)
    x[10] = .2j
    raw = module._raw_basis(replace(target,iq=x),states['on'].nn.front,cfg)
    index = np.flatnonzero(raw.sample_indices==11)[0]
    assert raw.context.anchor_index[index] == 1 and raw.context.active_mask[index]


@pytest.mark.parametrize('kwargs', [dict(phase_mode='maybe'),dict(tau=-1),
    dict(zero_response_assumed=1),dict(residual='not a config')])
def test_invalid_phase_config(kwargs):
    with pytest.raises(ValueError):
        PhaseResidualConfig(**kwargs)
