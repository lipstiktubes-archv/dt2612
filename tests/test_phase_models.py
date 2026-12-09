"""Six-path phase integration targets; fixed short budget, no full suite."""
from dataclasses import replace
import json
import numpy as np
import pytest

from carrier import Band, FilterBank, analyze
import carrier_models as cm
import dvr_models as dm
from dvr_demo import synthetic_dataset
from dpd_common import DigitalLimits
from phase_models import (PhaseModelsConfig, fit, apply, contexts, save_state, load_state,
                          make_context, predict_context)


KINDS = ('v','ix','iii','iv','vii','x')
LIMITS = DigitalLimits(3,2)


@pytest.fixture(scope='module')
def trained():
    pairs, split = synthetic_dataset(samples=512,seed=73)
    bank = FilterBank(sample_rate_hz=1e6,bands=(Band('negative',-180e3),Band('positive',180e3)),phase_origin_sample=37)
    c = cm.fit(pairs,cm.CarrierConfig(bank=bank,hidden_width=4,epochs=3,patience=2),split=split,limits=LIMITS)
    dconfig = dm.DVRModelsConfig(hidden_width=4,epochs=3,patience=2)
    dconfig = replace(dconfig,front=replace(dconfig.front,bank=bank))
    d = dm.fit(pairs,dconfig,split=split,limits=LIMITS)
    off = {family:fit(pairs,base,split=split) for family,base in [('carrier',c),('dvr',d)]}
    on = {family:fit(pairs,base,split=split,config=PhaseModelsConfig(phase_mode='on',zero_response_assumed=True))
          for family,base in [('carrier',c),('dvr',d)]}
    return pairs,split,off,on


def state_for(states,kind):
    return states['carrier' if kind in ('v','ix') else 'dvr']


def test_small_off_exact_and_shared_front(trained):
    pairs,_,off,on = trained
    target = pairs[-1].target
    for kind in KINDS:
        state = state_for(off,kind)
        native = cm if state.family=='carrier' else dm
        np.testing.assert_array_equal(apply(target,state,kind=kind).iq,native.apply(target,state.model,kind=kind).iq)
    for family in off:
        for k,f in off[family].model.fronts.items():
            np.testing.assert_array_equal(f.coefficients,on[family].model.fronts[k].coefficients)
    assert off['dvr'].model.boundaries==on['dvr'].model.boundaries
    assert off['dvr'].model.dvr.knots==on['dvr'].model.dvr.knots


def test_small_raw_filter_dependency_and_single_q(trained):
    pairs,_,_,on = trained
    target = pairs[-1].target
    b = contexts(target,on['carrier'],kind='v')[0]
    D = on['carrier'].model.config.bank.radius
    g = on['carrier'].model.config.gmp.memory_guard
    H = on['carrier'].model.config.history_taps
    offsets = b.offsets
    assert min(offsets)==-(2*D+g+H-1) and max(offsets)==2*D
    raw = target.iq[b.rows[:,None]+np.array(offsets)]
    np.testing.assert_allclose(abs(raw),abs(b.phase.history),atol=1e-14)
    # All actual NN complex streams use one common q, not per-tap or per-carrier q.
    raw_streams = b.raw_features[:,0::2]+1j*b.raw_features[:,1::2]
    np.testing.assert_allclose(b.phase.related,raw_streams*b.phase.q.conj()[:,None],atol=1e-14)


@pytest.mark.parametrize('kind',KINDS)
def test_modes_roundtrip_teacher_free_and_limits(trained,tmp_path,kind):
    pairs,_,off,on = trained
    state = state_for(on,kind)
    target = pairs[-1].target
    before = target.iq.tobytes()
    prediction = apply(target,state,kind=kind)
    np.testing.assert_array_equal(prediction.sample_indices,apply(target,state_for(off,kind),kind=kind).sample_indices)
    path = save_state(state,tmp_path/f'{kind}.npz')
    loaded = load_state(path,expected_phase_mode='on')
    np.testing.assert_array_equal(apply(target,loaded,kind=kind).iq,prediction.iq)
    with np.load(path,allow_pickle=False) as archive:
        assert archive.files==['manifest']
    with np.load(path.with_suffix('.model.npz'),allow_pickle=False) as archive:
        assert not any(archive[k].dtype.hasobject for k in archive.files)
    with pytest.raises(FileExistsError):save_state(state,path)
    with pytest.raises(ValueError,match='mode'):load_state(path,expected_phase_mode='off')
    with pytest.raises(ValueError,match='mode'):apply(target,state,kind=kind,phase_mode='off')
    with pytest.raises(ValueError,match='contract'):apply(target,replace(state,config=replace(state.config,phase_mode='off')),kind=kind)
    limited = replace(state,model=replace(state.model,limits=DigitalLimits(1e-8,1e-8)))
    with pytest.raises(ValueError,match='limit'):apply(target,limited,kind=kind)
    assert target.iq.tobytes()==before
    assert prediction.audit['teacher_used'] is False


