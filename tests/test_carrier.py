"""Finite-support carrier filter and v/ix contracts, synthetic only."""
from dataclasses import replace
import json
import numpy as np
import pytest
from carrier import Band, FilterBank, analyze, synthesize, roundtrip, response, band_energy
from carrier_models import CarrierConfig, fit, apply, save_state, load_state
from carrier_demo import synthetic_dataset
from dpd_common import DigitalLimits


BANK = FilterBank(sample_rate_hz=1e6,bands=(Band('negative',-180e3),Band('positive',180e3)))
LIMITS = DigitalLimits(peak=3,rms=2)


def cfg():
    return CarrierConfig(bank=BANK,history_taps=2,hidden_width=4,seed=41,epochs=5,patience=3)


def data():
    return synthetic_dataset(samples=640,waveforms=4,data_seed=51)


def trained():
    pairs,split = data()
    return pairs,split,fit(pairs,cfg(),split=split,limits=LIMITS)


def test_filter_response_known_tones_sign_phase_origin_and_order():
    pairs,_ = data()
    record = pairs[0].target
    original = record.iq.tobytes()
    result = roundtrip(record,BANK)
    assert result.sample_indices[0] == 128 and result.sample_indices[-1] == 511
    assert result.audit['analysis_group_delay_samples']==64
    assert result.audit['synthesis_group_delay_samples']==64
    measured = response(BANK)
    assert measured['roundtrip_passband_amplitude_error'] < 1e-3
    assert measured['roundtrip_passband_phase_error_rad'] < 1e-10
    assert measured['stopband_amplitude'] < 1e-3
    assert np.mean(abs(result.iq-record.iq[result.sample_indices])**2)/np.mean(abs(record.iq[result.sample_indices])**2) < 1e-6
    channels = analyze(record,BANK)
    reordered = synthesize(tuple(reversed(channels)),BANK)
    np.testing.assert_array_equal(reordered.iq,result.iq)
    assert replace(BANK,bands=tuple(reversed(BANK.bands)))==BANK
    with pytest.raises(ValueError): synthesize(channels,replace(BANK,phase_origin_sample=1))
    origin = replace(BANK,phase_origin_sample=37)
    np.testing.assert_allclose(roundtrip(record,origin).iq,result.iq,atol=1e-14)
    assert record.iq.tobytes()==original
    # Independent analytic single tones: positive and negative mixing signs.
    for carrier,offset in ((-180e3,17e3),(180e3,-19e3)):
        n = np.arange(640)
        tone = replace(record,iq=np.exp(2j*np.pi*(carrier+offset)/1e6*n))
        rt = roundtrip(tone,BANK)
        ratio = rt.iq/tone.iq[rt.sample_indices]
        assert np.max(abs(abs(ratio)-1))<1e-3
        assert np.max(abs(np.angle(ratio)))<1e-8


def test_valid_mask_accumulates_real_context_and_poison_edges():
    pairs,_=data()
    r=pairs[0].target
    iq=r.iq.copy()
    iq[:11],iq[617:]=999+111j,-999-111j
    r=replace(r,iq=iq,valid_start=11,valid_stop=617)
    rt=roundtrip(r,BANK)
    assert rt.sample_indices[0]==139 and rt.sample_indices[-1]==488
    assert rt.audit['raw_support_interval']==[11,617]
    assert rt.audit['padding'] is False
    assert rt.audit['decimation']==1
    assert np.max(abs(rt.iq))<1
    with pytest.raises(ValueError): roundtrip(replace(r,valid_stop=100),BANK)


@pytest.mark.parametrize('bad',[dict(sample_rate_hz=0),dict(taps=64),dict(passband_hz=0),
    dict(transition_hz=0),dict(bands=(Band('a',180e3),Band('b',190e3))),
    dict(bands=(Band('a',490e3),)),dict(sample_rate_hz=np.nan),
    dict(bands=(Band('same',-180e3),Band('same',180e3)))])
def test_bad_bank(bad):
    values=dict(sample_rate_hz=1e6,bands=BANK.bands)
    values.update(bad)
    with pytest.raises(ValueError): FilterBank(**values)


def test_out_of_band_report_and_rejection_rate_nan():
    pairs,_=data()
    r=pairs[0].target
    wide=replace(r,iq=r.iq+.3*np.exp(2j*np.pi*.4*np.arange(len(r.iq))))
    assert band_energy(wide,BANK)['outside_declared_bands_fraction'] > .1
    with pytest.raises(ValueError,match='outside'): analyze(wide,BANK)
    with pytest.raises(ValueError): analyze(replace(r,sample_rate_hz=2e6),BANK)
    r.iq.setflags(write=True);r.iq[20]=np.nan
    with pytest.raises(ValueError): analyze(r,BANK)


