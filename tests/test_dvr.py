"""DVR-principle hinge candidate, not original-paper DVR equivalence."""
from dataclasses import replace
import json
import numpy as np
import pytest
from dvr_basis import DVRConfig, fit_basis, transform, hinge, route, merge_boundaries
from joint_front import FrontConfig, design_blocks, combine, solve_front, predict_front
from dvr_models import DVRModelsConfig, fit, apply, save_state, load_state
from dvr_demo import synthetic_dataset
from dpd_common import DigitalLimits


LIMITS=DigitalLimits(3,2)


def data():return synthetic_dataset(samples=640,seed=73)


def config():return DVRModelsConfig(hidden_width=4,epochs=5,patience=3)


def test_exact_hinge_zero_boundary_continuity_phase_and_past():
    z=np.array([0,.2,.3,.3+1e-10,1],complex)*np.exp(.4j)
    expected=np.maximum(abs(z)-.3,0)*np.exp(.4j)
    np.testing.assert_allclose(hinge(z,.3),expected,atol=2e-16)
    np.testing.assert_array_equal(hinge(z,0),z)
    with np.errstate(divide='raise',invalid='raise'):
        assert np.all(np.isfinite(hinge(np.zeros(4,complex),.3)))
    pairs,_=data();r=pairs[0].target
    state=fit_basis([p.target for p in pairs[:2]],DVRConfig(min_waveforms=2))
    b=transform(r,state)
    rotated=transform(replace(r,iq=r.iq*np.exp(.73j)),state)
    np.testing.assert_allclose(rotated.matrix,b.matrix*np.exp(.73j),atol=1e-14)
    iq=np.zeros_like(r.iq);iq[0]=1
    past=transform(replace(r,iq=iq),state)
    assert past.matrix[0,0]==0 and past.matrix[0,len(state.knots[0])+1]!=0
    assert transform(replace(r,iq=np.zeros_like(iq)),state).matrix.max()==0
    assert state.provenance=='DVR-principle hinge candidate; NOT original-paper equivalence'


def test_positive_internal_unique_train_only_knots_and_cross_candidate():
    pairs,_=data();train=[p.target for p in pairs[:2]]
    state=fit_basis(train,DVRConfig(quantiles=(.0,.3,.3,1.),cross_pairs=((0,1),),min_waveforms=2))
    assert all(0<b<state.training_max for knots in state.knots for b in knots)
    assert all(tuple(sorted(set(knots)))==knots for knots in state.knots)
    assert len(transform(train[0],state).labels)>len(state.config.delays)
    before=state.knots
    extrapolated=transform(replace(pairs[-1].target,iq=10*pairs[-1].target.iq),state)
    assert extrapolated.audit['above_training_max_fraction']>0 and extrapolated.audit['maximum_excess']>0
    assert state.knots==before
    assert state.audit['partition']=='train_front'


def test_hard_route_right_boundary_and_sparse_training_merge():
    np.testing.assert_array_equal(route(np.array([0,.2,.3,.4]),(.2,.3)),[0,1,2,2])
    records=[(np.array([.1,.1,.2,.2]),'a'),(np.array([.1,.1,.2,.2]),'b')]
    merged,audit=merge_boundaries((.15,.19),records,min_samples=2,min_waveforms=2)
    assert merged==(.19,)
    assert audit['removed_boundaries']
    with pytest.raises(ValueError):merge_boundaries((.15,),records[:1],min_samples=2,min_waveforms=2)


