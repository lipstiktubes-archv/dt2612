"""ii only: small trainable residual NN, not Model A/PA/ILC."""
from dataclasses import replace
import numpy as np
import pytest
from data_contract import IQRecord
from dpd_common import DigitalLimits
from model_a import ModelConfig, ReferencePair, apply as apply_gmp, basis as basis_gmp
from residual import (ResidualConfig, fit, basis, apply, initialize, loss_grad,
                      adam_step, save_state, load_state)


def dataset(samples=48):
    pairs, split = [], dict(status='partitioned_not_scored')
    for i, part in enumerate(('train_front','train_residual','validation','test')):
        rng = np.random.default_rng(10+i)
        x = .15*(rng.normal(size=samples)+1j*rng.normal(size=samples))
        t = 0.8*x + .025*(np.tanh(3*x.real)+1j*np.tanh(2*x.imag))
        target = IQRecord(record_id=f'{part}-x', role='target', iq=x, provenance='mock',
            waveform_id=part, capture_group_id=part, operating_point_id='synthetic-only',
            sample_rate_hz=1e6, units='target-arbitrary', reference_plane='target-plane',
            valid_start=0, valid_stop=samples, alignment_rule_id='identity-v1', alignment_basis='none',
            delay_samples=0, phase_rad=0, applied_gain=1, target_linear_gain=1,
            normalization_history=('synthetic source',), source_path=f'generated:{part}:x',
            source_format='complex128', trigger_or_time='synthetic')
        teacher = replace(target, record_id=f'{part}-t', role='drive', iq=t,
            units='drive-arbitrary', reference_plane='drive-plane', source_path=f'generated:{part}:t')
        pairs.append(ReferencePair(target,teacher,'synthetic_teacher'))
        split[part] = [target.record_id,teacher.record_id]
    return pairs,split


def config(**changes):
    return ResidualConfig(gmp=ModelConfig(gmp_memory=2,gmp_powers=(0,2),cross_lags=(),
        hidden_nodes=(),feature_taps=1,output_taps=1), hidden_width=5, history_taps=2,
        epochs=8, patience=4, seed=31, learning_rate=.01, **changes)


LIMITS = DigitalLimits(peak=3,rms=2)


def fitted():
    pairs,split = dataset()
    return pairs,split,fit(pairs,config(),split=split,limits=LIMITS)


def test_gradient_known_answer_and_finite_difference():
    params = initialize(2,3,seed=5)
    x = np.array([[.2,-.4],[.7,.1]])
    y = np.array([[.1,.2],[-.2,.3]])
    # Zero-output initialization gives exact complex MSE and output-bias gradient.
    loss, grad = loss_grad(params,x,y)
    assert loss == pytest.approx(np.mean(np.sum(y*y,axis=1)))
    np.testing.assert_allclose(grad['b2'],-2*y.mean(axis=0))
    assert np.count_nonzero(grad['w1']) == 0
    params['w2'][:] = np.array([[.1,.2],[-.2,.3],[.4,-.1]])
    loss, grad = loss_grad(params,x,y)
    for key,value in params.items():
        for index in np.ndindex(value.shape):
            original = value[index]
            value[index] = original+1e-6
            hi = loss_grad(params,x,y)[0]
            value[index] = original-1e-6
            lo = loss_grad(params,x,y)[0]
            value[index] = original
            assert grad[key][index] == pytest.approx((hi-lo)/2e-6,abs=1e-9)


def test_adam_first_update_known_answer_and_nonfinite():
    params = initialize(2,3,seed=1)
    grads = {k:np.full_like(v,.5) for k,v in params.items()}
    updated,m,v = adam_step(params,grads,None,None,step=1,learning_rate=.01)
    for k in params:
        np.testing.assert_allclose(updated[k],params[k]-.01*.5/(.5+1e-8),atol=1e-15)
        assert np.all(np.isfinite(updated[k]))
    grads['w1'][0,0] = np.nan
    with pytest.raises(ValueError):
        adam_step(params,grads,None,None,step=1,learning_rate=.01)


