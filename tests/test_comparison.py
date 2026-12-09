"""Integration targets reuse the one default notebook run; ON checks two adapters."""
from dataclasses import replace
import hashlib
import inspect
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import comparison as c
from ilc_storage import load_record, iter_records
from model_a_storage import _decode
from package_project import saved_reference


IDS=('i','ii','iii','iv','v','vi','vii','viii','ix','x')


def test_small_registry_exact_ten_and_default_off():
    assert tuple(s.model_id for s in c.REGISTRY)==IDS
    assert len({s.model_id for s in c.REGISTRY})==10
    assert c.Settings().phase_mode=='off'
    assert [s.model_id for s in c.REGISTRY if s.phase_applicable]==['ii','iii','iv','v','vii','ix','x']
    assert 'fixed' in c.REGISTRY[7].training and 'no Adam' in c.REGISTRY[7].training
    assert c.REGISTRY[6].native_kind=='vii'
    assert 'teacher' not in inspect.signature(c.Candidate.apply).parameters


def test_small_intersection_is_actual_no_padding():
    pred={k:SimpleNamespace(sample_indices=np.arange(a,b)) for k,a,b in [('a',2,14),('b',5,11),('ILC',0,16)]}
    teacher=SimpleNamespace(reference_drive=SimpleNamespace(valid_start=0,valid_stop=16))
    np.testing.assert_array_equal(c.common_indices(pred,teacher),np.arange(5,11))
    pred['bad']=SimpleNamespace(sample_indices=np.arange(20,25))
    with pytest.raises(ValueError,match='Empty'):c.common_indices(pred,teacher)


@pytest.mark.parametrize('kwargs',[dict(rx_samples=513),dict(rx_sample_rate_hz=2e6),
    dict(source='measured_PA'),dict(waveforms=4),dict(alignment='fractional'),dict(fractional_manifest='frozen.json'),
    dict(phase_mode='adaptive'),dict(peak_limit=None),dict(plant_gain_real=3.)])
def test_configuration_failclosed(kwargs):
    with pytest.raises((ValueError,TypeError,NotImplementedError)):c.Settings(**kwargs)


@pytest.fixture(scope='module')
def evidence(tmp_path_factory):
    directory=Path(__file__).resolve().parents[1]/'results/a23bfc439e50434fb23cfd17890f2f0d'
    summary,settings,pairs,candidates=c.load_run(directory)
    # Frozen run producer version, not the subsequently amended archive reader.
    assert summary['source_sha256']=='da753dfcb0fefb35ac52d47d4d9ce52ca31adce80f5915c0297fc66b1f6163a1'
    return directory,summary,settings,pairs,candidates


def restored_teacher(evidence,index):
    directory,summary,_,pairs,_=evidence
    pair=pairs[index];item=summary['dataset_index'][index];audit=item['ilc']
    result=SimpleNamespace(status=audit['status'],selected_drive=pair.reference_drive,
        accepted_observations=audit['accepted'],measurement_attempts=audit['attempts'],
        observation_cost_spent=audit['cost'],trajectory_id=audit['trajectory_id'])
    return c.MockILCTeacher(pair,result,item['adapter'])


def test_all_models_actual_fit_apply_same_common_rows_and_counts(evidence):
    directory,summary,settings,pairs,candidates=evidence
    assert summary['registry_model_count']==summary['successful_model_count']==10
    assert summary['successful_model_ids']==list(IDS)
    assert set(summary['aggregate_test'])=={*IDS,'ILC'}
    assert set(row['family'] for row in summary['fit_calls'])=={'dvr','ii','carrier','A'}
    assert all(row['actual_fit_returned'] for row in summary['fit_calls'])
    for value in summary['comparisons']:
        assert value['all_ten_and_ilc_common_intersection']
        assert value['prediction_success_count']==value['evaluation_success_count']==10
        assert not value['failures'] and not value['padding']
        assert {a['model_id'] for a in value['actual_apply_calls']}==set(IDS)
        assert all(a['actual_apply_returned'] and a['loaded_prediction_exact'] and not a['teacher_argument'] for a in value['actual_apply_calls'])
        rows=np.array(value['sample_indices'])
        masks=value['original_masks']
        expected=np.array(masks['ILC'])
        for model in IDS:expected=np.intersect1d(expected,np.array(masks[model]))
        np.testing.assert_array_equal(rows,expected)
        pair=next(p for p in pairs if p.target.record_id==value['target_id'])
        for name,candidate in candidates.items():
            prediction=candidate.apply(pair.target)
            saved=directory/'evaluation'/pair.target.waveform_id/f'{name}-evaluation.npz'
            with np.load(saved,allow_pickle=False) as data:
                np.testing.assert_array_equal(data['sample_indices'],rows)
                np.testing.assert_array_equal(data['drive'],prediction.iq[np.searchsorted(prediction.sample_indices,rows)])
                np.testing.assert_allclose(data['observed'],settings.gain*data['drive'],atol=0)


