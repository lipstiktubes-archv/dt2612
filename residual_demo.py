"""One fixed small ii GMP->NN synthetic drive-reproduction experiment."""
from dataclasses import asdict, replace
import json
from pathlib import Path
import uuid
import numpy as np
from data_contract import IQRecord, grouped_split
from dpd_common import DigitalLimits, check_limits
from model_a import ModelConfig, apply as apply_gmp
from residual import ResidualConfig, fit, apply, save_state, load_state


# One architecture, one optimizer configuration; no sweep/score-driven retries.
SETTINGS = dict(samples=256,waveforms=8,sample_rate_hz=1e6,data_seed=101,split_seed=19,
    train_subsplit_seed=23,nn_seed=37,inputs='x_u0',history_taps=2,hidden_width=8,
    epochs=80,patience=12,min_delta=1e-8,learning_rate=.01,peak_limit=3.0,rms_limit=2.0)


def synthetic_dataset(settings):
    rng = np.random.default_rng(settings['data_seed'])
    pairs = []
    # ReferencePair is imported here only to avoid confusing it with PA output.
    from model_a import ReferencePair
    for i in range(settings['waveforms']):
        n = settings['samples']
        x = .15*(rng.normal(size=n)+1j*rng.normal(size=n))
        teacher = .8*x+.04*x*abs(x)**2
        teacher[1:] += .025*(np.tanh(3*x[:-1].real)+1j*np.tanh(2*x[:-1].imag))
        label = f'synthetic-ii-w{i}'
        target = IQRecord(record_id=f'{label}-target',role='target',iq=x,provenance='mock',
            waveform_id=label,capture_group_id=f'capture-{i}',operating_point_id='synthetic-only',
            ilc_trajectory_id=f'synthetic-group-{i}',sample_rate_hz=settings['sample_rate_hz'],
            units='target-arbitrary',reference_plane='target-plane',valid_start=0,valid_stop=n,
            alignment_rule_id='identity-v1',alignment_basis='none',delay_samples=0,phase_rad=0,
            applied_gain=1,target_linear_gain=1,normalization_history=('generated raw; no RF scaling',),
            source_path=f'generated:{label}:x',source_format='complex128',trigger_or_time='synthetic')
        drive = replace(target,record_id=f'{label}-teacher',role='drive',iq=teacher,valid_start=1,
            units='drive-arbitrary',reference_plane='drive-plane',source_path=f'generated:{label}:t',
            normalization_history=('analytic synthetic drive teacher; NOT PA or ILC result',))
        pairs.append(ReferencePair(target,drive,'synthetic_teacher'))
    records = [r for p in pairs for r in (p.target,p.reference_drive)]
    outer = grouped_split(records,seed=settings['split_seed'],train=.5,validation=.25)
    # Keep whole connected waveform/capture/trajectory bundles inside training.
    # This outer train comprises four independent groups in this fixed dataset.
    training_waveforms = sorted({r.waveform_id for r in records if r.record_id in outer['train']})
    order = np.random.default_rng(settings['train_subsplit_seed']).permutation(len(training_waveforms))
    front_groups = {training_waveforms[j] for j in order[:len(order)//2]}
    split = dict(status='partitioned_not_scored',outer_grouped_split=outer,
        train_front=[r.record_id for r in records if r.record_id in outer['train'] and r.waveform_id in front_groups],
        train_residual=[r.record_id for r in records if r.record_id in outer['train'] and r.waveform_id not in front_groups],
        validation=outer['validation'],test=outer['test'])
    return pairs,split


def _reference_score(iq,teacher):
    energy = float(np.sum(abs(teacher)**2))
    error = float(np.sum(abs(iq-teacher)**2))
    return dict(metric='synthetic_drive_reference_reproduction_NOT_PA_output',
        nmse_db=None if energy==0 else ('perfect-negative-infinity' if error==0 else float(10*np.log10(error/energy))),
        error_energy=error,teacher_energy=energy)


def run(output=None):
    output = Path(output) if output is not None else Path('artifacts/residual/notebook-runs')/uuid.uuid4().hex
    output.mkdir(parents=True,exist_ok=False)
    pairs,split = synthetic_dataset(SETTINGS)
    config = ResidualConfig(gmp=ModelConfig(gmp_memory=2,gmp_powers=(0,2),cross_lags=(1,),
        hidden_nodes=(),feature_taps=1,output_taps=1,ridge=1e-6),
        **{k:SETTINGS[k] for k in ('inputs','history_taps','hidden_width','epochs','patience','min_delta','learning_rate')},
        seed=SETTINGS['nn_seed'])
    limits = DigitalLimits(peak=SETTINGS['peak_limit'],rms=SETTINGS['rms_limit'])
    before = {r.record_id:(r.iq.tobytes(),asdict(r)|{'iq':None}) for p in pairs for r in (p.target,p.reference_drive)}
    state = fit(pairs,config,split=split,limits=limits)
    archive = save_state(state,output/'state.npz')
    restored = load_state(archive)
    (output/'settings.json').write_text(json.dumps(dict(settings=SETTINGS,config=asdict(config),limits=asdict(limits)),indent=2)+'\n')
    (output/'split.json').write_text(json.dumps(split,indent=2)+'\n')
    (output/'training-audit.json').write_text(json.dumps(state.audit,indent=2,allow_nan=False)+'\n')
    results = []
    for p in pairs:
        raw_path = output/f'{p.target.waveform_id}-raw.npz'
        np.savez(raw_path,target=p.target.iq,teacher=p.reference_drive.iq)
        metadata = {name:{k:v for k,v in asdict(r).items() if k!='iq'} for name,r in
                    (('target',p.target),('teacher',p.reference_drive))}
        (output/f'{p.target.waveform_id}-raw.json').write_text(json.dumps(metadata,indent=2)+'\n')
        with np.load(raw_path,allow_pickle=False) as saved:
            np.testing.assert_array_equal(saved['target'],p.target.iq)
            np.testing.assert_array_equal(saved['teacher'],p.reference_drive.iq)
        for r in (p.target,p.reference_drive):
            raw,record_metadata = before[r.record_id]
            assert r.iq.tobytes()==raw and (asdict(r)|{'iq':None})==record_metadata
        part = next(part for part in ('train_front','train_residual','validation','test') if p.target.record_id in split[part])
        if part not in ('validation','test'): continue
        on,off = apply(p.target,state),apply(p.target,state,residual_enabled=False)
        direct = apply_gmp(p.target,state.front)
        rows = on.sample_indices
        # All three conditions use the SAME front and residual-valid row mask.
        baseline = direct.iq[rows-direct.sample_indices[0]]
        np.testing.assert_array_equal(baseline,off.iq)
        np.testing.assert_array_equal(apply(p.target,restored).iq,on.iq)
        a,b = max(int(rows[0]),p.reference_drive.valid_start),min(int(rows[-1])+1,p.reference_drive.valid_stop)
        mask = (rows>=a)&(rows<b)
        teacher = p.reference_drive.iq[rows[mask]]
        for enabled,prediction in ((False,off),(True,on)):
            check_limits(prediction.iq,limits)
        gmp_safety = check_limits(baseline,limits)
        np.savez(output/f'{p.target.waveform_id}-comparison.npz',sample_indices=rows[mask],
            teacher=teacher,gmp=baseline[mask],residual_off=off.iq[mask],residual_on=on.iq[mask],delta=on.delta[mask])
        rotation = np.exp(.73j)
        rotated = apply(replace(p.target,iq=rotation*p.target.iq),state)
        equivariance_error = float(np.max(abs(rotated.iq-rotation*on.iq)))
        results.append(dict(partition=part,target_id=p.target.record_id,teacher_id=p.reference_drive.record_id,
            rows=[a,b],samples=int(mask.sum()),gmp=_reference_score(baseline[mask],teacher),
            residual_off=_reference_score(off.iq[mask],teacher),residual_on=_reference_score(on.iq[mask],teacher),
            gmp_safety=gmp_safety,off_safety=off.safety,on_safety=on.safety,
            off_apply_seconds=off.apply_seconds,on_apply_seconds=on.apply_seconds,
            phase_rotation_rad=.73,phase_equivariance_max_abs_error=equivariance_error,
            frozen_front_identical=True,loaded_prediction_identical=True))
    nn_arrays = list(state.parameters.values())
    fitted_arrays = nn_arrays+[state.feature_mean,state.feature_rms,state.front.coefficients,
        state.front.column_rms,state.front.feature_rms]
    summary = dict(mode='synthetic_drive_teacher_only',original_ten_models_complete=False,
        output=str(output.resolve()),configuration=asdict(config),limits=asdict(limits),
        selected_epoch=state.audit['selected_epoch'],epochs_executed=state.audit['epochs_executed'],
        fit_seconds=state.fit_seconds,front_fit_seconds=state.front.fit_seconds,
        nn_trainable_real_parameters=sum(a.size for a in nn_arrays),
        gmp_complex_coefficients=state.front.coefficients.size,
        fitted_numeric_array_bytes=sum(a.nbytes for a in fitted_arrays),
        archive_bytes=archive.stat().st_size+archive.with_suffix('.front.npz').stat().st_size,
        rows=state.audit['rows'],selected_parameters_changed=state.audit['selected_parameters_changed'],
        raw_unchanged=True,nonpickle_roundtrip_identical=True,test_used_for_selection=False,
        limit_violations_in_returned_candidates=0,comparison=results)
    (output/'verification.json').write_text(json.dumps(summary,indent=2,allow_nan=False)+'\n')
    print(json.dumps(summary,indent=2,allow_nan=False))
    return summary


if __name__=='__main__': run()
