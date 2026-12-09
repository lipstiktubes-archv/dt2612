"""Targeted helper contracts only; no model training or existing-suite execution."""
import json
from dataclasses import replace

import numpy as np
import pytest

from data_contract import IQRecord
from phase_normalize import (PhaseNormalizeConfig, normalize_phase,
                             restore_phase, record_history, encode_target, pack_iq, unpack_iq)


CFG = PhaseNormalizeConfig(enabled=True, amplitude_units='digital_arbitrary')
ATOL = 3e-14


def test_small_target_current_zero_and_past_anchor():
    x = np.array([[0j, 2j, 1+0j]])
    result = normalize_phase(x, config=CFG, u0=np.array([3j]), label=np.array([-4j]))
    np.testing.assert_allclose(result.q, [1j], atol=ATOL)
    np.testing.assert_allclose(result.history, [[0, 2, -1j]], atol=ATOL)
    np.testing.assert_allclose(result.u0, [3], atol=ATOL)
    np.testing.assert_allclose(result.label, [-4], atol=ATOL)
    np.testing.assert_array_equal(result.anchor_index, [1])
    np.testing.assert_allclose(restore_phase(result.label, result), [-4j], atol=ATOL)


@pytest.mark.parametrize('theta', [0., .2, -1.7, np.pi, -np.pi, np.pi-1e-12, -np.pi+1e-12, 8.3])
def test_invariance_equivariance_amplitude_relative_phase_roundtrip(theta):
    x = np.array([[.2+.3j, 2-1j, -.4j], [3j, 1+1j, -.2+.1j]])
    u = np.array([[2j, -1j], [3+2j, 1j]])
    y = np.array([-.3j, .7+.2j])
    p = np.exp(1j*theta)
    a = normalize_phase(x, config=CFG, u0=u, label=y)
    b = normalize_phase(x*p, config=CFG, u0=u*p, label=y*p)
    np.testing.assert_allclose(a.history, b.history, atol=ATOL, rtol=ATOL)
    np.testing.assert_allclose(a.u0, b.u0, atol=ATOL, rtol=ATOL)
    np.testing.assert_allclose(a.label, b.label, atol=ATOL, rtol=ATOL)
    np.testing.assert_allclose(abs(a.history), abs(x), atol=ATOL)
    np.testing.assert_allclose(a.history[:, 1:]*a.history[:, :1].conj(),
                               x[:, 1:]*x[:, :1].conj(), atol=ATOL)
    np.testing.assert_allclose(restore_phase(a.history, a), x, atol=ATOL)
    prediction = np.array([1+.1j, -.4j])
    np.testing.assert_allclose(restore_phase(prediction, b),
                               restore_phase(prediction, a)*p, atol=ATOL)


def test_off_exact_identity_copies_including_zero_and_mask():
    x = np.array([[0j, 0j], [1j, -2+1j]], dtype=np.complex64)
    y = np.array([3j, -1j], dtype=np.complex64)
    a = normalize_phase(x, config=replace(CFG, enabled=False), u0=y, label=y,
                        valid_mask=np.array([False, True]))
    for original, output in [(x, a.history), (y, a.u0), (y, a.label),
                              (y, restore_phase(y, a))]:
        np.testing.assert_array_equal(original, output)
        assert original.dtype == output.dtype
        assert not np.shares_memory(original, output)
    assert np.all(a.q == 1)
    np.testing.assert_array_equal(a.active_mask, [False, True])
    np.testing.assert_array_equal(a.valid_mask, [False, True])


def test_zero_nearzero_threshold_and_no_epsilon_amplitude_shrink():
    x = np.array([[0j, 0j], [1e-20j, 0], [1e-6j, 0], [1.01e-6j, 0]])
    a = normalize_phase(x, config=replace(CFG, zero_threshold=1e-6, zero_response_assumed=True))
    np.testing.assert_array_equal(a.active_mask, [False, True, True, True])
    np.testing.assert_array_equal(a.lowenergy, [True, True, True, False])
    np.testing.assert_array_equal(a.anchor_index, [-1, 0, 0, 0])
    np.testing.assert_array_equal(a.q, [1, 1j, 1j, 1j])
    np.testing.assert_allclose(abs(a.history), abs(x), atol=0, rtol=1e-15)
    np.testing.assert_array_equal(restore_phase(np.ones(4, complex), a), [0, 1j, 1j, 1j])
    tiny = normalize_phase(x[1:2], config=CFG)
    assert tiny.active_mask[0]
    np.testing.assert_array_equal(tiny.q, [1j])
    np.testing.assert_allclose(tiny.history, [[1e-20, 0]], atol=0, rtol=1e-15)


