"""Offline PA forward tests; all generated IQ is explicitly synthetic."""
from dataclasses import replace
import json
from pathlib import Path
import numpy as np
import pytest
from pa_common import BinFormat, write_bin
from pa_surrogate_data import (diagnose_bin, read_source, register_pair, load_pair,
                               align_pair, freeze_split, extend_training, validate_split)
from pa_surrogate import (fit_forward, evaluate, save_model, load_model,
                          promotion_decision, promote, load_current)

FMT = dict(dtype='float64', endian='little', interleave='IQ', header_bytes=0,
           expected_samples=384, sample_rate_hz=1e6)
CONDITIONS = dict(center_frequency_hz=1e9, bandwidth_hz=1e5,
                  drive_setting='synthetic DAC coordinates', output_setting='synthetic RX',
                  temperature_c=25, instrument_chain='synthetic; no hardware')
ALIGN = dict(delay_samples=0., phase_rad=0., common_scale=1., basis='independent_calibration',
             evidence='synthetic generator identity clock', bandwidth=None)


def add_pair(root, k, *, trajectory=None, waveform=None, gain=1., conditions=None):
    rng = np.random.default_rng(k)
    u = .15 * (rng.normal(size=384) + 1j*rng.normal(size=384))
    y = gain * ((1.8+.3j)*u - (.7-.2j)*u*abs(u)**2)
    y[1:] += (.12+.08j)*u[:-1]
    folder = root / 'incoming'; folder.mkdir(exist_ok=True, parents=True)
    up, yp = folder / f'synthetic-u-{k}.bin', folder / f'synthetic-y-{k}.bin'
    write_bin(up, u, fmt=BinFormat('float64','little','IQ'))
    write_bin(yp, y, fmt=BinFormat('float64','little','IQ'))
    meta = dict(pair_id=f'synthetic-{k}', provenance='synthetic', waveform_id=waveform or f'w{k}',
                trajectory_id=trajectory or f't{k}', capture_group_id=f'capture{k}', frame_id='frame0',
                iteration=0, time_origin='synthetic sample 0', version='1',
                conditions=conditions or CONDITIONS, conditions_confirmed=True,
                input_units='digital', output_units='digital', input_plane='synthetic DAC',
                output_plane='synthetic RX', corresponding_drive_id=f'drive{k}', drive_id=f'drive{k}',
                input_role='actual_pa_input', output_role='observed_pa_output')
    return register_pair(root, up, yp, input_schema=FMT, output_schema=FMT,
                         metadata=meta, alignment=ALIGN)


def aligned(root, count=6, **kwargs):
    return [align_pair(load_pair(root, add_pair(root, k, **kwargs))) for k in range(count)]


def test_forward_lifecycle(tmp_path):
    pairs = aligned(tmp_path)
    split = freeze_split(pairs, memory=2, seed=13)
    old_hash = split['split_hash']
    model = fit_forward(pairs, split, orders=(1,3), memory=2, ridge=1e-10)
    scores = evaluate(model, pairs, split)
    assert max(v['nmse_db'] for v in scores['by_pair'].values()) < -100
    path = save_model(model, tmp_path/'model')
    restored = load_model(path)
    assert np.array_equal(model.predict(pairs[0]['u']), restored.predict(pairs[0]['u']), equal_nan=True)
    candidate_pairs = pairs + [align_pair(load_pair(tmp_path, add_pair(tmp_path, 99)))]
    extended = extend_training(split, pairs, candidate_pairs[-1:])
    assert extended['holdout'] == split['holdout'] and split['split_hash'] == old_hash
    candidate = fit_forward(candidate_pairs, extended, orders=(1,3), memory=2, ridge=1e-10)
    policy = dict(max_nmse_db=-60., max_regression_db=.5, require_independent=True,
                  normalization='raw_observed_output_power', allow_synthetic=True)
    decision = promotion_decision(candidate, model, candidate_pairs, extended, policy)
    assert decision['passed']
    bootstrap = promotion_decision(model, None, pairs, split, policy)
    promote(tmp_path/'registry', path, bootstrap, expected_current=None)
    assert load_current(tmp_path/'registry').version == model.version
    candidate_path = save_model(candidate, tmp_path/'candidate')
    promote(tmp_path/'registry', candidate_path, decision, expected_current=model.version)
    assert load_current(tmp_path/'registry').version == candidate.version
    assert load_model(path).version == model.version
    bad = replace(candidate, coefficients=candidate.coefficients*2)
    rejected = promotion_decision(bad, candidate, candidate_pairs, extended, policy)
    assert not rejected['passed']
    with pytest.raises(ValueError):
        promote(tmp_path/'registry', path, rejected, expected_current=candidate.version)
    assert load_current(tmp_path/'registry').version == candidate.version


