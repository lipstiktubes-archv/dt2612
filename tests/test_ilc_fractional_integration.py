"""Regressions for raw capture -> frozen alignment -> real ILC update."""
from dataclasses import replace
import json
from pathlib import Path
import numpy as np
import pytest
from ilc import run_ilc, StopLatch
from ilc_observation import RawAcquisition, FrozenObservationAdapter, analytic_capture, calibrate_path
from ilc_demo import toy_inputs
from dpd_common import ExperimentConfig, DigitalLimits


def arguments(tmp_path, delay=.25, rx=480):
    n=512
    config,x,u=toy_inputs(samples=n,sample_rate_hz=1e6,amplitude=.1,seed=7)
    t=np.arange(n)
    # Continuous analytic multitone input, independent of correction FIR.
    x=replace(x,iq=.05*(np.exp(.12j*np.pi*t)+np.exp(-.22j*np.pi*t)))
    u=replace(u,iq=np.zeros(n,complex))
    plan=calibrate_path(x,delay=delay,gain=1.3+.2j)
    adapter=FrozenObservationAdapter(plan)
    calls=[]
    def measure(drive):
        calls.append(drive)
        return RawAcquisition(analytic_capture(drive,delay=delay,gain=1.3+.2j,
            pa_gain=.8+.1j,samples=rx,origin=9,acquisition_id=f'acq-{len(calls)}'),9)
    args=dict(target=x,initial_drive=u,measure=measure,
        update=lambda x,u,y,k:u.iq+(x.iq-y.iq),
        config=ExperimentConfig(n,1e6,rx,1e6,7),limits=DigitalLimits(1.,.5),
        max_iterations=16,max_seconds=60,max_observations=16,observation_cost=1,
        max_observation_cost=16,tolerance_mse=1e-8,worsening_factor=1.1,
        selection='best_observed',latch=StopLatch(),stop_requested=lambda:False,
        output_dir=tmp_path/'run',update_rule_id='fixed-error-step',observation_adapter=adapter)
    return args,calls


@pytest.mark.parametrize('delay',[.25,-.4,3.25,-2.4])
def test_fractional_actual_iterations_and_outside_preservation(tmp_path,delay):
    args,calls=arguments(tmp_path,delay)
    result=run_ilc(**args)
    assert result.status=='converged',result.reason
    assert 2<result.accepted_observations==len(calls)
    events=[json.loads(s) for s in Path(result.history_path).read_text().splitlines()]
    accepted=[e for e in events if e['kind']=='accepted_observation']
    assert accepted[-1]['mse']<accepted[0]['mse']*1e-5
    a,b=accepted[0]['alignment']['reference_interval']
    for drive in calls:
        np.testing.assert_array_equal(drive.iq[:a],args['initial_drive'].iq[:a])
        np.testing.assert_array_equal(drive.iq[b:],args['initial_drive'].iq[b:])
    assert all(e['alignment']['plan_sha256']==args['observation_adapter'].plan_sha256 for e in accepted)
    assert all(e['raw_observation']!=e['observation'] for e in accepted)
    assert result.selected_drive.record_id in [d.record_id for d in calls]


@pytest.mark.parametrize('bad',['drive','capture','rate','units','origin','support','mutation'])
def test_invalid_capture_never_teacher_or_next_measurement(tmp_path,bad):
    args,calls=arguments(tmp_path)
    original=args['measure']
    def measure(drive):
        raw=original(drive)
        r=raw.record
        if bad=='drive':r=replace(r,corresponding_drive_id='foreign')
        if bad=='capture':r=replace(r,capture_group_id='foreign')
        if bad=='rate':r=replace(r,sample_rate_hz=2e6)
        if bad=='units':r=replace(r,units='unknown')
        if bad=='support':r=replace(r,valid_start=220,valid_stop=240)
        if bad=='mutation':
            drive.iq.flags.writeable=True
            drive.iq[0]=.2
        return RawAcquisition(r,True if bad=='origin' else raw.time_origin_samples)
    args['measure']=measure
    result=run_ilc(**args)
    assert result.accepted_observations==0 and result.selected_drive is None
    assert len(calls)==1 and args['latch'].tripped


def test_plan_tamper_and_forbidden_refit(tmp_path):
    args,_=arguments(tmp_path)
    with pytest.raises(ValueError):
        FrozenObservationAdapter(args['observation_adapter'].plan,expected_sha256='0'*64)
    with pytest.raises(ValueError):
        calibrate_path(args['target'],delay=.25,gain=1.3+.2j,basis='test')


def test_shrinking_support_cannot_win_selection(tmp_path):
    args,calls=arguments(tmp_path)
    original=args['measure']
    def measure(drive):
        raw=original(drive)
        return raw if len(calls)==1 else RawAcquisition(replace(raw.record,valid_start=80),9)
    args['measure']=measure
    result=run_ilc(**args)
    assert len(calls)==2 and result.accepted_observations==1
    assert result.selected_drive.record_id==calls[0].record_id
    assert 'support' in result.reason.lower()
