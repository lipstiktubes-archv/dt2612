from dataclasses import replace
import numpy as np
import pytest
from data_contract import grouped_split
from model_a import ModelConfig, ReferencePair, fit, basis, apply, solve_joint, reference_nmse
from model_a_smoke import synthetic_dataset


@pytest.fixture
def dataset():
    return synthetic_dataset(samples=72,sample_rate_hz=1e6,waveform_count=6,seed=10)


def test_reproducibility_and_exact_frozen_basis_reuse(dataset):
    pairs,split = dataset
    cfg = ModelConfig()
    a,b = fit(pairs,cfg,split=split),fit(pairs,cfg,split=split)
    np.testing.assert_array_equal(a.coefficients,b.coefficients)
    np.testing.assert_array_equal(a.feature_rms,b.feature_rms)
    np.testing.assert_array_equal(a.column_rms,b.column_rms)
    assert a.labels == b.labels
    p = next(p for p in pairs if p.target.record_id in split['test'])
    before = p.target.iq.copy()
    ba = basis(p.target,a)
    out = apply(p.target,a)
    np.testing.assert_array_equal(out.iq,ba.matrix@a.coefficients)
    np.testing.assert_array_equal(p.target.iq,before)
    assert out.units == p.reference_drive.units and out.reference_plane == p.reference_drive.reference_plane
    assert a.diagnostics['gmp_columns'] and a.diagnostics['neural_columns']
    assert 'one augmented complex system' in a.diagnostics['joint_solver']
    assert reference_nmse(out,p)['metric'] == 'drive_reference_reproduction_not_PA_output'
    with pytest.raises(ValueError): a.weights[0][0,0] = 0


@pytest.mark.parametrize('activation',['tanh','relu','rbf_projection'])
@pytest.mark.parametrize('layers',[(8,),(8,8)])
def test_phase_rotation_equivariance(dataset,activation,layers):
    pairs,split = dataset
    state = fit(pairs,ModelConfig(activation=activation,hidden_nodes=layers),split=split)
    p = pairs[0]
    rotation = np.exp(.73j)
    rotated = replace(p.target,iq=p.target.iq*rotation)
    np.testing.assert_allclose(basis(rotated,state).matrix,basis(p.target,state).matrix*rotation,rtol=1e-11,atol=1e-12)
    np.testing.assert_allclose(apply(rotated,state).iq,apply(p.target,state).iq*rotation,rtol=1e-10,atol=1e-11)


def test_no_test_or_validation_normalization_leakage(dataset):
    pairs,split = dataset
    cfg = ModelConfig()
    a = fit(pairs,cfg,split=split)
    changed = [p if p.target.record_id in split['train'] else ReferencePair(
        replace(p.target,iq=p.target.iq*100),replace(p.reference_drive,iq=p.reference_drive.iq*500),p.teacher_kind) for p in pairs]
    b = fit(changed,cfg,split=split)
    np.testing.assert_array_equal(a.feature_rms,b.feature_rms)
    np.testing.assert_array_equal(a.column_rms,b.column_rms)
    np.testing.assert_array_equal(a.coefficients,b.coefficients)
    assert set(a.training_record_ids) == set(split['train'])


def test_ilc_trajectory_transitive_split():
    pairs,_ = synthetic_dataset(samples=16,sample_rate_hz=1e6,waveform_count=5,seed=3)
    records = [r for p in pairs for r in (p.target,p.reference_drive)]
    # Distinct waveforms/captures, but two ILC trajectory bundles must stay whole.
    records = [replace(r,ilc_trajectory_id='same-entire-ilc-trajectory') if r.waveform_id in ('synthetic-A-w0','synthetic-A-w1') else r for r in records]
    split = grouped_split(records,seed=9)
    owner = {record_id:k for k in ('train','validation','test') for record_id in split[k]}
    assert len({owner[r.record_id] for r in records if r.ilc_trajectory_id == 'same-entire-ilc-trajectory'}) == 1
    assert split['independent_groups'] == 4


def test_leaking_or_mismatched_manifest_rejected(dataset):
    pairs,split = dataset
    broken = {k:list(v) if isinstance(v,list) else v for k,v in split.items()}
    train_id, test_id = broken['train'][0],broken['test'][0]
    broken['train'][0],broken['test'][0] = test_id,train_id
    with pytest.raises(ValueError): fit(pairs,ModelConfig(),split=broken)
    overlapping = dict(split,train=split['train']+split['test'][:1])
    with pytest.raises(ValueError): fit(pairs,ModelConfig(),split=overlapping)
    with pytest.raises(ValueError): fit(pairs,ModelConfig(),split=dict(split,status='unevaluated'))
    p = pairs[0]
    with pytest.raises(ValueError): ReferencePair(p.target,p.reference_drive,'recorded_ilc_drive')
    with pytest.raises(ValueError): ReferencePair(p.target,replace(p.reference_drive,role='observed_pa_output',corresponding_drive_id='old'),'synthetic_teacher')