def test_hidden_weights_are_trainable_and_invalid_gradients_rejected():
    params = initialize(2,3,seed=5)
    original = {k:v.copy() for k,v in params.items()}
    x,y = np.array([[.2,-.4],[.7,.1]]),np.array([[.1,.2],[-.2,.3]])
    m,v = None,None
    for step in (1,2):
        _,grad = loss_grad(params,x,y)
        params,m,v = adam_step(params,grad,m,v,step=step,learning_rate=.01)
    assert all(np.any(params[k]!=original[k]) for k in params)
    with pytest.raises(ValueError): loss_grad(params,x,np.ones((2,3)))
    with pytest.raises(ValueError): loss_grad(params,np.array([[np.inf,0]]),np.zeros((1,2)))
    grad['w1'] = grad['w1'][:1]
    with pytest.raises(ValueError): adam_step(params,grad,m,v,step=3,learning_rate=.01)


def test_fit_seed_front_frozen_apply_without_teacher_and_roundtrip(tmp_path):
    pairs,split,state = fitted()
    again = fit(pairs,config(),split=split,limits=LIMITS)
    for key in state.parameters:
        np.testing.assert_array_equal(state.parameters[key],again.parameters[key])
    np.testing.assert_array_equal(state.front.coefficients,again.front.coefficients)
    assert state.front.training_record_ids == tuple(split['train_front'])
    assert state.audit['gmp_frozen'] is True
    assert state.audit['selected_epoch'] <= state.config.epochs
    assert state.audit['test_used_for_selection'] is False
    p = pairs[-1]
    before = p.target.iq.tobytes()
    b = basis(p.target,state)
    out = apply(p.target,state)
    off = apply(p.target,state,residual_enabled=False)
    np.testing.assert_array_equal(off.iq,b.u0)
    np.testing.assert_allclose(out.iq,b.u0+out.delta,atol=0)
    direct = apply_gmp(p.target,state.front)
    np.testing.assert_array_equal(b.u0,direct.iq[b.sample_indices-direct.sample_indices[0]])
    np.testing.assert_array_equal(b.front_matrix,basis_gmp(p.target,state.front).matrix[b.sample_indices-direct.sample_indices[0]])
    assert p.target.iq.tobytes() == before
    path = save_state(state,tmp_path/'state.npz')
    with np.load(path,allow_pickle=False) as archive:
        assert all(not archive[k].dtype.hasobject for k in archive.files)
    loaded = load_state(path)
    np.testing.assert_array_equal(apply(p.target,loaded).iq,out.iq)
    assert loaded.audit == state.audit
    assert loaded.limits == state.limits
    assert (out.units,out.reference_plane)==(p.reference_drive.units,p.reference_drive.reference_plane)
    assert out.safety['peak_digital'] <= LIMITS.peak
    with pytest.raises(ValueError): state.parameters['w1'][0,0] = 0


def test_residual_teacher_cannot_refit_front_and_corrupt_state_rejected(tmp_path):
    pairs,split,state = fitted()
    p = pairs[1]
    pairs[1] = ReferencePair(p.target,replace(p.reference_drive,iq=.8*p.reference_drive.iq),'synthetic_teacher')
    changed = fit(pairs,config(),split=split,limits=LIMITS)
    np.testing.assert_array_equal(changed.front.coefficients,state.front.coefficients)
    np.testing.assert_array_equal(changed.front.column_rms,state.front.column_rms)
    path = save_state(state,tmp_path/'state.npz')
    with np.load(path,allow_pickle=False) as archive:
        arrays = {key:archive[key].copy() for key in archive.files}
    arrays['w1'][0,0] += .1
    np.savez(path,**arrays)
    with pytest.raises(ValueError,match='integrity'): load_state(path)


@pytest.mark.parametrize('group',['waveform_id','capture_group_id','ilc_trajectory_id'])
@pytest.mark.parametrize('destination',[1,2,3])
def test_cross_partition_group_leakage_rejected(group,destination):
    pairs,split = dataset()
    pairs[0] = ReferencePair(replace(pairs[0].target,**{group:'shared'}),
        replace(pairs[0].reference_drive,**{group:'shared'}),'synthetic_teacher')
    p = pairs[destination]
    pairs[destination] = ReferencePair(replace(p.target,**{group:'shared'}),
        replace(p.reference_drive,**{group:'shared'}),'synthetic_teacher')
    with pytest.raises(ValueError,match='leakage'):
        fit(pairs,config(),split=split,limits=LIMITS)