def test_ilc_is_actual_observed_teacher_and_feedback_cost_separate(evidence):
    directory,summary,_,pairs,_=evidence
    assert len(pairs)==8
    total=0
    for index,pair in enumerate(pairs):
        item=summary['dataset_index'][index];teacher=restored_teacher(evidence,index)
        journal=saved_reference(item['ilc']['history']).parent
        adapted=c.adapt_mock_ilc(pair.target,teacher.result,journal)
        assert adapted.pair.teacher_kind=='synthetic_teacher'
        assert adapted.pair.reference_drive.provenance=='mock'
        assert adapted.audit['teacher_origin']=='actual_selected_accepted_mock_ILC_drive'
        assert adapted.pair.reference_drive.record_id==item['ilc']['selected_drive_id']
        assert item['ilc']['status']=='converged' and item['ilc']['attempts']>1
        assert pair.target.ilc_trajectory_id==pair.reference_drive.ilc_trajectory_id
        assert not np.array_equal(pair.target.iq,pair.reference_drive.iq)
        records=list(iter_records(journal))
        assert any(r.record_id==adapted.audit['selected_observation_id'] for r in records)
        total+=item['ilc']['attempts']
    assert total==summary['observation_costs']['total_ilc_attempts']
    costs=summary['observation_costs']
    assert costs['per_partition']['test']>0 and costs['test_ILC_adaptation_is_NOT_zero_feedback']
    for value in summary['comparisons']:
        assert value['scores']['ILC']['feedback_observations_for_test_adaptation']>0
        for name in IDS:assert value['scores'][name]['feedback_observations_for_test_adaptation']==0
    assert summary['model_test_adaptation_feedback']==0
    # An unobserved/wrong IQ cannot be relabelled as the selected ILC teacher.
    teacher=restored_teacher(evidence,0)
    bad=SimpleNamespace(**vars(teacher.result))
    bad.selected_drive=replace(bad.selected_drive,iq=bad.selected_drive.iq+.01)
    with pytest.raises(ValueError,match='Selected teacher'):
        c.adapt_mock_ilc(pairs[0].target,bad,saved_reference(summary['dataset_index'][0]['ilc']['history']).parent)


def test_fresh_corresponding_output_and_artifact_readback(evidence):
    directory,summary,settings,_,_=evidence
    ledger=summary['callback_ledger']
    assert len({row['observation_id'] for row in ledger})==len(ledger)
    evaluation=[row for row in ledger if row['purpose'].startswith('fresh_evaluation:')]
    assert len(evaluation)==summary['observation_costs']['fresh_evaluation_calls']
    assert {row['purpose'] for row in evaluation}=={f'fresh_evaluation:{n}' for n in (*IDS,'ILC')}
    for value in summary['comparisons']:
        path=directory/'evaluation'/value['waveform_id']/'records'
        for name,metric in value['scores'].items():
            drive=load_record(path/metric['record_references']['drive'])
            observed=load_record(path/metric['record_references']['observed'])
            assert observed.corresponding_drive_id==drive.record_id==metric['corresponding_drive_id']
            np.testing.assert_array_equal(observed.iq,settings.gain*drive.iq)
            matches=[row for row in evaluation if row['drive_id']==drive.record_id]
            assert len(matches)==1 and matches[0]['drive_sha256']==c.digest_iq(drive.iq)
            assert metric['measured_aclr'] is None and metric['evm'] is None
            assert metric['measured_aclr_reason'] and metric['evm_reason']
            assert all(v['method']=='fft_periodogram_not_FSW' for v in metric['fft_band_estimates'].values())
    assert (directory/'comparison.png').is_file() and (directory/'toy-spectrum-am.png').is_file()
    assert summary['nonpickle_roundtrip_checked'] and summary['raw_unchanged']
    assert not summary['real_measured_data_present']