def test_deterministic_ties_and_switch_limit():
    x = np.array([[1j, -1, 0], [1j, -1-1e-15, 0], [1j, -1-1e-10, 0]])
    a = normalize_phase(x, config=CFG)
    np.testing.assert_array_equal(a.anchor_index, [0, 1, 1])
    # Exact ties use the first flattened tap; near ties are NOT tolerance-merged.
    # Rotated near ties are measured separately, not asserted globally invariant.
    assert abs(a.q[0]-a.q[1]) > 1


def test_stable_phasor_extreme_scales_and_per_row_rotation():
    x = np.array([[1e-310+1e-310j, 0j], [1e300+1e300j, 0j]])
    a = normalize_phase(x, config=CFG)
    assert np.all(a.active_mask)
    np.testing.assert_allclose(abs(a.q), 1, atol=ATOL)
    np.testing.assert_allclose(abs(a.history), abs(x), atol=0, rtol=2e-13)
    np.testing.assert_allclose(restore_phase(a.history, a), x, atol=0, rtol=2e-13)
    regular = np.array([[1j, 2+1j], [3j, 1j]])
    phases = np.exp(1j*np.array([.5, -2.]))
    b = normalize_phase(regular, config=CFG)
    c = normalize_phase(regular*phases[:, None], config=CFG)
    np.testing.assert_allclose(b.history, c.history, atol=ATOL)


def test_teacher_independent_anchor_and_no_mutation():
    x = np.array([[1j, 3j], [2+1j, 1j]])
    u = np.array([100+1j, -100j])
    y = np.array([1000j, -1e5+0j])
    saved = [v.copy() for v in (x, u, y)]
    a = normalize_phase(x, config=CFG, u0=u, label=y)
    b = normalize_phase(x, config=CFG, u0=-u*1j, label=-y*1j)
    np.testing.assert_array_equal(a.q, b.q)
    np.testing.assert_array_equal(a.anchor_index, b.anchor_index)
    np.testing.assert_array_equal(a.history, b.history)
    for original, before in zip((x, u, y), saved):
        np.testing.assert_array_equal(original, before)
    assert not np.shares_memory(x, a.history)
    audit = a.audit()
    assert json.loads(json.dumps(audit, allow_nan=False)) == audit
    assert audit['config']['amplitude_units'] == 'digital_arbitrary'
    assert audit['lowenergy_policy'] == 'diagnostic_only; retain nonzero anchor phase'


@pytest.mark.parametrize('x', [np.ones(3, complex), np.ones((2, 0), complex),
                               np.ones((1, 2)), np.array([[np.nan+1j]]),
                               np.array([[complex(1, np.inf)]])])
def test_bad_history_shape_type_finiteness(x):
    with pytest.raises(ValueError):
        normalize_phase(x, config=CFG)


@pytest.mark.parametrize('kwargs', [dict(label=np.ones(3, complex)),
    dict(u0=np.ones(2)), dict(label=np.array([np.nan+1j, 1j])),
    dict(valid_mask=np.array([1, 0])), dict(valid_mask=np.array([True]))])
def test_bad_companions_and_masks(kwargs):
    with pytest.raises(ValueError):
        normalize_phase(np.ones((2, 2), complex), config=CFG, **kwargs)


@pytest.mark.parametrize('kwargs', [dict(enabled=1), dict(zero_threshold=-1),
    dict(zero_threshold=float('nan')), dict(zero_response_assumed=1),
    dict(amplitude_units=''), dict(zero_threshold=True)])
def test_bad_config(kwargs):
    with pytest.raises(ValueError):
        replace(CFG, **kwargs)


def test_restore_shape_nan_and_valid_mask():
    a = normalize_phase(np.array([[1j, 0], [2j, 0]]), config=CFG,
                        valid_mask=np.array([True, False]))
    np.testing.assert_array_equal(a.active_mask, [True, False])
    assert a.invalid_reason[1] == 'invalid_history_or_dependency_support'
    with pytest.raises(ValueError, match='Invalid ON context'):
        restore_phase(np.ones((2, 3), complex), a)
    for bad in [np.ones(3, complex), np.ones(2), np.array([np.nan+1j, 1j])]:
        with pytest.raises(ValueError):
            restore_phase(bad, a)


def make_record():
    return IQRecord(record_id='phase-test', role='target', iq=np.arange(12, dtype=float)+1j,
        provenance='mock', waveform_id='w', capture_group_id='c', operating_point_id='op',
        sample_rate_hz=1e6, units='digital_arbitrary', reference_plane='synthetic',
        valid_start=2, valid_stop=11, alignment_rule_id='identity-v1', alignment_basis='none',
        delay_samples=0, phase_rad=0, applied_gain=1, target_linear_gain=1,
        normalization_history=(), source_path='synthetic:phase-test', source_format='complex128',
        trigger_or_time='synthetic')