def test_memory_and_no_circular_history(dataset):
    pairs,split = dataset
    state = fit(pairs,ModelConfig(output_taps=9),split=split)
    b = basis(pairs[0].target,state)
    assert b.sample_indices[0] == 8
    assert b.sample_indices[-1] == len(pairs[0].target.iq)-1
    shifted = replace(pairs[0].target,valid_start=5)
    assert basis(shifted,state).sample_indices[0] == 13
    with pytest.raises(ValueError): basis(replace(pairs[0].target,valid_stop=5),state)
    p = pairs[0]
    with pytest.raises(ValueError): reference_nmse(apply(p.target,state),pairs[1])
    with pytest.raises(ValueError): basis(replace(p.target,sample_rate_hz=2e6),state)


def test_joint_solver_singular_zero_duplicates_and_ridge():
    rng = np.random.default_rng(1)
    v,w = rng.normal(size=(2,50))+1j*rng.normal(size=(2,50))
    a = np.column_stack((v,2j*v,np.zeros(50),w,v+w))
    target = v+2*w
    coeff,scales,active,diag = solve_joint(a,target,ridge=0)
    np.testing.assert_allclose(a@coeff,target,atol=1e-12)
    assert diag['zero_columns'] == [2] and diag['proportional_duplicates'][0]['column'] == 1
    assert diag['scaled_retained']['numerical_rank'] == 2
    assert np.isinf(diag['scaled_retained']['design_condition'])
    assert np.isinf(diag['raw']['gram_condition'])
    coeff,scales,active,diag = solve_joint(a,target,ridge=.03)
    z = a[:,active]/scales[list(active)]
    c = coeff[list(active)]*scales[list(active)]
    gradient = z.conj().T@(z@c-target)/len(target) + .03*c
    np.testing.assert_allclose(gradient,0,atol=1e-13)
    with pytest.raises(ValueError): solve_joint(np.zeros((5,2)),np.ones(5,dtype=complex),ridge=0)
    with pytest.raises(ValueError): solve_joint(a,target[:-1],ridge=0)


def test_gmp_linear_units_and_duplicate_basis(dataset):
    pairs,split = dataset
    pairs = [ReferencePair(p.target,replace(p.reference_drive,iq=3j*p.target.iq,valid_start=0),p.teacher_kind) for p in pairs]
    state = fit(pairs,ModelConfig(gmp_memory=1,gmp_powers=(0,0),cross_lags=(),hidden_nodes=(),ridge=0),split=split)
    out = apply(pairs[0].target,state)
    np.testing.assert_allclose(out.iq,3j*pairs[0].target.iq,atol=1e-14)
    assert len(state.active_columns) == 1
    assert state.diagnostics['proportional_duplicates']


def test_actual_joint_basis_teacher_recovery(dataset):
    pairs,split = dataset
    cfg = ModelConfig(gmp_memory=2,gmp_powers=(0,2),hidden_nodes=(4,),ridge=0)
    template = fit(pairs,cfg,split=split)
    coeff = np.random.default_rng(7).normal(size=len(template.labels))*.1
    new_pairs = []
    for p in pairs:
        b = basis(p.target,template)
        teacher = np.zeros_like(p.reference_drive.iq)
        teacher[b.sample_indices] = b.matrix@coeff
        new_pairs.append(ReferencePair(p.target,replace(p.reference_drive,iq=teacher,valid_start=int(b.sample_indices[0])),p.teacher_kind))
    state = fit(new_pairs,cfg,split=split)
    np.testing.assert_array_equal(template.feature_rms,state.feature_rms)
    for p in new_pairs:
        out = apply(p.target,state)
        np.testing.assert_allclose(out.iq,p.reference_drive.iq[out.sample_indices],rtol=1e-8,atol=1e-10)


@pytest.mark.parametrize('nodes',[8,16,32,64])
@pytest.mark.parametrize('layers',[1,2])
@pytest.mark.parametrize('taps',[3,5,9])
def test_requested_grid_configurable(nodes,layers,taps):
    config = ModelConfig(hidden_nodes=(nodes,)*layers,output_taps=taps)
    assert config.memory_guard >= taps-1


@pytest.mark.parametrize('kwargs',[dict(hidden_nodes=(8,8,8)),dict(seed=-1),dict(output_taps=0),dict(ridge=-1),dict(activation='adam'),dict(cross_lags=(-1,))])
def test_bad_config(kwargs):
    with pytest.raises(ValueError): ModelConfig(**kwargs)