def test_frozen_split_training_cost_and_no_test_fit(evidence):
    _,summary,_,pairs,candidates=evidence
    test_ids=set(summary['split']['test'])
    for row in summary['fit_calls']:
        assert not set(row['train_front_ids']) & test_ids
        assert not set(row['train_residual_ids']) & test_ids
        assert row['test_used_for_selection'] is False
    assert summary['model_A_smoke_seed_count']==1
    assert summary['model_A_original_five_seed_evidence_not_replaced']
    assert not summary['test_used_for_model_or_epoch_or_mode_selection']
    assert all(n['rank_reason'] for k,n in summary['complexity'].items() if k in ('ix','x'))
    for part in c.PARTS:
        assert len(summary['split'][part])==4  # two independent target/drive pairs
    expected=set()
    for p in pairs:
        assert p.target.ilc_trajectory_id not in expected
        expected.add(p.target.ilc_trajectory_id)
    for model in ('i','ii','v','vi','viii'):
        assert summary['complexity'][model]['ranks']


def test_failure_is_explicit_no_success_count_or_mask_inflation(evidence,tmp_path):
    _,summary,settings,pairs,candidates=evidence
    index=next(i for i,p in enumerate(pairs) if p.target.record_id in summary['split']['test'])
    class Rejected:
        def apply(self,target):raise ValueError('controlled band/provenance rejection before valid mask')
    failed=dict(candidates,v=Rejected())
    plant=c.ToyPlant(settings)
    value,_=c.evaluate_waveform(restored_teacher(evidence,index),failed,settings,plant,tmp_path)
    assert value['registry_model_count']==10
    assert value['prediction_success_count']==value['evaluation_success_count']==9
    assert value['all_ten_and_ilc_common_intersection'] is False
    assert 'subset' in value['common_scope']
    assert value['failures']['v']['stage']=='apply'
    assert value['failures']['v']['sample_indices'] is None
    assert 'band/provenance' in value['failures']['v']['reason']
    assert 'v' not in value['scores'] and value['samples']<=settings.tx_samples


def test_limits_block_before_observation_and_no_synthetic_fallback(evidence):
    _,summary,settings,pairs,candidates=evidence
    target=next(p.target for p in pairs if p.target.record_id in summary['split']['test'])
    limited=replace(candidates['viii'],settings=replace(settings,peak_limit=1e-8,rms_limit=1e-8))
    with pytest.raises(ValueError,match='limit'):limited.apply(target)
    plant=c.ToyPlant(settings)
    drive=replace(target,role='drive',record_id='unsafe-explicit-drive',iq=100*target.iq)
    with pytest.raises(ValueError,match='limit'):plant.observe(drive,purpose='negative_safety_test')
    assert not plant.calls
    with pytest.raises(ValueError,match='synthetic fallback'):c.Settings(source='measured_PA')


def test_on_only_two_targeted_adapter_paths_and_mode_lock(evidence,tmp_path):
    _,summary,settings,pairs,_=evidence
    on_settings=replace(settings,phase_mode='on')
    candidates,fit=c.fit_candidates(pairs,summary['split'],on_settings,model_ids=('ii','v'))
    assert set(candidates)=={'ii','v'} and not fit['fit_failures']
    assert {row['family'] for row in fit['fit_calls']}=={'ii','carrier'}
    assert all(candidate.state.config.phase_mode=='on' for candidate in candidates.values())
    paths=c.save_families(fit['states'],tmp_path/'on-models')
    loaded=c.load_families(paths,'on')
    target=next(p.target for p in pairs if p.target.record_id in summary['split']['test'])
    for name,candidate in candidates.items():
        before=[a.tobytes() for a in (candidate.state.nn.feature_mean,candidate.state.nn.feature_rms)] if name=='ii' else [n.feature_mean.tobytes() for n in candidate.state.networks()]
        pred=candidate.apply(target)
        restored=c.Candidate(candidate.spec,loaded[candidate.spec.family],on_settings)
        np.testing.assert_array_equal(restored.apply(target).iq,pred.iq)
        after=[a.tobytes() for a in (candidate.state.nn.feature_mean,candidate.state.nn.feature_rms)] if name=='ii' else [n.feature_mean.tobytes() for n in candidate.state.networks()]
        assert before==after
        wrong=c.Candidate(candidate.spec,candidate.state,settings)
        with pytest.raises(ValueError,match='mode'):wrong.apply(target)
    with pytest.raises(ValueError,match='mode'):c.load_families(paths,'off')


@pytest.fixture(scope='module')
def workflow_evidence():
    root=Path(__file__).resolve().parents[1]
    directory=root/'results/bb27af22696e44069e8d686c176a0c8c'
    value=json.loads((directory/'workflow.json').read_text())
    assert value['workflow_source_sha256']=='d81df596d684eb35e42cf0b17b6c533366d9f269a7437a017182425e5ea72f9b'
    return directory,value