def test_memory_valid_interval_mask_holes_no_wrap_no_raw_change():
    record = make_record()
    before = record.iq.copy()
    mask = np.ones(12, bool)
    mask[6] = False
    batch = record_history(record, taps=3, sample_mask=mask)
    np.testing.assert_array_equal(batch.sample_indices, [4, 5, 9, 10])
    np.testing.assert_array_equal(batch.history,
        record.iq[batch.sample_indices[:, None]-np.arange(3)])
    normalized = normalize_phase(batch.history, config=CFG)
    np.testing.assert_allclose(restore_phase(normalized.history, normalized), batch.history, atol=ATOL)
    np.testing.assert_array_equal(record.iq, before)
    assert not record.iq.flags.writeable
    assert not np.shares_memory(record.iq, batch.history)
    empty = record_history(record, taps=10)
    assert empty.history.shape == (0, 10)
    assert normalize_phase(empty.history, config=CFG).audit()['rows'] == 0
    for taps in [0, True, 1.5]:
        with pytest.raises(ValueError):
            record_history(record, taps=taps)
    for bad in [np.ones(11, bool), np.ones(12)]:
        with pytest.raises(ValueError):
            record_history(record, taps=2, sample_mask=bad)


@pytest.mark.parametrize('dtype', [np.complex64, np.complex128])
def test_multichannel_dtype_residual_sum_and_all_context_rotation(dtype):
    tol = 2e-6 if dtype == np.complex64 else ATOL
    x = np.array([[[0j, 2j], [3j, 1j]], [[1j, .2j], [0j, -1j]]], dtype=dtype)
    u0 = np.array([[.2+.4j], [.3-.2j]], dtype=dtype)
    teacher = np.array([[.9+.3j], [-.1+.7j]], dtype=dtype)
    related = np.array([[1j, 2+1j], [-3j, .2j]], dtype=dtype)
    state = np.array([[2+.3j], [1j]], dtype=dtype)
    a = normalize_phase(x, config=CFG, u0=u0, related=related, state=state)
    np.testing.assert_array_equal(a.anchor_index, [2, 0])
    encoded = encode_target(teacher, u0, a)
    np.testing.assert_allclose(u0+restore_phase(encoded, a), teacher, atol=tol, rtol=tol)
    assert a.history.dtype == a.q.dtype == a.u0.dtype == a.related.dtype == a.state.dtype == dtype
    assert encoded.dtype == restore_phase(encoded, a).dtype == dtype
    for raw, rotated in [(x, a.history), (u0, a.u0), (related, a.related), (state, a.state)]:
        np.testing.assert_allclose(rotated, raw*a.q.conj().reshape((-1,)+(1,)*(raw.ndim-1)), atol=tol)
        np.testing.assert_array_equal(unpack_iq(pack_iq(raw)), raw)
        assert pack_iq(raw).dtype == (np.float32 if dtype == np.complex64 else np.float64)
    off = normalize_phase(x, config=replace(CFG, enabled=False), u0=u0, related=related, state=state)
    for raw, copied in [(x, off.history), (u0, off.u0), (related, off.related), (state, off.state)]:
        assert raw.tobytes() == copied.tobytes()
    np.testing.assert_array_equal(encode_target(teacher, u0, off), teacher-u0)
    # Wrong dtype, target shape or undeclared bypass cannot silently broadcast.
    with pytest.raises(ValueError):
        normalize_phase(x, config=CFG, u0=u0.astype(np.complex128 if dtype == np.complex64 else np.complex64))
    with pytest.raises(ValueError):
        encode_target(teacher[:, 0], u0, a)
    with pytest.raises(ValueError):
        encode_target(teacher, u0+dtype(1j), a)


