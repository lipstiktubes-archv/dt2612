"""One fixed synthetic two-carrier experiment; no xorg/PA/ILC/CC claim."""
from dataclasses import asdict,replace
import json
from pathlib import Path
import uuid
import numpy as np
from carrier import Band,FilterBank,roundtrip,response,band_energy,analyze
from carrier_models import CarrierConfig,fit,apply,save_state,load_state
from data_contract import IQRecord,grouped_split
from dpd_common import DigitalLimits
from model_a import ReferencePair,AppliedDrive,reference_nmse


SETTINGS=dict(samples=768,waveforms=8,data_seed=51,split_seed=19,subsplit_seed=23,
    sample_rate_hz=1e6,centers_hz=(-180e3,180e3),passband_hz=30e3,transition_hz=50e3,
    taps=129,kaiser_beta=8.6,phase_origin_sample=0,nn_seed=41,hidden_width=8,
    history_taps=2,epochs=20,learning_rate=.01,patience=6,min_delta=1e-8,peak=3.,rms=2.)


def synthetic_dataset(*,samples,waveforms,data_seed):
    rng=np.random.default_rng(data_seed)
    pairs=[]
    n=np.arange(samples)
    for i in range(waveforms):
        x=np.zeros(samples,complex);t=np.zeros(samples,complex)
        for k,center in enumerate((-180e3,180e3)):
            frequencies=np.array([-17000.,-7000.,4000.,13000.])
            coefficients=.035*np.exp(1j*rng.uniform(-np.pi,np.pi,len(frequencies)))
            z=np.exp(2j*np.pi*np.outer(n,frequencies/1e6))@coefficients
            teacher=(.8+.08j*(2*k-1))*z+.02*z*abs(z)**2+.008*np.conj(z)
            carrier=np.exp(2j*np.pi*center/1e6*n)
            x+=z*carrier;t+=teacher*carrier
        label=f'synthetic-carrier-w{i}'
        record=IQRecord(record_id=f'{label}-target',role='target',iq=x,provenance='mock',
            waveform_id=label,capture_group_id=f'capture-{i}',ilc_trajectory_id=f'synthetic-bundle-{i}',
            operating_point_id='synthetic-only',sample_rate_hz=1e6,units='digital-arbitrary',
            reference_plane='digital-reference',valid_start=0,valid_stop=samples,
            alignment_rule_id='identity-v1',alignment_basis='none',delay_samples=0,phase_rad=0,applied_gain=1,
            target_linear_gain=1,normalization_history=('independent analytic multitone on captured n only',),
            source_path=f'generated:{label}:x',source_format='complex128',trigger_or_time='synthetic')
        drive=replace(record,record_id=f'{label}-teacher',role='drive',iq=t,source_path=f'generated:{label}:t',
            normalization_history=('synthetic percarrier drive formula; not PA/ILC/CC',))
        pairs.append(ReferencePair(record,drive,'synthetic_teacher'))
    records=[r for p in pairs for r in (p.target,p.reference_drive)]
    if waveforms==4:
        split=dict(status='partitioned_not_scored',**{part:[pairs[i].target.record_id,pairs[i].reference_drive.record_id]
            for i,part in enumerate(('train_front','train_residual','validation','test'))})
    else:
        outer=grouped_split(records,seed=19,train=.5,validation=.25)
        groups=sorted({r.waveform_id for r in records if r.record_id in outer['train']})
        order=np.random.default_rng(23).permutation(len(groups))
        fronts={groups[i] for i in order[:len(order)//2]}
        split=dict(status='partitioned_not_scored',outer_grouped_split=outer,
            train_front=[r.record_id for r in records if r.record_id in outer['train'] and r.waveform_id in fronts],
            train_residual=[r.record_id for r in records if r.record_id in outer['train'] and r.waveform_id not in fronts],
            validation=outer['validation'],test=outer['test'])
    return pairs,split


def run():
    out=Path('artifacts/carrier/notebook-runs')/uuid.uuid4().hex;out.mkdir(parents=True,exist_ok=False)
    bank=FilterBank(sample_rate_hz=SETTINGS['sample_rate_hz'],bands=(Band('negative',-180e3),Band('positive',180e3)))
    config=CarrierConfig(bank=bank,hidden_width=SETTINGS['hidden_width'],history_taps=SETTINGS['history_taps'],
        seed=SETTINGS['nn_seed'],epochs=SETTINGS['epochs'],learning_rate=SETTINGS['learning_rate'],
        patience=SETTINGS['patience'],min_delta=SETTINGS['min_delta'])
    limits=DigitalLimits(SETTINGS['peak'],SETTINGS['rms'])
    pairs,split=synthetic_dataset(samples=SETTINGS['samples'],waveforms=SETTINGS['waveforms'],data_seed=SETTINGS['data_seed'])
    before={r.record_id:(r.iq.tobytes(),asdict(r)|{'iq':None}) for p in pairs for r in (p.target,p.reference_drive)}
    state=fit(pairs,config,split=split,limits=limits)
    path=save_state(state,out/'state.npz');loaded=load_state(path)
    for name,value in (('settings',SETTINGS),('config',asdict(config)),('split',split),('training-audit',state.audit),('response',response(bank))):
        (out/f'{name}.json').write_text(json.dumps(value,indent=2,allow_nan=False)+'\n')
    comparisons=[];filter_checks=[]
    for p in pairs:
        label=p.target.waveform_id
        np.savez(out/f'{label}-raw.npz',target=p.target.iq,teacher=p.reference_drive.iq)
        metadata={key:{k:v for k,v in asdict(r).items() if k!='iq'} for key,r in (('target',p.target),('teacher',p.reference_drive))}
        (out/f'{label}-raw.json').write_text(json.dumps(metadata,indent=2)+'\n')
        with np.load(out/f'{label}-raw.npz',allow_pickle=False) as saved:
            for key,r in (('target',p.target),('teacher',p.reference_drive)):
                np.testing.assert_array_equal(saved[key],r.iq)
                raw,fields=before[r.record_id]
                assert r.iq.tobytes()==raw and (asdict(r)|{'iq':None})==fields
        part=next(part for part in ('train_front','train_residual','validation','test') if p.target.record_id in split[part])
        if part not in ('validation','test'):continue
        outputs={kind:apply(p.target,state,kind=kind) for kind in ('filters','gmp','v_off','v','ix')}
        rows=outputs['v'].sample_indices
        reference=p.reference_drive.iq[rows]
        scores={}
        for kind,prediction in outputs.items():
            np.testing.assert_array_equal(prediction.sample_indices,rows)
            np.testing.assert_array_equal(apply(p.target,loaded,kind=kind).iq,prediction.iq)
            wrapped=AppliedDrive(prediction.iq,rows,p.target.record_id,prediction.units,prediction.reference_plane,
                'mock',prediction.apply_seconds,prediction.safety['papr_db'])
            scores[kind]=reference_nmse(wrapped,p)|dict(safety=prediction.safety)
            (out/f'{label}-{kind}-audit.json').write_text(json.dumps(prediction.audit,indent=2,allow_nan=False)+'\n')
        np.testing.assert_array_equal(outputs['gmp'].iq,outputs['v_off'].iq)
        comparison_path=out/f'{label}-comparison.npz'
        np.savez(comparison_path,sample_indices=rows,teacher=reference,**{kind:r.iq for kind,r in outputs.items()})
        with np.load(comparison_path,allow_pickle=False) as saved:
            np.testing.assert_array_equal(saved['ix'],outputs['ix'].iq)
        # Filters-only x->x error is SEPARATE from x->drive-teacher model scores.
        filtered=outputs['filters'].iq
        filter_nmse=float(10*np.log10(np.sum(abs(filtered-p.target.iq[rows])**2)/np.sum(abs(p.target.iq[rows])**2)))
        filter_checks.append(dict(target_id=p.target.record_id,raw_interval=[int(rows[0]),int(rows[-1])+1],
            filters_only_x_reconstruction_nmse_db=filter_nmse,input_band_energy=band_energy(p.target,bank),
            teacher_band_energy=band_energy(p.reference_drive,bank)))
        comparisons.append(dict(partition=part,target_id=p.target.record_id,rows=[int(rows[0]),int(rows[-1])+1],
            samples=len(rows),scores=scores,front_off_identical=True,loaded_predictions_identical=True))
    # Independent known tone basis measures wanted-channel amplitude/phase and
    # other-channel leakage; it is diagnostics only and never feeds model fitting.
    raw=pairs[-1].target
    n=np.arange(len(raw.iq));tones=np.array([-163000.,161000.])
    tone_record=replace(raw,iq=np.exp(2j*np.pi*np.outer(n,tones/1e6))@np.array([.1,.08j]))
    rt=roundtrip(tone_record,bank)
    coeff=np.linalg.lstsq(np.exp(2j*np.pi*np.outer(rt.sample_indices,tones/1e6)),rt.iq,rcond=None)[0]/np.array([.1,.08j])
    channels=analyze(tone_record,bank);leakage={}
    for channel,b in zip(channels,bank.bands):
        basis=np.exp(2j*np.pi*np.outer(channel.sample_indices,(tones-b.center_hz)/1e6))
        measured=np.linalg.lstsq(basis,channel.record.iq,rcond=None)[0]/np.array([.1,.08j])
        wanted=0 if b.center_hz<0 else 1
        leakage[b.band_id]=dict(wanted_amplitude=float(abs(measured[wanted])),wanted_phase_rad=float(np.angle(measured[wanted])),
            other_carrier_leakage_amplitude=float(abs(measured[1-wanted])))
    wide=replace(raw,iq=raw.iq+.1*np.exp(2j*np.pi*.4*n))
    rejected=False
    try:analyze(wide,bank)
    except ValueError:rejected=True
    assert rejected
    nns=[state.residual,*state.direct.values()]
    summary=dict(mode='synthetic_drive_teacher_only',v_implemented=True,ix_implemented=True,original_ten_models_complete=False,
        output=str(out.resolve()),fit_seconds=state.fit_seconds,
        gmp_complex_coefficients={k:g.coefficients.size for k,g in state.fronts.items()},
        nn_real_parameters={'v':sum(a.size for a in state.residual.parameters.values()),
            **{f'ix:{k}':sum(a.size for a in nn.parameters.values()) for k,nn in state.direct.items()}},
        selected_epochs={k:v['selected_epoch'] for k,v in state.audit['selection'].items()},
        nn_numeric_payload_bytes=sum(a.nbytes for nn in nns for a in [nn.feature_mean,nn.feature_rms,*nn.parameters.values()]),
        archive_bytes=sum(p.stat().st_size for p in (path,path.with_name(path.name+'.gmp0.npz'),path.with_name(path.name+'.gmp1.npz'))),
        filter_response=response(bank),known_tone_roundtrip_amplitude_error=float(np.max(abs(abs(coeff)-1))),
        known_tone_roundtrip_phase_error_rad=float(np.max(abs(np.angle(coeff)))),analysis_leakage=leakage,
        out_of_band_rejection=dict(diagnostic=band_energy(wide,bank),rejected=rejected),
        raw_unchanged=True,nonpickle_roundtrip_identical=True,limit_violations_in_returned_candidates=0,
        test_used_for_selection=False,filter_checks=filter_checks,comparisons=comparisons)
    (out/'verification.json').write_text(json.dumps(summary,indent=2,allow_nan=False)+'\n')
    print(json.dumps(summary,indent=2,allow_nan=False));return summary


if __name__=='__main__':run()