def test_workflow_actual_mock_sg_sa_gate_export_and_distinct_role(workflow_evidence,evidence):
    from waveform_io import read_bin, read_wv, read_mat, MatSelection
    from dpd_common import BinFormat
    directory,value=workflow_evidence
    _,summary,settings,_,_=evidence
    assert value['comparison_registry_count']==value['comparison_success_count']==10
    assert value['comparison_results_unchanged'] and value['real_transports']=='disabled'
    assert summary['observation_costs']['callbacks_total']==110
    assert value['tx']['tx_count']==1 and value['power']['status']=='CLEAR'
    assert [row['event'] for row in value['sg_trace']]==['request','configure','readback','ready','pretx','readback','mock_tx']
    assert value['sa_trace'][-1]['event']=='mock_acquire_dump_readback'
    audit=value['frame_audit'];samples=audit['new_frame_samples']
    assert audit['source_phase_mode']=='off' and audit['source_registry']['native_kind']=='ii'
    assert audit['source_DVR_provenance']['applicable'] is False
    assert audit['SG_input']['source']=='actual re-read export BIN'
    assert audit['SG_input']['IQ_exactly_equal_to_candidate']
    assert hashlib.sha256(saved_reference(audit['source_model_archive']).read_bytes()).hexdigest()==audit['source_model_archive_sha256']
    sidecar=json.loads((directory/'candidate-export-sidecar.json').read_text())
    assert sidecar==audit
    assert not audit['raw_reference_relabelled'] and not audit['padding'] and not audit['IQ_scaled']
    assert samples==len(audit['source_sample_indices'])==254
    assert audit['new_frame_time_origin_seconds']==0
    assert audit['source_time_origin_seconds']==audit['source_sample_indices'][0]/settings.tx_sample_rate_hz
    fmt=BinFormat('float64','big','QI')
    exported=read_bin(directory/'candidate-export.bin',fmt=fmt,expected_samples=samples,sample_rate_hz=1e6)
    echo=read_bin(directory/'sa-echo.bin',fmt=fmt,expected_samples=samples,sample_rate_hz=1e6)
    np.testing.assert_array_equal(echo.iq,exported.iq)
    frame_reference=value['records'][audit['new_frame_record_id']]
    frame=load_record(directory/'export-records'/frame_reference)
    assert frame.source_format=='bin' and saved_reference(frame.source_path)==directory/'candidate-export.bin'
    np.testing.assert_array_equal(frame.iq,exported.iq)
    matlab=read_mat(directory/'candidate-export.mat',selection=MatSelection(shape='column',complex_variable='drive_iq',sample_rate_variable='sample_rate_hz'))
    np.testing.assert_array_equal(matlab.iq,exported.iq)
    wv=read_wv(directory/'candidate-export.wv')
    assert len(wv.iq)==samples and value['export']['wv_component_error']<=.5/32768
    with np.load(saved_reference(audit['source_path']),allow_pickle=False) as data:
        np.testing.assert_array_equal(exported.iq,data['drive'])
        assert not np.array_equal(echo.iq,data['observed'])
    assert value['sa_echo_aclr']['method']=='fft_periodogram_not_FSW'
    assert 'NOT toy PA' in value['sa_role']
    assert value['sa_dump']['readback_verified'] and value['toy_and_echo_outputs_different']
    for case in value['negative_cases']:
        assert case['tx_count']==0
        if case['case']=='missing_pa_peak_limit':
            assert case['configure_count']==0 and case['control_trace']==[]
        else:
            assert case['power']['latched'] and case['power']['off_verified']
            assert len(case['control_trace'])==1
            assert case['control_trace'][0]['channel']=='CH3' and case['control_trace'][0]['action']=='OFF'


def test_workflow_frozen_fractional_manifest_is_independent_not_ilc(workflow_evidence):
    import alignment
    directory,value=workflow_evidence
    section=value['fractional']
    manifest=alignment.load_manifest(saved_reference(section['manifest_path']))
    assert manifest.basis=='calibration' and manifest.version=='fixed-fractional-complex-v2'
    assert abs(manifest.lag_samples-.25)<2e-5
    assert section['independent_apply_score']['nmse_db'] < -85
    assert section['test_error_refit'] is False and section['integrated_ILC_fractional_supported'] is False
    assert not section['audit']['common_valid_mask']['padding'] and section['raw_unchanged']
    with np.load(directory/'fractional-independent-apply.npz',allow_pickle=False) as data:
        assert len(data['observed'])==len(data['raw_reference_indices'])
        assert data['raw_reference_indices'][0]>0 and data['raw_reference_indices'][-1]<767