def test_ambiguity_role_conditions_and_tamper(tmp_path):
    version = add_pair(tmp_path, 1)
    pair = load_pair(tmp_path, version)
    report = diagnose_bin(tmp_path/'incoming/synthetic-u-1.bin', header_bytes=0, sample_rate_hz=1e6)
    assert report['status'] == 'ambiguous_explicit_schema_required' and len(report['candidates']) > 1
    with pytest.raises(ValueError):
        read_source(tmp_path/'incoming/synthetic-u-1.bin', {})
    meta = dict(pair['metadata'], input_role='target')
    with pytest.raises(ValueError, match='role'):
        register_pair(tmp_path, tmp_path/'incoming/synthetic-u-1.bin', tmp_path/'incoming/synthetic-y-1.bin',
                      input_schema=FMT, output_schema=FMT, metadata=meta, alignment=ALIGN)
    processed = tmp_path / pair['processed']['path']
    processed.write_bytes(processed.read_bytes()+b'tamper')
    with pytest.raises(ValueError, match='hash'):
        load_pair(tmp_path, version)
    pairs = aligned(tmp_path/'other')
    pairs[-1]['metadata']['conditions'] = dict(CONDITIONS, temperature_c=35)
    split = freeze_split(pairs, memory=2, seed=1)
    with pytest.raises(ValueError, match='conditions'):
        fit_forward(pairs, split, orders=(1,3), memory=2, ridge=0.)


def test_trajectory_leakage_and_internal_embargo(tmp_path):
    pairs = aligned(tmp_path, trajectory='one-trajectory')
    split = freeze_split(pairs, memory=3, seed=1)
    assert split['evaluation_kind'] == 'internal_time_block_only'
    assert split['independent_groups'] == 1
    for p in pairs:
        a = split['train'][p['version']][1]
        b = split['holdout'][p['version']][0]
        assert b-a >= split['embargo']
    independent = aligned(tmp_path/'independent')
    split2 = freeze_split(independent, memory=2, seed=2)
    held = next(p for p in independent if p['version'] in split2['holdout'])
    new = align_pair(load_pair(tmp_path, add_pair(tmp_path, 88, waveform=held['metadata']['waveform_id'])))
    with pytest.raises(ValueError, match='holdout'):
        extend_training(split2, independent, [new])


def test_header_and_source_hash_preserved(tmp_path):
    source = tmp_path/'header.bin'
    z = np.arange(16) + 1j*np.arange(16)[::-1]
    write_bin(source, z, fmt=BinFormat('float32','big','planar_QI'))
    source.write_bytes(b'HEADER!!'+source.read_bytes())
    schema = dict(dtype='float32', endian='big', interleave='planar_QI', header_bytes=8,
                  expected_samples=16, sample_rate_hz=2e6)
    record = read_source(source, schema)
    assert np.array_equal(record.iq, z)
    assert record.metadata['header_bytes'] == 8
    with pytest.raises(ValueError):
        read_source(source, dict(schema, sample_rate_hz=None))


def test_fractional_frozen_alignment_preserves_gain(tmp_path):
    pair = load_pair(tmp_path, add_pair(tmp_path, 12))
    n = np.arange(384)
    u = np.exp(2j*np.pi*.07*n) + .3*np.exp(-2j*np.pi*.11*n)
    pair['u'], pair['y'] = u, (2+.4j)*(np.exp(2j*np.pi*.07*(n-.25)) + .3*np.exp(-2j*np.pi*.11*(n-.25)))
    pair['alignment'] = dict(ALIGN, delay_samples=.25, bandwidth=.2)
    result = align_pair(pair)
    assert np.max(abs(result['y']-(2+.4j)*result['u'])) < 2e-5
    assert result['alignment_audit']['context'] == 32
    assert result['alignment_audit']['gain_fitted'] is False