@pytest.mark.parametrize('dtype', [np.complex64, np.complex128])
def test_origin_requires_zero_context_and_explicit_zero_response(dtype):
    x = np.zeros((2, 2, 3), dtype=dtype)
    zeros = np.zeros((2, 1), dtype=dtype)
    teacher = np.ones((2, 1), dtype=dtype)*dtype(7j)
    config = replace(CFG, zero_response_assumed=True)
    a = normalize_phase(x, config=config, u0=zeros, state=zeros, related=zeros, label=teacher)
    assert np.all(a.valid_mask) and np.all(a.allzero)
    np.testing.assert_array_equal(a.anchor_index, [-1, -1])
    np.testing.assert_array_equal(restore_phase(teacher, a), zeros)
    b = normalize_phase(x, config=CFG, u0=zeros)
    assert not np.any(b.valid_mask)
    assert b.invalid_reason == ('zero_response_not_assumed',)*2
    for context in ['u0', 'related', 'state']:
        bad = normalize_phase(x, config=config, **{context: teacher})
        assert not np.any(bad.valid_mask)
        assert bad.invalid_reason == ('zero_history_with_nonzero_related_context',)*2
        assert np.all(bad.q == 1) and np.all(bad.anchor_index == -1)
        assert np.all(np.isnan(bad.anchor_mag))
        json.dumps(bad.audit(), allow_nan=False)
        with pytest.raises(ValueError, match='Invalid ON context'):
            restore_phase(teacher, bad)


@pytest.mark.parametrize('dtype,small,large,rtol', [
    (np.complex64, 1e-40, 1e30, 2e-5), (np.complex128, 1e-310, 1e300, 2e-13)])
def test_two_dtype_extreme_amplitudes_lowenergy_is_only_diagnostic(dtype, small, large, rtol):
    x = np.array([[small+small*1j, 0j], [large+large*1j, 0j]], dtype=dtype)
    a = normalize_phase(x, config=replace(CFG, zero_threshold=1e-6))
    assert np.all(a.valid_mask) and np.all(a.active_mask)
    np.testing.assert_array_equal(a.lowenergy, [True, False])
    np.testing.assert_allclose(abs(a.history), abs(x), atol=0, rtol=rtol)
    np.testing.assert_allclose(restore_phase(a.history, a), x, atol=0, rtol=rtol)
    # Representational limits are explicit errors/invalidity, never clipping.
    limit = np.finfo(np.float32 if dtype == np.complex64 else np.float64).max
    huge = np.array([[complex(limit, limit)]], dtype=dtype)
    if dtype == np.complex64:
        with pytest.raises(ValueError, match='Nonfinite'):
            normalize_phase(huge, config=CFG)
    else:
        b = normalize_phase(huge, config=CFG)
        assert b.invalid_reason == ('anchor_magnitude_not_representable',)


def test_equivariant_state_and_teacher_independent_origin_classification():
    x = np.array([[1j, 2j]])
    state = np.array([[3+1j]])
    a = normalize_phase(x, config=CFG, state=state)
    p = np.exp(.7j)
    b = normalize_phase(x*p, config=CFG, state=state*p)
    np.testing.assert_allclose(a.state, b.state, atol=ATOL)
    z = np.zeros((1, 2), complex)
    config = replace(CFG, zero_response_assumed=True)
    a = normalize_phase(z, config=config, label=np.array([0j]))
    b = normalize_phase(z, config=config, label=np.array([1e9j]))
    np.testing.assert_array_equal(a.valid_mask, b.valid_mask)
    np.testing.assert_array_equal(a.q, b.q)


@pytest.mark.parametrize('bad', [np.ones((2, 2), np.float16), np.ones((2, 3)),
                                np.array([[np.inf, 0.]])])
def test_bad_real_iq_packing_rejected(bad):
    with pytest.raises(ValueError):
        unpack_iq(bad)


@pytest.mark.parametrize('dtype', [np.complex64, np.complex128])
def test_threshold_boundaries_cross_channel_phase_and_switch_noise(dtype):
    tol = 2e-6 if dtype == np.complex64 else ATOL
    tau = .125  # exactly representable in both dtypes
    levels = np.array([tau/2, tau, tau*2])
    a = normalize_phase(np.array([[0j, m*1j] for m in levels], dtype=dtype),
        config=replace(CFG, zero_threshold=tau))
    np.testing.assert_array_equal(a.lowenergy, [True, True, False])
    assert np.all(a.active_mask) and np.all(a.q == dtype(1j))
    x = np.array([[[1j, .2+.1j], [3-1j, -.3j]]], dtype=dtype)
    b = normalize_phase(x, config=CFG)
    raw = x.reshape(1, -1)
    canonical = b.history.reshape(1, -1)
    np.testing.assert_allclose(canonical[:, :, None]*canonical[:, None, :].conj(),
        raw[:, :, None]*raw[:, None, :].conj(), atol=tol, rtol=tol)
    # Noise in just one competing tap crosses a true selection boundary.
    c = normalize_phase(np.array([[1, (1-.001)*1j], [1, (1+.001)*1j]], dtype=dtype), config=CFG)
    np.testing.assert_array_equal(c.anchor_index, [0, 1])
    restored_bias = restore_phase(np.ones(2, dtype=dtype), c)
    assert abs(restored_bias[0]-restored_bias[1]) > 1
