"""One saved candidate export -> mock SG/SA/power; separate fixed calibration.

Never changes the ten-model PA comparison, runs ILC, or opens real transport.
All RF levels/path calibration/thresholds below are FICTIONAL mock fixtures.
"""
from dataclasses import dataclass, asdict, replace
from pathlib import Path
import uuid
import numpy as np
import comparison as c
from data_contract import IQRecord
from dpd_common import ExperimentConfig, BinFormat
from instruments import MockSG, MockSA, SGRequest, SARequest, setup_sg, setup_sa
from power_monitor import Device, Threshold, PowerPolicy, PowerMonitor, MockPowerTransport
from waveform_io import Waveform, write_bin, read_bin, write_wv, read_wv, MatSelection, write_mat, read_mat
import alignment


@dataclass(frozen=True)
class WorkflowSettings:
    model_id: str = 'ii'
    sg_frequency_hz: float = 1e9
    sg_rms_dbm: float = -20.
    path_gain_db: float = 10.
    uncertainty_db: float = 1.
    max_sg_rms_dbm: float = -10.
    max_sg_peak_dbm: float = -5.
    max_pa_rms_dbm: float = -5.
    max_pa_peak_dbm: float = 0.
    current_trip_a: float = 2.
    max_age_s: float = 1.
    poll_interval_s: float = .1
    response_budget_s: float = .2
    calibration_lag_samples: float = .25
    calibration_seed: int = 3
    independent_apply_seed: int = 32
    calibration_samples: int = 768
    calibration_bandwidth: float = .30
    evidence: str = 'FICTIONAL MOCK ONLY: not actual RF calibration, operating limits, addresses or hardware protection'


def _monitor(spec):
    roles=(('E3631A-Driver','E3631A','Driver Amp'),('E3631A-Peaking','E3631A','Peaking Amp'),
           ('E3632A-25V','E3632A','25V part user label'),('E3632A-20V','E3632A','20V part user label'),
           ('N6705C','N6705C','CH1 Carrier Amp; CH3 external drive Amp'))
    policy=PowerPolicy(tuple(Device(k,m,'mock:'+k,'mock://'+k,role) for k,m,role in roles),
        tuple(Threshold(k,spec.current_trip_a,'A','>') for k in ('E3632A-25V','E3632A-20V')),
        spec.max_age_s,spec.poll_interval_s,spec.response_budget_s,
        'UNKNOWN_block_SG_no_new_control',spec.evidence)
    return PowerMonitor(MockPowerTransport(policy),policy)


def _calibration_records(spec,seed,label):
    rng=np.random.default_rng(seed)
    frequencies=np.r_[[-.27,.27],rng.uniform(-.27,.27,19)]
    amplitudes=np.exp(1j*rng.uniform(-np.pi,np.pi,len(frequencies)))/np.sqrt(len(frequencies))
    t=np.arange(spec.calibration_samples)
    signal=lambda time: np.exp(2j*np.pi*np.outer(time,frequencies))@amplitudes
    gain=1.7*np.exp(.4j)
    common=dict(provenance='mock',waveform_id='calibration-only-'+label,capture_group_id='calibration-only-'+label,
        operating_point_id='analytic-not-PA',sample_rate_hz=1e6,units='digital_envelope',reference_plane='cal-reference',
        valid_start=0,valid_stop=len(t),alignment_rule_id='identity-v1',alignment_basis='none',delay_samples=0.,
        phase_rad=0.,applied_gain=1.,target_linear_gain=1.,normalization_history=(),source_format='analytic',
        source_path='synthetic://fractional-'+label,trigger_or_time='mock:'+label)
    reference=IQRecord(record_id=label+'-target',role='target',iq=signal(t),**common)
    drive=IQRecord(record_id=label+'-drive',role='drive',iq=signal(t),**common)
    observed=IQRecord(record_id=label+'-observed',role='observed_pa_output',
        iq=gain*signal(t-spec.calibration_lag_samples),corresponding_drive_id=drive.record_id,**common)
    return reference,observed,drive