def test_wrong_drive_and_mutated_original_or_manifest(tmp_path):
    version = add_pair(tmp_path, 5)
    pair = load_pair(tmp_path, version)
    kwargs = dict(input_schema=FMT, output_schema=FMT, alignment=ALIGN)
    with pytest.raises(ValueError, match='actual drive'):
        register_pair(tmp_path, tmp_path/'incoming/synthetic-u-5.bin', tmp_path/'incoming/synthetic-y-5.bin',
                      metadata=dict(pair['metadata'], corresponding_drive_id='different-iteration-drive'), **kwargs)
    source = tmp_path / pair['sources'][0]['path']
    source.write_bytes(source.read_bytes()+b'tamper')
    with pytest.raises(ValueError, match='hash'):
        load_pair(tmp_path, version)
    other = tmp_path/'other'
    version2 = add_pair(other, 6)
    manifest = other/'signals/processed/pa-surrogate'/version2/'pair.json'
    value = json.loads(manifest.read_text()); value['metadata']['iteration'] = 99
    manifest.write_text(json.dumps(value))
    with pytest.raises(ValueError, match='hash'):
        load_pair(other, version2)


def test_holdout_mutation_cannot_change_training_or_evaluation(tmp_path):
    pairs = aligned(tmp_path)
    split = freeze_split(pairs, memory=2, seed=3)
    model = fit_forward(pairs, split, orders=(1,3), memory=2, ridge=1e-10)
    held = next(p for p in pairs if p['version'] in split['holdout'])
    held['y'] = held['y']*1.1
    with pytest.raises(ValueError, match='fingerprint'):
        fit_forward(pairs, split, orders=(1,3), memory=2, ridge=1e-10)
    modified = json.loads(json.dumps(split)); modified['holdout'][held['version']][0] += 1
    with pytest.raises(ValueError, match='split hash'):
        validate_split(modified,pairs)
    # Even a newly rehashed split cannot replace the model's original held-out IQ.
    refrozen = freeze_split(pairs, memory=2, seed=3)
    with pytest.raises(ValueError, match='model-bound holdout fingerprint'):
        evaluate(model,pairs,refrozen)


def test_single_pair_model_and_explicit_internal_policy(tmp_path):
    pairs = aligned(tmp_path, count=1)
    split = freeze_split(pairs, memory=2, seed=3)
    assert split['evaluation_kind'] == 'internal_time_block_only'
    model = fit_forward(pairs, split, orders=(1,3), memory=2, ridge=1e-10)
    policy = dict(max_nmse_db=-60., max_regression_db=.5, require_independent=True,
                  normalization='raw_observed_output_power', allow_synthetic=True)
    denied = promotion_decision(model, None, pairs, split, policy)
    assert not denied['passed'] and 'unavailable' in denied['reasons'][0]
    internal_policy = dict(policy, require_independent=False)
    assert promotion_decision(model, None, pairs, split, internal_policy)['passed']
    unconfirmed = replace(model, audit=dict(model.audit, conditions_confirmed=False))
    assert not promotion_decision(unconfirmed, None, pairs, split, internal_policy)['passed']
    assert not promotion_decision(model, None, pairs, split, dict(internal_policy, allow_synthetic=False))['passed']