@pytest.mark.parametrize('kind',KINDS)
@pytest.mark.parametrize('dtype,tol',[(np.complex64,3e-7),(np.complex128,1e-12)])
def test_same_fitted_on_rotation_stable_anchors(trained,kind,dtype,tol):
    pairs,_,_,on = trained
    target = replace(pairs[-1].target,iq=pairs[-1].target.iq.astype(dtype))
    state = state_for(on,kind)
    prediction = apply(target,state,kind=kind)
    for theta in (.73,-1.7,np.pi):
        p = dtype(np.exp(1j*theta))
        rotated = replace(target,iq=(target.iq*p).astype(dtype))
        np.testing.assert_allclose(apply(rotated,state,kind=kind).iq,prediction.iq*p,atol=tol,rtol=tol)


def test_ix_local_channel_independence_and_context_memory(trained):
    pairs,_,_,on = trained
    state = on['carrier']
    target = pairs[-1].target
    blocks = contexts(target,state,kind='ix')
    channels = analyze(target,state.model.config.bank)
    for block,channel in zip(blocks,channels):
        local = block.rows-int(channel.sample_indices[0])
        H = state.model.config.history_taps
        expected = channel.record.iq[local[:,None]-np.arange(H)]
        np.testing.assert_allclose(abs(block.phase.history),abs(expected),atol=1e-14)
        assert block.anchor_domain==f'analyzed_channel:{channel.band_id}'
    # Direct NN sees ONLY its own channel history; rotating that context is covariant.
    b = blocks[0]
    p = np.exp(.41j)
    raw = b.raw_features[:,0::2]+1j*b.raw_features[:,1::2]
    changed = make_context(raw*p,b.raw_features*0,b.base*0,b.rows,state.config,
        target.units,b.offsets,b.anchor_domain,complex_features=raw*p)
    nn = state.model.direct[channels[0].band_id]
    np.testing.assert_allclose(predict_context(nn,changed),predict_context(nn,b)*p,atol=1e-13)


def test_origin_bias_lowenergy_and_current_zero_memory_nonzero(trained):
    pairs,_,_,on = trained
    target = pairs[-1].target
    zero = replace(target,iq=np.zeros_like(target.iq))
    for kind in KINDS:
        state = state_for(on,kind)
        np.testing.assert_array_equal(apply(zero,state,kind=kind).iq,0)
        with pytest.raises(ValueError,match='zero.response'):
            # Refit config is required: isolated context tests exercise assumption below.
            make_context(np.zeros((1,2),complex),np.zeros((1,4)),np.zeros(1,complex),np.array([2]),
                PhaseModelsConfig(phase_mode='on'),target.units,(0,-1),'test')
    c = PhaseModelsConfig(phase_mode='on',tau=1.,zero_response_assumed=True)
    b = make_context(np.array([[0j,1e-20j]]),np.array([[0.,0.,0.,1e-20]]),np.zeros(1,complex),
        np.array([3]),c,target.units,(0,-1),'test')
    assert b.phase.lowenergy[0] and b.phase.active_mask[0] and b.phase.anchor_index[0]==1
    nn = on['dvr'].model.experts[0]
    params = dict(nn.parameters);params['b2']=np.array([.5,-.4])
    biased = replace(nn,parameters=params)
    z = make_context(np.zeros((1,2),complex),np.zeros((1,4)),np.zeros(1,complex),np.array([3]),c,target.units,(0,-1),'test')
    np.testing.assert_array_equal(predict_context(biased,z),0)
    assert abs(predict_context(biased,b)[0])>0
    with pytest.raises(ValueError,match='Invalid ON'):
        make_context(np.zeros((1,2),complex),np.zeros((1,4)),np.ones(1,complex),np.array([3]),c,target.units,(0,-1),'test')


def test_test_teacher_leakage_and_frozen_fit_stats(trained):
    pairs,split,off,on = trained
    changed = []
    for p in pairs:
        if p.target.record_id in split['test']:
            p=replace(p,target=replace(p.target,iq=100*p.target.iq),reference_drive=replace(p.reference_drive,iq=200*p.reference_drive.iq))
        changed.append(p)
    for family in off:
        refit = fit(changed,off[family].model,split=split,config=on[family].config)
        for a,b in zip(refit.networks(),on[family].networks()):
            np.testing.assert_array_equal(a.feature_mean,b.feature_mean)
            np.testing.assert_array_equal(a.feature_rms,b.feature_rms)
            assert a.label_rms==b.label_rms and a.audit==b.audit
            for key in a.parameters:np.testing.assert_array_equal(a.parameters[key],b.parameters[key])
    # Validation teacher can affect checkpoint, never train-only statistics or raw anchor.
    changed = [replace(p,reference_drive=replace(p.reference_drive,iq=.9*p.reference_drive.iq))
               if p.target.record_id in split['validation'] else p for p in pairs]
    refit = fit(changed,off['dvr'].model,split=split,config=on['dvr'].config)
    for a,b in zip(refit.networks(),on['dvr'].networks()):
        np.testing.assert_array_equal(a.feature_mean,b.feature_mean)
        np.testing.assert_array_equal(a.feature_rms,b.feature_rms)
    assert refit.model.boundaries==on['dvr'].model.boundaries
    p = pairs[-1]
    np.testing.assert_array_equal(contexts(p.target,refit,kind='vii')[0].phase.q,
                                  contexts(p.target,on['dvr'],kind='vii')[0].phase.q)