def fractional_section(spec,output):
    """Independent calibration-only fit then frozen apply, never model test refit."""
    calibration=_calibration_records(spec,spec.calibration_seed,'calibration')
    independent=_calibration_records(spec,spec.independent_apply_seed,'independent-apply')
    raw_before=[c.digest_iq(r.iq) for r in (*calibration,*independent)]
    manifest=alignment.fit_calibration(calibration[0],calibration[1],manifest_id='comparison-independent-calibration',
        basis='calibration',pilot=(96,672),allowed_lags=(-5,5),min_samples=64,min_abs_gain=1e-8,
        min_correlation=.999,ambiguity_tolerance=1e-10,fractional_bandwidth=spec.calibration_bandwidth)
    path=output/'fixed-fractional-manifest.json'
    alignment.save_manifest(manifest,path)
    restored=alignment.load_manifest(path)
    assert restored==manifest
    aligned=alignment.apply(restored,*independent,output_id_prefix='independent-fixed-apply')
    score=c._energy_score(aligned.observed.iq,aligned.target.iq)
    assert abs(manifest.lag_samples-spec.calibration_lag_samples)<2e-5
    assert score['nmse_db'] < -85
    assert raw_before==[c.digest_iq(r.iq) for r in (*calibration,*independent)]
    journal=c.Journal(output/'fractional-records')
    references={r.record_id:journal.record(r) for r in (*calibration,*independent,aligned.target,aligned.observed,aligned.drive)}
    np.savez(output/'fractional-independent-apply.npz',target=aligned.target.iq,observed=aligned.observed.iq,
        raw_reference_indices=np.arange(*aligned.audit['reference_interval']))
    with np.load(output/'fractional-independent-apply.npz',allow_pickle=False) as data:
        np.testing.assert_array_equal(data['observed'],aligned.observed.iq)
    return dict(role='independent synthetic calibration diagnostic, NOT ten-model PA/ILC results',
        manifest_path=str(path),manifest=asdict(manifest),known_lag_samples=spec.calibration_lag_samples,
        independent_apply_score=score,audit=aligned.audit,raw_unchanged=True,records=references,
        integrated_ILC_fractional_supported=False,test_error_refit=False)


