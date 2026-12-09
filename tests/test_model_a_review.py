"""Focused checks from the ELM mathematical review; no hardware or full grid."""
from dataclasses import replace
import json
import numpy as np
import pytest
from model_a import ModelConfig, ReferencePair, fit, basis, apply, solve_joint, _hidden_layers
from model_a_storage import save_state, load_state
from model_a_smoke import synthetic_dataset


@pytest.fixture(scope='module')
def dataset():
    return synthetic_dataset(samples=48,sample_rate_hz=1e6,waveform_count=6,seed=8)


@pytest.mark.parametrize('layers',[(8,),(8,8)])
@pytest.mark.parametrize('signal',['zero','tone','complex'])
@pytest.mark.parametrize('theta',[0,np.pi/2,np.pi,np.pi/7,.617])
def test_constant_phase_each_hidden_basis_and_output(dataset,layers,signal,theta):
    pairs,split = dataset
    state = fit(pairs,ModelConfig(hidden_nodes=layers),split=split)
    t = pairs[0].target
    x = np.zeros(48,dtype=complex) if signal == 'zero' else (.1*np.exp(2j*np.pi*np.arange(48)/12) if signal == 'tone' else t.iq)
    t = replace(t,iq=x)
    r = np.exp(1j*theta)
    rotated = replace(t,iq=x*r)
    b,br = basis(t,state),basis(rotated,state)
    hs = _hidden_layers(t.iq,b.sample_indices,state.config,state.feature_rms,state.weights,state.biases)
    hrs = _hidden_layers(rotated.iq,br.sample_indices,state.config,state.feature_rms,state.weights,state.biases)
    for h,hr in zip(hs,hrs): np.testing.assert_allclose(hr,h,rtol=1e-10,atol=1e-12)
    np.testing.assert_allclose(br.matrix,b.matrix*r,rtol=1e-10,atol=1e-12)
    np.testing.assert_allclose(apply(rotated,state).iq,apply(t,state).iq*r,rtol=1e-10,atol=1e-12)
    if signal == 'zero':
        np.testing.assert_array_equal(apply(t,state).iq,0)
        assert not any(label[0] == 'constant_intercept' for label in b.labels)
    if theta == np.pi/7:
        # Negative control: an unconditional complex output intercept breaks equivariance.
        assert np.linalg.norm((apply(rotated,state).iq+.2j)-(apply(t,state).iq+.2j)*r) > 1e-3


def test_power_features_future_causality_impulse_and_record_reset(dataset):
    pairs,split = dataset
    state = fit(pairs,ModelConfig(),split=split)
    assert state.config.envelope_power == 2
    assert all(np.all((-1 <= b)&(b <= 1)) for b in state.biases)
    training = [p for p in pairs if p.target.record_id in split['train']]
    features = np.vstack([np.column_stack([np.abs(p.target.iq[np.arange(3,48)-k])**2 for k in range(3)]) for p in sorted(training,key=lambda p:p.target.record_id)])
    np.testing.assert_allclose(state.feature_rms,np.sqrt(np.mean(features**2,axis=0)))
    target = pairs[0].target
    changed = target.iq.copy()
    changed[24:] *= 3j
    a,b = apply(target,state),apply(replace(target,iq=changed),state)
    np.testing.assert_array_equal(a.iq[a.sample_indices<24],b.iq[b.sample_indices<24])
    impulse = np.zeros(48,dtype=complex); impulse[10] = 1
    ib = basis(replace(target,iq=impulse),state)
    for m in range(3):
        col = ib.labels.index(('gmp_aligned',m,0))
        assert ib.matrix[np.flatnonzero(ib.sample_indices == 10+m)[0],col] == 1
        assert np.count_nonzero(ib.matrix[:,col]) == 1
    apply(pairs[1].target,state)
    np.testing.assert_array_equal(apply(target,state).iq,a.iq)
    assert ib.sample_indices[0] == state.config.memory_guard


