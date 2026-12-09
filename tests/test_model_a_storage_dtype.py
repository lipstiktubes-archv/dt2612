"""Regression: supported complex64 input must produce a reloadable canonical state.

This is a small dtype/activation/layer contract test, not a model-performance grid.
"""
from dataclasses import replace
import json
import numpy as np
import pytest
from model_a import ModelConfig, ReferencePair, fit, apply
from model_a_smoke import synthetic_dataset
from model_a_storage import save_state, load_state


@pytest.mark.parametrize('iq_dtype',[np.complex64,np.complex128],ids=['complex64','complex128'])
@pytest.mark.parametrize('activation',['tanh','relu','rbf_projection'])
@pytest.mark.parametrize('layers',[(2,),(2,2)],ids=['one-layer','two-layers'])
def test_fitted_state_dtype_and_exact_archive_roundtrip(tmp_path,iq_dtype,activation,layers):
    pairs,split = synthetic_dataset(samples=24,sample_rate_hz=1e6,waveform_count=6,seed=8)
    pairs = tuple(ReferencePair(replace(p.target,iq=p.target.iq.astype(iq_dtype)),
        replace(p.reference_drive,iq=p.reference_drive.iq.astype(iq_dtype)),p.teacher_kind) for p in pairs)
    config = ModelConfig(hidden_nodes=layers,activation=activation)
    state = fit(pairs,config,split=split)
    before = apply(pairs[0].target,state)
    assert np.all(np.isfinite(before.iq))
    assert pairs[0].target.iq.dtype == np.dtype(iq_dtype)
    path = save_state(state,tmp_path/'fitted.npz')
    # Before the fix, complex64 fit/apply succeeds but this raises Unexpected stored dtype.
    restored = load_state(path)
    assert restored.config == state.config
    assert restored.labels == state.labels
    assert restored.training_record_ids == state.training_record_ids
    for original,loaded in zip((state.feature_rms,state.column_rms,*state.weights,*state.biases),
                               (restored.feature_rms,restored.column_rms,*restored.weights,*restored.biases),strict=True):
        assert original.dtype == loaded.dtype == np.dtype('float64')
        assert not original.flags.writeable and not loaded.flags.writeable
        np.testing.assert_array_equal(original,loaded)
    assert state.coefficients.dtype == restored.coefficients.dtype == np.dtype('complex128')
    np.testing.assert_array_equal(state.coefficients,restored.coefficients)
    after = apply(pairs[0].target,restored)
    assert before.iq.dtype == after.iq.dtype == np.dtype('complex128')
    np.testing.assert_array_equal(before.sample_indices,after.sample_indices)
    # Exact same-input/same-environment roundtrip contract, not just approximate NMSE.
    np.testing.assert_array_equal(before.iq,after.iq)
    with np.load(path,allow_pickle=False) as archive:
        manifest = json.loads(str(archive['manifest'].item()))
        assert manifest['dtype'] == 'float64/complex128'
        assert archive['feature_rms'].dtype == np.dtype('float64')
    # Canonical widening preserves the existing native-precision training statistic.
    train = sorted((p for p in pairs if p.target.record_id in split['train']),key=lambda p:p.target.record_id)
    features = np.vstack([np.column_stack([np.abs(p.target.iq[np.arange(3,24)-k])**config.envelope_power
        for k in range(config.feature_taps)]) for p in train])
    expected = np.sqrt(np.mean(features**2,axis=0)).astype(np.float64)
    np.testing.assert_array_equal(state.feature_rms,expected)