def test_same_row_joint_known_answer_rank_and_both_single_pass_orders():
    pairs,_=data();cfg=FrontConfig(ridge=0)
    dvr=fit_basis([p.target for p in pairs[:2]],cfg.dvr)
    p=pairs[0]
    blocks=design_blocks(p.target,cfg,dvr)
    assert blocks['c'].sample_indices[0]==129 and blocks['c'].sample_indices[-1]==511
    full=combine(tuple(blocks[k] for k in ('g','d','c')))
    teacher=p.reference_drive.iq.copy()
    coeff=np.random.default_rng(4).normal(size=full.matrix.shape[1])*.05
    teacher[full.sample_indices]=full.matrix@coeff
    pair=replace(p,reference_drive=replace(p.reference_drive,iq=teacher))
    for kind in ('g','d','i','g_then_d','d_then_g','vi'):
        state=solve_front([pair],cfg,dvr,kind=kind)
        prediction=predict_front(p.target,state)
        assert prediction.target_id==p.target.record_id
        np.testing.assert_array_equal(prediction.sample_indices,full.sample_indices)
        if kind=='vi':np.testing.assert_allclose(prediction.iq,teacher[full.sample_indices],atol=2e-10)
        if kind in ('g_then_d','d_then_g'):
            from model_a import solve_joint
            from joint_front import shared_design
            design,_=shared_design(p.target,cfg,dvr,kind,pair.reference_drive)
            first='g' if kind=='g_then_d' else 'd';width=len(blocks[first].labels)
            expected=solve_joint(design.matrix[:,:width],teacher[design.sample_indices],ridge=0)[0]
            np.testing.assert_array_equal(state.coefficients[:width],expected)
            assert state.audit['single_pass'] is True
            assert state.audit['stages'][1]['cross_block_proportional_excluded']
    joint=solve_front([pair],cfg,dvr,kind='i')
    assert joint.audit['stages'][0]['proportional_duplicates']
    gd=combine((blocks['g'],blocks['d']),sample_mask=full.sample_indices)
    exact_teacher=teacher.copy();exact_teacher[gd.sample_indices]=gd.matrix@coeff[:gd.matrix.shape[1]]
    exact_pair=replace(p,reference_drive=replace(p.reference_drive,iq=exact_teacher))
    exact_i=solve_front([exact_pair],cfg,dvr,kind='i')
    np.testing.assert_allclose(predict_front(p.target,exact_i).iq,exact_teacher[gd.sample_indices],atol=2e-10)
    cropped=combine((blocks['g'],blocks['d'],blocks['c']),teacher=replace(p.reference_drive,valid_start=200,valid_stop=450))
    np.testing.assert_array_equal(cropped.sample_indices,np.arange(200,450))
    with pytest.raises(ValueError):combine((blocks['g'],replace(blocks['d'],target_id='wrong')))
    with pytest.raises(ValueError):transform(p.target,dvr,sample_mask=np.array([0,2]))
    with pytest.raises(ValueError):combine((blocks['g'],),teacher=replace(p.reference_drive,waveform_id='wrong'))


def test_six_models_frozen_teacher_free_common_mask_archive(tmp_path):
    pairs,split=data();state=fit(pairs,config(),split=split,limits=LIMITS)
    p=pairs[-1];before=p.target.iq.tobytes()
    frozen={k:v.coefficients.tobytes() for k,v in state.fronts.items()}
    results={kind:apply(p.target,state,kind=kind) for kind in ('g','d','i','g_then_d','d_then_g','iii','iv','vi','vii','x')}
    rows=results['vi'].sample_indices
    assert rows[0]==130 and rows[-1]==511
    for out in results.values():
        np.testing.assert_array_equal(out.sample_indices,rows)
        assert out.audit['teacher_used'] is False
        assert out.safety['peak_digital']<=3
    np.testing.assert_array_equal(apply(p.target,state,kind='iv',residual_enabled=False).iq,results['i'].iq)
    np.testing.assert_array_equal(apply(p.target,state,kind='vii',residual_enabled=False).iq,results['vi'].iq)
    assert p.target.iq.tobytes()==before
    assert frozen=={k:v.coefficients.tobytes() for k,v in state.fronts.items()}
    for selected in state.audit['selection'].values():
        best=selected['trace'][0]['validation_loss'];epoch=0
        for row in selected['trace'][1:]:
            if row['validation_loss']<best-state.config.min_delta:best,epoch=row['validation_loss'],row['epoch']
        assert selected['selected_epoch']==epoch
    path=save_state(state,tmp_path/'state.npz');loaded=load_state(path)
    for k,out in results.items():np.testing.assert_array_equal(apply(p.target,loaded,kind=k).iq,out.iq)
    with np.load(path,allow_pickle=False) as archive:assert all(not archive[k].dtype.hasobject for k in archive.files)
    assert loaded.audit==state.audit
    json.dumps(results['x'].audit,allow_nan=False)
    with pytest.raises(ValueError):apply(replace(p.target,units='wrong'),state,kind='i')
    with pytest.raises(ValueError):apply(p.target,replace(state,limits=DigitalLimits(1e-6,1e-6)),kind='x')
    with pytest.raises(ValueError):apply(p.target,state,kind='paper-DVR')