def test_stats_fit_only_and_test_never_selects():
    pairs,split,state = fitted()
    p = pairs[-1]
    pairs[-1] = ReferencePair(replace(p.target,iq=100*p.target.iq),
        replace(p.reference_drive,iq=500*p.reference_drive.iq),'synthetic_teacher')
    second = fit(pairs,config(),split=split,limits=LIMITS)
    for key in state.parameters:
        np.testing.assert_array_equal(state.parameters[key],second.parameters[key])
    np.testing.assert_array_equal(state.feature_mean,second.feature_mean)
    np.testing.assert_array_equal(state.feature_rms,second.feature_rms)
    assert state.residual_rms == second.residual_rms
    assert state.audit['selected_epoch'] == second.audit['selected_epoch']
    # Validation changes may select another epoch but MUST NOT change fit statistics/front.
    pairs,split = dataset()
    p = pairs[2]
    pairs[2] = ReferencePair(replace(p.target,iq=.4*p.target.iq),
        replace(p.reference_drive,iq=.2*p.reference_drive.iq),'synthetic_teacher')
    third = fit(pairs,config(),split=split,limits=LIMITS)
    np.testing.assert_array_equal(state.feature_mean,third.feature_mean)
    np.testing.assert_array_equal(state.feature_rms,third.feature_rms)
    np.testing.assert_array_equal(state.front.coefficients,third.front.coefficients)
    assert state.residual_rms == third.residual_rms


@pytest.mark.parametrize('inputs',['x','x_u0'])
def test_memory_and_teacher_valid_intersection(inputs):
    pairs,split = dataset()
    p = pairs[1]
    pairs[1] = ReferencePair(replace(p.target,valid_start=5,valid_stop=43),
        replace(p.reference_drive,valid_start=9,valid_stop=39),'synthetic_teacher')
    state = fit(pairs,config(inputs=inputs),split=split,limits=LIMITS)
    assert state.audit['rows']['train_residual'][p.target.record_id] == [9,39]
    target = replace(pairs[-1].target,valid_start=4,valid_stop=40)
    out = apply(target,state)
    guard = state.front.config.memory_guard + (state.config.history_taps-1 if inputs=='x_u0' else 0)
    guard = max(guard,state.config.history_taps-1)
    assert out.sample_indices[0] == 4+guard and out.sample_indices[-1] == 39
    with pytest.raises(ValueError):
        apply(replace(target,valid_stop=5),state)


@pytest.mark.parametrize('failure',['overlap','missing','pair-cross','nan','overflow','contract','kind'])
def test_invalid_fit(failure):
    pairs,split = dataset()
    if failure=='overlap': split['test'] += split['train_front']
    elif failure=='missing': split['validation'] = []
    elif failure=='pair-cross':
        split['train_front'][1],split['test'][1] = split['test'][1],split['train_front'][1]
    elif failure in ('nan','overflow'):
        pairs[1].target.iq.setflags(write=True)
        pairs[1].target.iq[8] = np.nan if failure=='nan' else 1e200+1e200j
    elif failure=='contract':
        p = pairs[1]
        pairs[1] = ReferencePair(replace(p.target,sample_rate_hz=2e6),
            replace(p.reference_drive,sample_rate_hz=2e6),'synthetic_teacher')
    else:
        p=pairs[0]
        pairs[0]=ReferencePair(replace(p.target,provenance='measured'),
            replace(p.reference_drive,provenance='measured'),'recorded_reference_drive')
    with pytest.raises(ValueError): fit(pairs,config(),split=split,limits=LIMITS)


def test_safety_rejects_without_scaling_and_raw_unchanged():
    pairs,split,state = fitted()
    target = pairs[-1].target
    limited = replace(state,limits=DigitalLimits(peak=1e-5,rms=1e-5))
    before = target.iq.tobytes()
    for enabled in (False,True):
        with pytest.raises(ValueError,match='limit'):
            apply(target,limited,residual_enabled=enabled)
    assert target.iq.tobytes()==before
    with pytest.raises(ValueError): fit(pairs,config(),split=split,limits=DigitalLimits())
    with pytest.raises(ValueError): apply(replace(target,role='drive'),state)
    with pytest.raises(ValueError): apply(replace(target,units='wrong'),state)
    with pytest.raises(ValueError): apply(replace(target,target_linear_gain=2),state)
    target.iq.setflags(write=True)
    target.iq[5] = np.nan
    with pytest.raises(ValueError): apply(target,state)


@pytest.mark.parametrize('changes',[dict(inputs='teacher'),dict(history_taps=0),dict(hidden_width=0),
    dict(optimizer='sgd'),dict(learning_rate=np.nan),dict(epochs=0),dict(seed=-1),
    dict(gmp=ModelConfig()),dict(min_delta=-1)])
def test_bad_config(changes):
    with pytest.raises(ValueError): ResidualConfig(**changes)
