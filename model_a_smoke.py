"""Bounded analytical synthetic-teacher comparison; no ILC or measured PA data."""
from dataclasses import asdict, replace
from pathlib import Path
import json
import math
from time import perf_counter
import numpy as np
from data_contract import IQRecord, grouped_split
from model_a import ModelConfig, ReferencePair, fit, apply, reference_nmse
from model_a_storage import save_state, load_state


def synthetic_dataset(*, samples, sample_rate_hz, waveform_count, seed):
    rng = np.random.default_rng(seed)
    pairs = []
    for i in range(waveform_count):
        x = rng.uniform(.015,.2,samples) * np.exp(1j*rng.uniform(-np.pi,np.pi,samples))
        d = x.copy()
        d[2:] = x[2:] * (1 + .15*np.abs(x[1:-1])/.1) + .08*x[1:-1]*np.tanh(7*np.abs(x[:-2]))
        metadata = dict(provenance='mock', waveform_id=f'synthetic-A-w{i}',
            capture_group_id=f'synthetic-A-repeat{i}', ilc_trajectory_id=f'synthetic-bundle-not-ILC-{i}',
            operating_point_id='synthetic-only', sample_rate_hz=sample_rate_hz,
            units='digital_arbitrary', reference_plane='synthetic-target', valid_start=0, valid_stop=samples,
            alignment_rule_id='fixed-identity-v1',alignment_basis='none',delay_samples=0,
            phase_rad=0,applied_gain=1,target_linear_gain=1,normalization_history=(),
            source_path=f'synthetic://analytical-waveform-{i}',source_format='complex128',trigger_or_time=f'synthetic-{i}')
        target = IQRecord(record_id=f'A-target-{i}',role='target',iq=x,**metadata)
        drive = IQRecord(record_id=f'A-reference-drive-{i}',role='drive',iq=d,
                         **(metadata|dict(reference_plane='synthetic-drive',valid_start=2)))
        pairs.append(ReferencePair(target,drive,'synthetic_teacher'))
    split = grouped_split([r for p in pairs for r in (p.target,p.reference_drive)],seed=seed)
    return tuple(pairs),split


def _json_safe(value):
    if isinstance(value, dict): return {str(k):_json_safe(v) for k,v in value.items()}
    if isinstance(value, (tuple,list)): return [_json_safe(v) for v in value]
    if isinstance(value, complex): return {'real':value.real,'imag':value.imag}
    if isinstance(value, float) and not math.isfinite(value): return str(value)
    return value


def run_smoke(*, samples, sample_rate_hz, waveform_count, dataset_seed, model_seeds, output_dir):
    if len(set(model_seeds)) < 5: raise ValueError('At least five distinct Model A seeds required')
    pairs,split = synthetic_dataset(samples=samples,sample_rate_hz=sample_rate_hz,waveform_count=waveform_count,seed=dataset_seed)
    base = ModelConfig()
    # 3*(3 aligned + 2 lagging) = 15 columns; A adds 8*3=24 => 39.
    configs = [('GMP-only',replace(base,hidden_nodes=())),
               ('GMP-count-matched',replace(base,hidden_nodes=(),gmp_powers=(0,2,4,6,8,10,12)))]
    configs.extend((f'A-seed-{seed}',replace(base,seed=seed)) for seed in model_seeds)
    guards = {c.memory_guard for _,c in configs}
    if len(guards) != 1:
        raise ValueError('This bounded comparison requires identical memory guards/common valid rows')
    common_rows = {p.target.record_id: (max(p.target.valid_start+base.memory_guard,p.reference_drive.valid_start),
                    min(p.target.valid_stop,p.reference_drive.valid_stop)) for p in pairs}
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True,exist_ok=True)
    rows = []
    started = perf_counter()
    for name,config in configs:
        state = fit(pairs,config,split=split)
        archive = save_state(state,output_dir/f'{name}.npz')
        restored = load_state(archive)
        for pair in pairs:
            expected = np.arange(*common_rows[pair.target.record_id])
            np.testing.assert_array_equal(apply(pair.target,state).sample_indices,expected)
            np.testing.assert_array_equal(apply(pair.target,state).iq,apply(pair.target,restored).iq)
        scores = [reference_nmse(apply(p.target,state),p) for p in pairs if p.target.record_id in split['test']]
        rows.append(dict(name=name,config=asdict(config),columns=len(state.labels),
            retained_columns=len(state.active_columns),training_samples=state.diagnostics['rows'],
            training_record_ids=state.training_record_ids,teacher_kind=state.teacher_kind,
            feature_rms=state.feature_rms.tolist(),column_rms=state.column_rms.tolist(),
            diagnostics=state.diagnostics,fit_seconds=state.fit_seconds,archive_path=str(archive.resolve()),
            common_valid_intervals=common_rows,
            memory_guard=config.memory_guard,
            cost=dict(fixed_hidden_parameters=sum(a.size for a in (*state.weights,*state.biases)),
                fixed_hidden_bytes=sum(a.nbytes for a in (*state.weights,*state.biases)),
                output_complex_coefficients=len(state.active_columns),
                coefficient_bytes=state.coefficients.nbytes,
                complex_coefficient_real_degrees_of_freedom=2*len(state.active_columns),
                training_raw_design_bytes=state.diagnostics['rows']*len(state.labels)*np.dtype('complex128').itemsize,
                hidden_real_macs_per_sample=sum(w.size for w in state.weights),
                hidden_activation_calls_per_sample=sum(b.size for b in state.biases),
                neural_complex_by_real_products_per_sample=state.diagnostics['neural_columns'],
                output_complex_macs_per_sample=len(state.active_columns),
                note='GMP abs/power generation and solver temporaries not included in MAC/storage estimates'),
            test_reference_scores=scores,mean_test_reference_nmse_db=float(np.mean([s['nmse_db'] for s in scores])),
            mean_test_papr_db=float(np.mean([s['papr_db'] for s in scores]))))
    a_scores = [r['mean_test_reference_nmse_db'] for r in rows if r['name'].startswith('A-seed-')]
    summary = dict(source='ANALYTICAL SYNTHETIC DRIVE TEACHER; NOT ILC; NO PA PERFORMANCE',
        budget=dict(samples_per_waveform=samples,waveforms=waveform_count,model_seeds=list(model_seeds),
                    hidden_nodes=[8],output_taps=3,models_fitted=len(rows),full_grid=False),
        split=split,models=rows,A_seed_mean_db=float(np.mean(a_scores)),A_seed_std_db=float(np.std(a_scores)),
        A_seed_median_db=float(np.median(a_scores)),A_seed_range_db=[float(np.min(a_scores)),float(np.max(a_scores))],
        common_valid_intervals=common_rows,
        elapsed_seconds=perf_counter()-started,frequency_weighted_ls='not implemented',
        PA_output_nmse=None,FSW_ACLR=None,EVM=None,
        conclusion='Synthetic reference reproduction only; no model selected using held-out test scores')
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True,exist_ok=True)
    (output_dir/'model_a_smoke.json').write_text(json.dumps(_json_safe(summary),indent=2,allow_nan=False))
    return summary


if __name__ == '__main__':
    result = run_smoke(samples=256,sample_rate_hz=1e6,waveform_count=6,dataset_seed=71,
                       model_seeds=(0,1,2,3,4),output_dir=Path('artifacts'))
    print(result['source'])
    for row in result['models']:
        print(row['name'],row['columns'],row['mean_test_reference_nmse_db'],row['fit_seconds'])
    print('Seed mean/std:',result['A_seed_mean_db'],result['A_seed_std_db'])