@pytest.mark.parametrize('group',['waveform_id','capture_group_id','ilc_trajectory_id'])
def test_group_leakage_rejected(group):
    pairs,split=data()
    for i in (0,-1):
        p=pairs[i];pairs[i]=replace(p,target=replace(p.target,**{group:'shared'}),reference_drive=replace(p.reference_drive,**{group:'shared'}))
    with pytest.raises(ValueError,match='leakage'):fit(pairs,config(),split=split,limits=LIMITS)


def test_test_distribution_never_refits_knots_coefficients_or_nn_selection():
    pairs,split=data();a=fit(pairs,config(),split=split,limits=LIMITS)
    for i,p in enumerate(pairs):
        if p.target.record_id in split['test']:
            pairs[i]=replace(p,target=replace(p.target,iq=20*p.target.iq),reference_drive=replace(p.reference_drive,iq=30*p.reference_drive.iq))
    b=fit(pairs,config(),split=split,limits=LIMITS)
    assert a.dvr.knots==b.dvr.knots and a.boundaries==b.boundaries
    for k in a.fronts:np.testing.assert_array_equal(a.fronts[k].coefficients,b.fronts[k].coefficients)
    for k in a.residuals:np.testing.assert_array_equal(a.residuals[k].parameters['w2'],b.residuals[k].parameters['w2'])
    assert a.audit['selection']==b.audit['selection']


def test_sparse_expert_refused_no_untrained_zero_fallback():
    pairs,split=data()
    cfg=replace(config(),expert_min_waveforms=3)
    with pytest.raises(ValueError,match='waveform|expert|sparse'):fit(pairs,cfg,split=split,limits=LIMITS)


def test_capture_connected_records_do_not_count_as_independent_waveforms():
    pairs,_=data()
    train=[replace(p.target,capture_group_id='same-connected-bundle') for p in pairs[:2]]
    with pytest.raises(ValueError,match='waveforms|sparse'):fit_basis(train,DVRConfig(min_waveforms=2))


@pytest.mark.parametrize('bad',[dict(delays=(0,0)),dict(delays=(-1,)),dict(quantiles=(np.nan,)),
    dict(cross_pairs=((0,0),)),dict(min_samples=0)])
def test_invalid_basis_config(bad):
    with pytest.raises(ValueError):DVRConfig(**bad)


def test_invalid_finite_and_archive_corruption(tmp_path):
    pairs,split=data();state=fit(pairs,config(),split=split,limits=LIMITS)
    path=save_state(state,tmp_path/'state.npz')
    with np.load(path,allow_pickle=False) as saved:arrays={k:saved[k].copy() for k in saved.files}
    key=next(k for k in arrays if k.endswith('coefficients'));arrays[key].flat[0]+=1
    np.savez(path,**arrays)
    with pytest.raises(ValueError,match='integrity'):load_state(path)
    pairs[0].target.iq.setflags(write=True);pairs[0].target.iq[200]=np.nan
    with pytest.raises(ValueError):fit(pairs,config(),split=split,limits=LIMITS)
