"""One fixed small six-structure hinge-candidate experiment, not paper DVR."""
from dataclasses import asdict,replace
import json
from pathlib import Path
import uuid
import numpy as np
from carrier_demo import synthetic_dataset as carrier_dataset
from carrier import band_energy
from carrier_models import _predict,_matrix
from dvr_basis import PROVENANCE,route
from dvr_models import DVRModelsConfig,fit,apply,save_state,load_state
from dpd_common import DigitalLimits
from model_a import AppliedDrive,reference_nmse
from model_a_storage import _encode


SETTINGS=dict(samples=768,data_seed=73,split_seed=19,subsplit_seed=23,nn_seed=61,hidden_width=8,
    history_taps=2,epochs=12,patience=4,learning_rate=.01,ridge=1e-6,knots_quantiles=(.33,.67),cross_pairs=(),
    peak=3.,rms=2.,provenance=PROVENANCE)


def synthetic_dataset(*,samples,seed):
    pairs,split=carrier_dataset(samples=samples,waveforms=8,data_seed=seed)
    results=[]
    for p in pairs:
        x=p.target.iq;r=abs(x)
        # Independent direct polar formula, NOT dvr_basis.hinge used as inverse.
        t=.8*x+.18*np.exp(1j*np.angle(x))*np.maximum(r-.075,0)+.005*np.conj(x)
        t[1:]+=(.04+.02j)*np.exp(1j*np.angle(x[:-1]))*np.maximum(r[:-1]-.06,0)
        drive=replace(p.reference_drive,iq=t,valid_start=1,
            normalization_history=('synthetic independent polar piecewise drive formula; not PA/ILC',))
        results.append(replace(p,reference_drive=drive))
    # Existing grouping has two independent bundles in every partition.
    return results,split


def _score(iq,teacher):
    energy=float(np.sum(abs(teacher)**2));error=float(np.sum(abs(iq-teacher)**2))
    return dict(nmse_db=None if energy==0 else ('perfect-negative-infinity' if error==0 else float(10*np.log10(error/energy))),
        samples=len(iq),teacher_energy=energy,error_energy=error)