def test_pointer_binding_tamper_and_windows_lock_closure(tmp_path, monkeypatch):
    pairs = aligned(tmp_path)
    split = freeze_split(pairs,memory=2,seed=3)
    model = fit_forward(pairs,split,orders=(1,3),memory=2,ridge=1e-10)
    path = save_model(model,tmp_path/'models')
    policy = dict(max_nmse_db=-60.,max_regression_db=.5,require_independent=True,
                  normalization='raw_observed_output_power',allow_synthetic=True)
    decision = promotion_decision(model,None,pairs,split,policy)
    registry = tmp_path/'registry'
    real_open,real_unlink = Path.open,Path.unlink
    lock_handles = []
    def tracking_open(path, *args, **kwargs):
        handle = real_open(path,*args,**kwargs)
        if path.name == 'writer.lock': lock_handles.append(handle)
        return handle
    def windows_unlink(path, *args, **kwargs):
        if path.name == 'writer.lock':
            assert lock_handles and all(handle.closed for handle in lock_handles)
        return real_unlink(path,*args,**kwargs)
    monkeypatch.setattr(Path,'open',tracking_open)
    monkeypatch.setattr(Path,'unlink',windows_unlink)
    promote(registry,path,decision,expected_current=None)
    with pytest.raises(ValueError,match='Current model changed'):
        promote(registry,path,decision,expected_current=None)
    assert not (registry/'writer.lock').exists()
    decision_file = next((registry/'decisions').glob('*.json'))
    decision_file.write_bytes(decision_file.read_bytes()+b'tamper')
    with pytest.raises(ValueError,match='hash'):
        load_current(registry)


def test_wv_subset_and_unsupported_or_nonfinite_sources(tmp_path):
    from pa_waveform_io import Waveform, write_wv
    z = (.1*np.exp(2j*np.pi*.07*np.arange(128))).astype(complex)
    wv = tmp_path/'SYNTHETIC-known.wv'
    write_wv(Waveform(z,2e6),wv,level_offs=(8.13,0.),rounding='nearest_ties_even')
    record = read_source(wv,{})
    assert record.sample_rate_hz == 2e6 and record.metadata['level_offs_applied'] is False
    with pytest.raises(ValueError,match='CLOCK'):
        read_source(wv,{'sample_rate_hz':1e6})
    raw = wv.read_bytes(); wv.write_bytes(raw.replace(b'SMU-WV,0',b'SMU-WV,1',1))
    with pytest.raises(ValueError,match='Only SMU-WV,0'):
        read_source(wv,{})
    bin_path = tmp_path/'bad.bin'
    values = np.ones(384,dtype=complex); values[10] = np.nan+1j
    bin_path.write_bytes(np.column_stack((values.real,values.imag)).astype('<f8').tobytes())
    with pytest.raises(ValueError,match='nonfinite'):
        read_source(bin_path,FMT)


def test_local_declaration_template_and_notebook_structure(tmp_path):
    import nbformat
    from pa_surrogate_fixture import synthetic_sources
    from pa_surrogate_data import validate_alignment
    root = Path(__file__).resolve().parents[1]
    template = json.loads((root/'docs/examples/pa_surrogate_pair.template.json').read_text())
    with pytest.raises(ValueError,match='fill template'):
        validate_alignment(template['alignment'])
    declaration = synthetic_sources(tmp_path/'local-inputs',seed=41,samples=128)
    declaration['input_path'] = str(declaration['input_path'])
    declaration['output_path'] = str(declaration['output_path'])
    config = tmp_path/'local-pair.json'; config.write_text(json.dumps(declaration))
    loaded = json.loads(config.read_text())
    version = register_pair(tmp_path,**loaded)
    assert load_pair(tmp_path,version)['metadata']['provenance'] == 'synthetic'
    notebook = nbformat.read(root/'notebooks/pa_surrogate.ipynb',4)
    nbformat.validate(notebook)
    for cell in notebook.cells:
        if cell.cell_type == 'code': compile(cell.source,'pa_surrogate.ipynb','exec')
    evidence_path = root/'results/notebooks/pa_surrogate.synthetic.executed.ipynb'
    if evidence_path.is_file():  # Optional saved evidence is not needed in a source-only checkout.
        executed = nbformat.read(evidence_path,4)
        assert [c.source for c in notebook.cells if c.cell_type=='code'] == [c.source for c in executed.cells if c.cell_type=='code']
        assert all(c.execution_count is not None and not any(o.output_type=='error' for o in c.outputs)
                   for c in executed.cells if c.cell_type=='code')