def test_v_ix_frozen_apply_common_mask_and_nonpickle_roundtrip(tmp_path):
    pairs,split,state=trained()
    r=pairs[-1].target
    params_before={name:{k:v.tobytes() for k,v in nn.parameters.items()} for name,nn in state.direct.items()}
    gmp_before={name:g.coefficients.tobytes() for name,g in state.fronts.items()}
    results={kind:apply(r,state,kind=kind) for kind in ('filters','gmp','v_off','v','ix')}
    rows=results['v'].sample_indices
    assert rows[0]==130 and rows[-1]==511  # 2 FIR radii + cumulative model memory
    for out in results.values():
        np.testing.assert_array_equal(out.sample_indices,rows)
        assert out.safety['peak_digital']<=LIMITS.peak
        assert out.audit['teacher_used'] is False
    np.testing.assert_array_equal(results['gmp'].iq,results['v_off'].iq)
    assert state.audit['gmp_frozen'] is True
    assert all(state.audit['selection'][name]['selected_epoch']<=cfg().epochs for name in state.audit['selection'])
    for selection in state.audit['selection'].values():
        best=selection['trace'][0]['validation_loss'];selected=0
        for row in selection['trace'][1:]:
            if row['validation_loss']<best-cfg().min_delta:
                best,selected=row['validation_loss'],row['epoch']
        assert selection['selected_epoch']==selected
    assert not np.shares_memory(state.direct['negative'].parameters['w1'],state.direct['positive'].parameters['w1'])
    archive=save_state(state,tmp_path/'state.npz')
    loaded=load_state(archive)
    for kind in results:
        np.testing.assert_array_equal(apply(r,loaded,kind=kind).iq,results[kind].iq)
    with np.load(archive,allow_pickle=False) as saved:
        assert all(not saved[k].dtype.hasobject for k in saved.files)
    assert params_before=={name:{k:v.tobytes() for k,v in nn.parameters.items()} for name,nn in state.direct.items()}
    assert gmp_before=={name:g.coefficients.tobytes() for name,g in state.fronts.items()}
    assert loaded.audit==state.audit
    json.dumps(results['ix'].audit,allow_nan=False)
    with pytest.raises(ValueError): state.direct['negative'].parameters['w1'][0,0]=0
    with pytest.raises(ValueError): apply(r,state,kind='unknown')
    with pytest.raises(ValueError): apply(replace(r,units='wrong'),state,kind='v')
    with pytest.raises(ValueError): apply(replace(r,sample_rate_hz=2e6),state,kind='ix')


@pytest.mark.parametrize('group',['waveform_id','capture_group_id','ilc_trajectory_id'])
@pytest.mark.parametrize('dest',[1,2,3])
def test_leakage_across_front_residual_validation_test(group,dest):
    from model_a import ReferencePair
    pairs,split=data()
    for index in (0,dest):
        p=pairs[index]
        pairs[index]=ReferencePair(replace(p.target,**{group:'shared'}),replace(p.reference_drive,**{group:'shared'}),'synthetic_teacher')
    with pytest.raises(ValueError,match='leakage'): fit(pairs,cfg(),split=split,limits=LIMITS)


def test_fit_only_seed_test_not_selection_and_front_isolation():
    from model_a import ReferencePair
    pairs,split,state=trained()
    again=fit(pairs,cfg(),split=split,limits=LIMITS)
    for name in state.direct:
        np.testing.assert_array_equal(state.direct[name].parameters['w1'],again.direct[name].parameters['w1'])
    p=pairs[-1]
    pairs[-1]=ReferencePair(replace(p.target,iq=100*p.target.iq),replace(p.reference_drive,iq=500*p.reference_drive.iq),'synthetic_teacher')
    changed=fit(pairs,cfg(),split=split,limits=LIMITS)
    for name in state.direct:
        np.testing.assert_array_equal(state.direct[name].feature_mean,changed.direct[name].feature_mean)
        np.testing.assert_array_equal(state.direct[name].parameters['w2'],changed.direct[name].parameters['w2'])
        np.testing.assert_array_equal(state.fronts[name].coefficients,changed.fronts[name].coefficients)
    np.testing.assert_array_equal(state.residual.parameters['w2'],changed.residual.parameters['w2'])
    assert state.audit['selection']==changed.audit['selection']
    assert state.audit['test_used_for_selection'] is False


def test_safety_and_corrupt_archive_and_finite_training(tmp_path):
    pairs,split,state=trained()
    r=pairs[-1].target
    limited=replace(state,limits=DigitalLimits(peak=1e-6,rms=1e-6))
    for kind in ('filters','gmp','v','ix'):
        with pytest.raises(ValueError,match='limit'): apply(r,limited,kind=kind)
    path=save_state(state,tmp_path/'state.npz')
    with np.load(path,allow_pickle=False) as saved: arrays={k:saved[k].copy() for k in saved.files}
    key=next(k for k in arrays if k.endswith('w1'))
    arrays[key].flat[0]+=1
    np.savez(path,**arrays)
    with pytest.raises(ValueError,match='integrity'): load_state(path)
    pairs[1].target.iq.setflags(write=True);pairs[1].target.iq[200]=np.nan
    with pytest.raises(ValueError): fit(pairs,cfg(),split=split,limits=LIMITS)


def test_target_teacher_different_valid_origins_are_aligned_before_gmp_fit():
    from model_a import ReferencePair
    pairs,split=data()
    pairs=[ReferencePair(replace(p.target,valid_start=3,valid_stop=630),
        replace(p.reference_drive,iq=.8*p.target.iq,valid_start=7,valid_stop=620),'synthetic_teacher') for p in pairs]
    # This is an exact alignment known answer, not a ridge-bias tolerance test.
    exact_config=replace(cfg(),gmp=replace(cfg().gmp,ridge=0))
    state=fit(pairs,exact_config,split=split,limits=LIMITS)
    r=pairs[-1].target
    filtered=apply(r,state,kind='filters');gmp=apply(r,state,kind='gmp')
    assert gmp.sample_indices[0]==133 and gmp.sample_indices[-1]==501
    np.testing.assert_allclose(gmp.iq,.8*filtered.iq,atol=1e-10)
    with pytest.raises(ValueError):fit(pairs,cfg(),split=split,limits=DigitalLimits(peak=1e-6,rms=1e-6))


def test_nonfinite_band_center_rejected():
    with pytest.raises(ValueError): Band('bad',np.nan)