@pytest.fixture
def relocation_bundle(tmp_path):
    import shutil
    from package_offline import COMPARISON
    project=Path(__file__).resolve().parents[1]
    source=project/'results'/Path(COMPARISON).name
    root=tmp_path/'relocated'
    run=root/COMPARISON
    run.mkdir(parents=True)
    for folder in ('dataset','models'):
        shutil.copytree(source/folder,run/folder)
    shutil.copy2(source/'comparison.json',run/'comparison.json')
    original=json.loads((source/'comparison.json').read_text())
    manifest=dict(schema='dpd-offline-delivery-v1',original_project_root=str(Path(original['output']).parents[3]),
        comparison_directory=COMPARISON,files={})
    for path in run.rglob('*'):
        if path.is_file():
            manifest['files'][path.relative_to(root).as_posix()]=dict(bytes=path.stat().st_size,
                sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    plan=root/'DELIVERY_MANIFEST.json'
    plan.write_text(json.dumps(manifest))
    return root,run,plan,manifest


def test_relocation_native_completed_load_and_provenance(relocation_bundle):
    root,run,plan,manifest=relocation_bundle
    before=(run/'comparison.json').read_bytes()
    summary,settings,pairs,candidates=c.load_run(run,relocation_manifest=plan)
    assert settings.phase_mode=='off' and set(candidates)==set(IDS) and len(pairs)==8
    resolved=c.resolve_saved_archives(run)
    assert all(path.is_relative_to(root) for path in resolved.values())
    assert summary['output']!=str(run)
    assert summary['model_archives']['ii']!=str(resolved['ii'])
    assert (run/'comparison.json').read_bytes()==before
    # Auto-discovered explicit bundle manifest uses the same native entrypoint.
    assert set(c.load_run(run)[3])==set(IDS)


@pytest.mark.parametrize('case',('external','traversal','dot','unlisted','companion','missing','hash',
    'file_symlink','parent_symlink','no_manifest','manifest_traversal','bad_hash'))
def test_relocation_rejects_unsafe_missing_and_hash_fallback(relocation_bundle,case):
    root,run,plan,manifest=relocation_bundle
    source=run/'comparison.json'
    summary=json.loads(source.read_text())
    model=(run/'models/ii.npz').relative_to(root).as_posix()
    if case=='external':summary['model_archives']['ii']='/not-in-declared-root/ii.npz'
    elif case=='traversal':summary['model_archives']['ii']=summary['model_archives']['ii'].replace('/models/','/models/../models/')
    elif case=='dot':summary['model_archives']['ii']=summary['model_archives']['ii'].replace('/models/','/models/./')
    elif case=='unlisted':del manifest['files'][model]
    elif case=='companion':del manifest['files'][(run/'models/ii.nn.front.npz').relative_to(root).as_posix()]
    elif case=='missing':(run/'models/ii.npz').unlink()
    elif case=='hash':
        with (run/'models/ii.npz').open('ab') as stream:stream.write(b'changed-copy-only')
    elif case=='file_symlink':
        (run/'models/ii.npz').unlink()
        (run/'models/ii.npz').symlink_to(Path(summary['model_archives']['ii']))
    elif case=='parent_symlink':
        link=root.parent/'bundle-link';link.symlink_to(root,target_is_directory=True)
        with pytest.raises(ValueError,match='symlink'):c.load_run(link/run.relative_to(root))
        return
    elif case=='no_manifest':
        plan.unlink()
        with pytest.raises(ValueError,match='manifest'):c.load_run(run)
        return
    elif case=='manifest_traversal':manifest['files']['../outside.npz']=dict(bytes=0,sha256='0'*64)
    elif case=='bad_hash':manifest['files'][model]['sha256']='NOT-A-SHA'
    if case in ('external','traversal','dot'):
        source.write_text(json.dumps(summary))
        manifest['files'][source.relative_to(root).as_posix()]=dict(bytes=source.stat().st_size,
            sha256=hashlib.sha256(source.read_bytes()).hexdigest())
    plan.write_text(json.dumps(manifest))
    with pytest.raises(ValueError):c.load_run(run,relocation_manifest=plan)


def test_relocation_preserved_identity_evidence_off(evidence):
    directory,summary,settings,pairs,candidates=evidence
    assert settings.phase_mode=='off' and len(candidates)==10
    assert c.resolve_saved_archives(directory)=={k:saved_reference(v) for k,v in summary['model_archives'].items()}