def test_group_split_origin_boundaries_and_archive_corruption(trained,tmp_path):
    pairs,split,off,on = trained
    p=pairs[-1]
    changed=list(pairs)
    changed[-1]=replace(p,target=replace(p.target,waveform_id=pairs[0].target.waveform_id),
        reference_drive=replace(p.reference_drive,waveform_id=pairs[0].target.waveform_id))
    with pytest.raises(ValueError,match='leakage'):fit(changed,off['dvr'].model,split=split,config=on['dvr'].config)
    with pytest.raises(ValueError,match='OFF'):fit(pairs,on['dvr'].model,split=split,config=on['dvr'].config)
    target=replace(p.target,valid_start=5,valid_stop=500)
    for kind in KINDS:
        out=apply(target,state_for(on,kind),kind=kind)
        assert out.sample_indices[0]>=5 and out.sample_indices[-1]<500
    path=save_state(on['dvr'],tmp_path/'candidate.npz')
    modelpath=path.with_suffix('.model.npz')
    with np.load(modelpath,allow_pickle=False) as a:arrays={k:a[k].copy() for k in a.files}
    arrays['iii_b2'][0]+=.1
    np.savez(modelpath,**arrays)
    with pytest.raises(ValueError,match='integrity'):load_state(path)
    native=cm.save_state(off['carrier'].model,tmp_path/'legacy.npz')
    with pytest.raises(ValueError,match='legacy|migration'):load_state(native)


def test_actual_current_zero_memory_and_frozen_apply_stats(trained):
    pairs,_,_,on=trained
    target=pairs[-1].target
    common=apply(target,on['dvr'],kind='vii').sample_indices
    n=int(common[np.argmin(abs(target.iq[common]))])
    x=target.iq.copy();x[n]=0
    changed=replace(target,iq=x)
    for kind in KINDS:
        state=state_for(on,kind)
        snapshot=[a.tobytes() for nn in state.networks() for a in
            (nn.feature_mean,nn.feature_rms,*nn.parameters.values())]
        out=apply(changed,state,kind=kind)
        assert np.any(out.iq!=0)
        if kind!='ix':
            b=contexts(changed,state,kind=kind)[0]
            i=np.flatnonzero(b.rows==n)[0]
            assert b.phase.active_mask[i] and b.phase.anchor_index[i]!=0
        assert snapshot==[a.tobytes() for nn in state.networks() for a in
            (nn.feature_mean,nn.feature_rms,*nn.parameters.values())]
    # Routing stays exactly the original raw-envelope hard route, no canonical re-routing.
    from dvr_basis import route
    out=apply(changed,on['dvr'],kind='x')
    np.testing.assert_array_equal(out.audit['hard_route_owners'],route(abs(x[out.sample_indices]),on['dvr'].model.boundaries))


def test_all_models_origin_with_injected_nn_bias_and_checkpoint_selection(trained):
    pairs,_,_,on=trained
    zero=replace(pairs[-1].target,iq=np.zeros_like(pairs[-1].target.iq))
    def biased(nn):
        params=dict(nn.parameters);params['b2']=np.array([.5,-.4])
        return replace(nn,parameters=params)
    c=on['carrier']
    c=replace(c,model=replace(c.model,residual=biased(c.model.residual),direct={k:biased(v) for k,v in c.model.direct.items()}))
    d=on['dvr']
    d=replace(d,model=replace(d.model,residuals={k:biased(v) for k,v in d.model.residuals.items()},
        experts=tuple(biased(v) for v in d.model.experts)))
    for kind in KINDS:
        np.testing.assert_array_equal(apply(zero,c if kind in ('v','ix') else d,kind=kind).iq,0)
    for family,state in on.items():
        for nn in state.networks():
            trace=nn.audit['trace'];best=trace[0]['validation_loss'];epoch=0
            for row in trace[1:]:
                if row['validation_loss']<best-state.model.config.min_delta:
                    best,epoch=row['validation_loss'],row['epoch']
            assert nn.audit['selected_epoch']==epoch