def test_target_changes_never_train_hidden_and_archive_reload(dataset,tmp_path):
    pairs,split = dataset
    cfg = ModelConfig(hidden_nodes=(8,8))
    a = fit(pairs,cfg,split=split)
    other = [ReferencePair(p.target,replace(p.reference_drive,iq=2j*p.reference_drive.iq),p.teacher_kind) for p in pairs]
    b = fit(other,cfg,split=split)
    for x,y in zip((*a.weights,*a.biases),(*b.weights,*b.biases)):
        np.testing.assert_array_equal(x,y)
    np.testing.assert_array_equal(basis(pairs[0].target,a).matrix,basis(pairs[0].target,b).matrix)
    path = save_state(a,tmp_path/'model.npz')
    restored = load_state(path)
    assert restored.config == a.config and restored.labels == a.labels
    for x,y in zip((*a.weights,*a.biases),(*restored.weights,*restored.biases)):
        np.testing.assert_array_equal(x,y)
        assert not y.flags.writeable
    np.testing.assert_array_equal(apply(pairs[0].target,a).iq,apply(pairs[0].target,restored).iq)
    with np.load(path,allow_pickle=False) as archive:
        arrays = {k:archive[k].copy() for k in archive.files}
        manifest = json.loads(str(archive['manifest'].item()))
        assert manifest['rng'].startswith('numpy.default_rng/PCG64')
        assert len(manifest['array_sha256']['weight_1']) == 64
    arrays['weight_1'][0,0] += .01
    np.savez(tmp_path/'corrupt.npz',**arrays)
    with pytest.raises(ValueError,match='integrity'): load_state(tmp_path/'corrupt.npz')


def test_identical_ridge_penalty_coordinate_transform_and_different_raw_identity():
    rng = np.random.default_rng(42)
    a = (rng.normal(size=(90,5))+1j*rng.normal(size=(90,5)))*np.array([.03,.2,1,3,7])
    d = rng.normal(size=90)+1j*rng.normal(size=90)
    lam = .17
    coeff,scales,_,_ = solve_joint(a,d,ridge=lam)
    # scaled penalty lambda||beta||² equals raw penalty lambda||S*c||².
    raw_augmented = np.vstack((a/np.sqrt(len(a)),np.sqrt(lam)*np.diag(scales)))
    rhs = np.r_[d/np.sqrt(len(a)),np.zeros(a.shape[1],dtype=complex)]
    same,_,_,_ = np.linalg.lstsq(raw_augmented,rhs,rcond=1e-12)
    np.testing.assert_allclose(a@coeff,a@same,rtol=1e-11,atol=1e-12)
    raw_identity,_,_,_ = np.linalg.lstsq(np.vstack((a/np.sqrt(len(a)),np.sqrt(lam)*np.eye(5))),rhs,rcond=1e-12)
    assert np.linalg.norm(a@coeff-a@raw_identity) > 1e-3
    # Conversely raw identity becomes S^-1 in normalized coordinates.
    z = a/scales
    beta,_,_,_ = np.linalg.lstsq(np.vstack((z/np.sqrt(len(a)),np.sqrt(lam)*np.diag(1/scales))),rhs,rcond=1e-12)
    np.testing.assert_allclose(z@beta,a@raw_identity,rtol=1e-11,atol=1e-12)


def test_full_rank_qr_svd_prediction_agreement():
    rng = np.random.default_rng(2)
    a = rng.normal(size=(40,4))+1j*rng.normal(size=(40,4))
    true = rng.normal(size=4)+1j*rng.normal(size=4)
    y = a@true
    svd,_,_,_ = solve_joint(a,y,ridge=0)
    q,r = np.linalg.qr(a,mode='reduced')
    qr = np.linalg.solve(r,q.conj().T@y)
    np.testing.assert_allclose(a@svd,a@qr,atol=1e-12)