def run():
    output=Path('artifacts/dvr/notebook-runs')/uuid.uuid4().hex;output.mkdir(parents=True,exist_ok=False)
    config=DVRModelsConfig(hidden_width=SETTINGS['hidden_width'],history_taps=SETTINGS['history_taps'],seed=SETTINGS['nn_seed'],
        epochs=SETTINGS['epochs'],patience=SETTINGS['patience'],learning_rate=SETTINGS['learning_rate'])
    limits=DigitalLimits(SETTINGS['peak'],SETTINGS['rms'])
    pairs,split=synthetic_dataset(samples=SETTINGS['samples'],seed=SETTINGS['data_seed'])
    before={r.record_id:(r.iq.tobytes(),asdict(r)|{'iq':None}) for p in pairs for r in (p.target,p.reference_drive)}
    state=fit(pairs,config,split=split,limits=limits)
    archive=save_state(state,output/'state.npz');loaded=load_state(archive)
    for name,value in (('settings',SETTINGS),('config',asdict(config)),('split',split),('dvr-basis',asdict(state.dvr)),
        ('training-audit',state.audit),('front-audit',{k:v.audit for k,v in state.fronts.items()})):
        (output/f'{name}.json').write_text(json.dumps(_encode(value),indent=2,allow_nan=False)+'\n')
    comparisons=[];jumps=[]
    kinds=('g','d','i','g_then_d','d_then_g','iii','iv','vi','vii','x')
    for p in pairs:
        name=p.target.waveform_id
        np.savez(output/f'{name}-raw.npz',target=p.target.iq,teacher=p.reference_drive.iq)
        metadata={key:{k:v for k,v in asdict(r).items() if k!='iq'} for key,r in (('target',p.target),('teacher',p.reference_drive))}
        (output/f'{name}-raw.json').write_text(json.dumps(metadata,indent=2)+'\n')
        with np.load(output/f'{name}-raw.npz',allow_pickle=False) as saved:
            for key,r in (('target',p.target),('teacher',p.reference_drive)):
                np.testing.assert_array_equal(saved[key],r.iq)
                original,fields=before[r.record_id]
                assert r.iq.tobytes()==original and (asdict(r)|{'iq':None})==fields
        part=next(part for part in ('train_front','train_residual','validation','test') if p.target.record_id in split[part])
        if part not in ('validation','test'):continue
        results={kind:apply(p.target,state,kind=kind) for kind in kinds}
        rows=results['vi'].sample_indices;scores={};out_of_band={}
        for kind,out in results.items():
            np.testing.assert_array_equal(out.sample_indices,rows)
            np.testing.assert_array_equal(apply(p.target,loaded,kind=kind).iq,out.iq)
            wrapped=AppliedDrive(out.iq,rows,p.target.record_id,out.units,out.reference_plane,'mock',out.apply_seconds,out.safety['papr_db'])
            result=reference_nmse(wrapped,p)
            scores[kind]=result|dict(safety=out.safety)
            record=replace(p.target,iq=out.iq,valid_start=0,valid_stop=len(out.iq))
            out_of_band[kind]=band_energy(record,config.front.bank)
        for corrected,front in (('iii','d'),('iv','i'),('vii','vi')):
            np.testing.assert_array_equal(apply(p.target,state,kind=corrected,residual_enabled=False).iq,results[front].iq)
        teacher=p.reference_drive.iq[rows]
        owner=route(abs(p.target.iq[rows]),state.boundaries)
        regions={str(i):_score(results['x'].iq[owner==i],teacher[owner==i]) for i in range(len(state.experts))}
        np.savez(output/f'{name}-comparison.npz',sample_indices=rows,teacher=teacher,hard_route=owner,**{k:v.iq for k,v in results.items()})
        with np.load(output/f'{name}-comparison.npz',allow_pickle=False) as saved:
            np.testing.assert_array_equal(saved['x'],results['x'].iq)
        (output/f'{name}-applications.json').write_text(json.dumps({k:v.audit for k,v in results.items()},indent=2,allow_nan=False)+'\n')
        comparisons.append(dict(partition=part,target_id=p.target.record_id,teacher_id=p.reference_drive.record_id,
            interval=[int(rows[0]),int(rows[-1])+1],samples=len(rows),scores=scores,
            x_region_scores=regions,outside_declared_bands=out_of_band,
            teacher_outside_declared_bands=band_energy(replace(p.target,iq=teacher,valid_start=0,valid_stop=len(teacher)),config.front.bank),
            frozen_off_front_equal=True,loaded_predictions_equal=True))
        if part=='validation' and not jumps:
            for index,b in enumerate(state.boundaries):
                n=int(rows[np.argmin(abs(abs(p.target.iq[rows])-b))])
                history=p.target.iq[n-config.history_taps+1:n+1].copy()
                for phase in (0.,.73):
                    outputs=[]
                    for sign,expert in ((-1,index),(1,index+1)):
                        h=history.copy();h[-1]=(b+sign*1e-8*b)*np.exp(1j*phase)
                        features=_matrix([h],np.array([len(h)-1]),config.history_taps)
                        outputs.append(complex(_predict(state.experts[expert],features)[0]))
                    jumps.append(dict(boundary=b,phase_rad=phase,epsilon_relative=1e-8,
                        left=[outputs[0].real,outputs[0].imag],right=[outputs[1].real,outputs[1].imag],
                        absolute_jump=float(abs(outputs[1]-outputs[0])),same_past_history=True))
    rank={k:[dict(raw_rank=d.get('raw',{}).get('numerical_rank'),raw_columns=d.get('raw',{}).get('columns'),
        retained_rank=d.get('scaled_retained',{}).get('numerical_rank'),
        retained_columns=d.get('scaled_retained',{}).get('columns'),zero_columns=d.get('zero_columns',[]),
        duplicate_columns=len(d.get('proportional_duplicates',[])),cross_block_excluded=d.get('cross_block_proportional_excluded',[]))
        for d in f.audit['stages']] for k,f in state.fronts.items()}
    summary=dict(provenance=PROVENANCE,original_paper_equivalence=False,original_ten_measured_models_complete=False,
        output=str(output.resolve()),fit_seconds=state.fit_seconds,archive_bytes=archive.stat().st_size,
        knots=[list(v) for v in state.dvr.knots],expert_boundaries=list(state.boundaries),expert_count=len(state.experts),
        train_max=state.dvr.training_max,envelope_train_rms=state.dvr.envelope_rms,
        selected_epochs={k:v['selected_epoch'] for k,v in state.audit['selection'].items()},
        epochs_executed={k:v['epochs_executed'] for k,v in state.audit['selection'].items()},
        front_complex_coefficients={k:f.coefficients.size for k,f in state.fronts.items()},rank=rank,
        nn_real_parameters={**{k:sum(a.size for a in n.parameters.values()) for k,n in state.residuals.items()},
            **{f'x:{i}':sum(a.size for a in n.parameters.values()) for i,n in enumerate(state.experts)}},
        boundary_jump_diagnostics=jumps,expert_blending_implemented=False,phase_normalize_integrated=False,
        raw_unchanged=True,nonpickle_roundtrip_identical=True,test_used_for_selection=False,
        limit_violations_in_returned_candidates=0,comparisons=comparisons)
    (output/'verification.json').write_text(json.dumps(_encode(summary),indent=2,allow_nan=False)+'\n')
    print(json.dumps(_encode(summary),indent=2,allow_nan=False));return summary


if __name__=='__main__':run()