def run_followup(comparison_directory,*,spec=None,output_dir=None):
    spec=WorkflowSettings() if spec is None else spec
    if not isinstance(spec,WorkflowSettings) or spec.model_id!='ii':raise ValueError('One preregistered ii candidate only')
    if spec.calibration_samples!=768:raise ValueError('Fixed independent calibration support required')
    summary,settings,pairs,candidates=c.load_run(comparison_directory)
    archive_paths=c.resolve_saved_archives(comparison_directory)
    value=summary['comparisons'][0]
    target=next(p.target for p in pairs if p.target.record_id==value['target_id'])
    prediction=candidates[spec.model_id].apply(target)
    rows=np.asarray(value['sample_indices'])
    source=Path(comparison_directory)/'evaluation'/value['waveform_id']/f'{spec.model_id}-evaluation.npz'
    with np.load(source,allow_pickle=False) as data:
        iq=data['drive'].copy();source_toy_output=data['observed'].copy()
        np.testing.assert_array_equal(data['sample_indices'],rows)
    np.testing.assert_array_equal(iq,prediction.iq[np.searchsorted(prediction.sample_indices,rows)])
    raw_before={p.target.record_id:c.digest_iq(p.target.iq) for p in pairs}
    output=Path(output_dir) if output_dir is not None else Path(__file__).parent/'workflow-runs'/uuid.uuid4().hex
    output.mkdir(parents=True,exist_ok=False)
    # NEW finite playback frame, not relabelled raw reference or ILC teacher.
    frame=IQRecord(record_id='export-frame-'+spec.model_id+'-'+value['waveform_id'],role='drive',iq=iq,provenance='mock',
        waveform_id='export-frame-'+value['waveform_id'],capture_group_id='new-playback-frame',
        operating_point_id='FICTIONAL-mock-SG-not-PA',sample_rate_hz=settings.tx_sample_rate_hz,
        units='digital_envelope',reference_plane='mock-SG-digital-export',valid_start=0,valid_stop=len(iq),
        alignment_rule_id='identity-v1',alignment_basis='none',delay_samples=0.,phase_rad=0.,applied_gain=1.,
        target_linear_gain=1.,normalization_history=(),source_path=str(source.resolve()),source_format='npz-derived-new-frame',
        trigger_or_time='mock:new-playback-origin-zero')
    frame_audit=dict(source_model_id=spec.model_id,source_target_id=target.record_id,source_path=str(source.resolve()),
        source_phase_mode=settings.phase_mode,source_registry=asdict(candidates[spec.model_id].spec),
        source_DVR_provenance=dict(applicable=False,reason='Selected ii is GMP -> NN, not a DVR candidate'),
        source_model_archive=summary['model_archives'][candidates[spec.model_id].spec.family],
        source_model_archive_sha256=c.hashlib.sha256(Path(archive_paths[candidates[spec.model_id].spec.family]).read_bytes()).hexdigest(),
        source_sample_indices=rows.tolist(),source_time_origin_seconds=float(rows[0]/frame.sample_rate_hz),
        new_frame_time_origin_seconds=0.,new_frame_record_id=frame.record_id,new_frame_samples=len(iq),
        unit_declaration='Numeric identity digital-arbitrary -> digital_envelope for NEW fictional playback frame; NOT RF calibration',
        identity_scope='new finite playback frame ONLY; original reference/teacher alignment is unchanged',
        raw_reference_relabelled=False,IQ_scaled=False,padding=False,source_iq_sha256=c.digest_iq(iq))
    fmt=BinFormat('float64','big','QI')
    waveform=Waveform(frame.iq,frame.sample_rate_hz,frame_audit)
    exported=write_bin(waveform,output/'candidate-export.bin',fmt=fmt)
    back=read_bin(output/'candidate-export.bin',fmt=fmt,expected_samples=len(iq),sample_rate_hz=frame.sample_rate_hz)
    np.testing.assert_array_equal(back.iq,iq)
    frame=replace(frame,iq=back.iq,source_path=back.source_path,source_format='bin')
    frame_audit['SG_input']=dict(source='actual re-read export BIN',path=back.source_path,
        metadata=back.metadata,IQ_exactly_equal_to_candidate=True)
    c.write_json(output/'candidate-export-sidecar.json',frame_audit)
    selection=MatSelection(shape='column',complex_variable='drive_iq',sample_rate_variable='sample_rate_hz')
    matlab=write_mat(waveform,output/'candidate-export.mat',selection=selection,compression=True,endian='little')
    np.testing.assert_array_equal(read_mat(output/'candidate-export.mat',selection=selection).iq,iq)
    wv=write_wv(waveform,output/'candidate-export.wv',level_offs=(0.,0.),rounding='nearest_ties_even')
    decoded=read_wv(output/'candidate-export.wv')
    component_error=float(max(np.max(abs(decoded.iq.real-iq.real)),np.max(abs(decoded.iq.imag-iq.imag))))
    assert component_error<=wv['quantization']['component_error_bound']
    config=ExperimentConfig(len(iq),frame.sample_rate_hz,len(iq),frame.sample_rate_hz,settings.nn_seed)
    request=SGRequest(config,settings.limits,spec.sg_frequency_hz,spec.sg_rms_dbm,'waveform_average_power_dbm',
        spec.evidence,spec.path_gain_db,spec.uncertainty_db,spec.evidence,'FICTIONAL-PA-input',
        spec.max_sg_rms_dbm,spec.max_sg_peak_dbm,spec.max_pa_rms_dbm,spec.max_pa_peak_dbm,.01,0.)
    monitor=_monitor(spec);sg=MockSG('mock://comparison-sg','comparison-SG-session')
    setup=setup_sg(sg,frame,request,monitor=monitor,now=0.)
    setup_readback=sg.readback()
    tx=sg.transmit(frame,now=.1)
    sa=MockSA('mock://comparison-sa','comparison-SA-session')
    sa_request=SARequest(len(iq),frame.sample_rate_hz,0.,(-500e3,500e3),(-210e3,-150e3),
        (-270e3,-210e3),(-150e3,-90e3),1024,'hann_periodic')
    sa_setup=setup_sa(sa,sa_request)
    capture=sa.acquire(sg,output/'sa-echo.bin',fmt=fmt)
    echo=read_bin(output/'sa-echo.bin',fmt=fmt,expected_samples=len(iq),sample_rate_hz=frame.sample_rate_hz)
    np.testing.assert_array_equal(echo.iq,iq)
    np.testing.assert_array_equal(capture['record'].iq,echo.iq)
    assert capture['record'].corresponding_drive_id==frame.record_id
    assert not np.array_equal(echo.iq,source_toy_output)
    negative=[]
    for sensor in ('E3632A-25V','E3632A-20V'):
        trip_monitor=_monitor(spec);trip_sg=MockSG('mock://trip-'+sensor,'trip-'+sensor)
        setup_sg(trip_sg,frame,request,monitor=trip_monitor,now=0.)
        trip_monitor.transport.simulate_reading(sensor,current=3.)
        try:trip_sg.transmit(frame,now=.1)
        except ValueError as exc:error=str(exc)
        else:raise AssertionError('Power trip allowed TX')
        assert trip_sg.tx_count==0 and trip_monitor.snapshot['off_verified']
        assert trip_monitor.control_trace==[dict(device_id='N6705C',channel='CH3',action='OFF',time=.1)]
        assert trip_monitor.transport.output_state('CH1') is True
        assert trip_monitor.transport.output_state('CH3') is False
        negative.append(dict(case=sensor,tx_count=trip_sg.tx_count,error=error,power=trip_monitor.snapshot,
            control_trace=trip_monitor.control_trace,sg_trace=trip_sg.trace))
    missing_sg=MockSG('mock://missing-limit','missing-limit');missing_monitor=_monitor(spec)
    try:setup_sg(missing_sg,frame,replace(request,max_pa_peak_dbm=None),monitor=missing_monitor,now=0.)
    except ValueError as exc:missing_error=str(exc)
    else:raise AssertionError('Missing limit allowed setup')
    assert missing_sg.tx_count==missing_sg.configure_count==0 and not missing_monitor.control_trace
    negative.append(dict(case='missing_pa_peak_limit',error=missing_error,tx_count=missing_sg.tx_count,
        configure_count=missing_sg.configure_count,control_trace=missing_monitor.control_trace))
    journal=c.Journal(output/'export-records')
    record_refs={r.record_id:journal.record(r) for r in (frame,capture['record'])}
    assert raw_before=={p.target.record_id:c.digest_iq(p.target.iq) for p in pairs}
    result=dict(schema='comparison-mock-workflow-v1',output=str(output.resolve()),settings=asdict(spec),
        workflow_source_sha256=c.hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        comparison_source=str(Path(comparison_directory).resolve()),comparison_registry_count=summary['registry_model_count'],
        comparison_success_count=summary['successful_model_count'],comparison_results_unchanged=True,
        comparison_source_sha256=summary['source_sha256'],real_transports='disabled',frame_audit=frame_audit,
        export=dict(bin=exported,mat=matlab,wv=wv,wv_component_error=component_error),sg_setup=setup,
        sg_readback=setup_readback,tx=tx,sg_trace=sg.trace,power_policy=asdict(monitor.policy),
        power=monitor.snapshot,sa_setup=sa_setup,sa_trace=sa.trace,sa_dump=capture['dump'],sa_echo_aclr=capture['aclr'],
        sa_role='SG echo, NOT toy PA output and NOT FSW measured ACLR; excluded from comparison NMSE/table',
        toy_and_echo_outputs_different=True,records=record_refs,negative_cases=negative,
        fractional=fractional_section(spec,output),raw_unchanged=True)
    c.write_json(output/'workflow.json',result)
    import json
    saved=json.loads((output/'workflow.json').read_text())
    assert saved['tx']['tx_count']==1 and saved['sa_dump']['readback_verified']
    assert all(case['tx_count']==0 for case in saved['negative_cases'])
    c.write_json(Path(__file__).parent/'latest-final-workflow.json',dict(output=str(output.resolve())))
    return result
