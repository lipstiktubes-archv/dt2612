"""Public ProtectionGate adapter and the same safe fractional ILC mock entrypoint.

No network, instrument sessions, supply ON, or real RF operations occur here.
Mock settings/thresholds are fictional; real operation needs explicit session
configuration, confirmed instrument models, calibrated levels and user approval.
"""
from dataclasses import dataclass, replace, asdict
import json
from pathlib import Path
import numpy as np
from protection import ProtectionGate
from power_monitor import demo_monitor
from ilc import run_ilc, StopLatch
from ilc_demo import toy_inputs
from ilc_observation import FrozenObservationAdapter, RawAcquisition, analytic_capture, calibrate_path
from alignment import save_manifest
from dpd_common import DigitalLimits, ExperimentConfig
from ilc_storage import write_json
from instruments import MockSG, SGRequest, setup_sg, power_budget


@dataclass(frozen=True)
class GateDecision:
    allowed: bool
    reason: str
    snapshot_json: str


class ILCProtectionAdapter:
    """Only immutable IDs enter; only detached serialized snapshots leave.

    require_clear is PUBLIC and performs a fresh poll on every ILC boundary.
    Concrete SG additionally holds the same gate's transaction permit through TX.
    """
    def __init__(self, gate, *, configuration_error=None):
        if type(gate) is not ProtectionGate:
            raise ValueError('Concrete public ProtectionGate required')
        self.__gate=gate
        self.__configuration_error=configuration_error

    def check(self, *, stage, drive_id, acquisition_id=None):
        try:
            decision=self.__gate.check(stage=stage,drive_id=drive_id,acquisition_id=acquisition_id)
            state=self.__gate.snapshot
            if not decision.allowed:
                reason=decision.reason
                if decision.off_error:
                    reason+=f'; OFF confirmation failed: {decision.off_error}'
                return GateDecision(False,reason,json.dumps(state,sort_keys=True,allow_nan=False))
            if self.__configuration_error:
                return GateDecision(False,self.__configuration_error,json.dumps(state,sort_keys=True,allow_nan=False))
            return GateDecision(True,'CLEAR',json.dumps(state,sort_keys=True,allow_nan=False))
        except Exception as exc:
            state=self.__gate.snapshot
            reason=str(state.get('gate_reason') or state.get('reason') or exc)
            if state.get('off_error'):
                reason+=f"; OFF confirmation failed: {state['off_error']}"
            return GateDecision(False,reason,json.dumps(state,sort_keys=True,allow_nan=False))

    def stop(self, reason):
        return self.__gate.stop(str(reason))


def healthy_gate():
    # Deterministic simulated sensor clock; wall-time budgets remain real in ILC.
    gate=ProtectionGate(demo_monitor(now=0.),clock=lambda:0.)
    gate.arm(operator='mock-test',approval_reference='FICTIONAL mock-only run')
    return ILCProtectionAdapter(gate)


def run_safe_scenarios(output_dir, *, plan=None):
    """Same run_ilc + actual MockSG setup/readback/TX + fresh raw capture path."""
    root=Path(output_dir)
    root.mkdir(parents=True,exist_ok=False)
    n=512
    _,target,initial=toy_inputs(samples=n,sample_rate_hz=1e6,amplitude=.1,seed=107)
    t=np.arange(n)
    target=replace(target,iq=.05*(np.exp(.12j*np.pi*t)+np.exp(-.22j*np.pi*t)),
        units='digital_envelope',reference_plane='mock SG digital envelope')
    if plan is not None:
        target=replace(target,units=plan.reference_units,reference_plane=plan.reference_plane)
    initial=replace(target,record_id=initial.record_id,role='drive',iq=.5*target.iq)
    plan=calibrate_path(target,delay=.25,gain=1.3+.2j) if plan is None else plan
    save_manifest(plan,root/'frozen-safe-path-plan.json')
    adapter=FrozenObservationAdapter(plan)
    results=[]
    for case in ('healthy','trip','trip20','unknown','stale','off_unconfirmed','user_stop','missing_limits','missing_power_limits','trip_pre_update','trip_in_update'):
        monitor=demo_monitor(now=0.)
        public=ProtectionGate(monitor,clock=lambda:0.)
        public.arm(operator='mock-test',approval_reference='FICTIONAL mock-only scenario')
        protection=ILCProtectionAdapter(public)
        sg=MockSG('mock://fractional-ilc-SG',case)
        config=ExperimentConfig(n,1e6,480,1e6,107)
        limits=DigitalLimits(1.,.5) if case!='missing_limits' else DigitalLimits()
        request=SGRequest(config,DigitalLimits(1.,.5),1e9,-30.,'waveform_average_power_dbm',
            'FICTIONAL mock waveform average convention',0.,1.,'FICTIONAL mock path calibration',
            'mock PA input',-10.,-5.,-10.,-5.,0.,0.)
        if case=='missing_power_limits':
            request=replace(request,max_pa_peak_dbm=None)
            try:
                power_budget(initial,request)
            except (ValueError,TypeError) as exc:
                protection=ILCProtectionAdapter(public,configuration_error=f'Missing explicit RF limits: {exc}')
        captures=[];updates=[];stop=[False]
        def measure(drive):
            setup_sg(sg,drive,request,monitor=public,now=0.)
            sg.transmit(drive,now=0.)
            record=analytic_capture(drive,delay=.25,gain=1.3+.2j,pa_gain=.8+.1j,
                samples=480,origin=9,acquisition_id=f'{case}-capture-{len(captures)}')
            captures.append(record.record_id)
            if case in ('trip','trip20','off_unconfirmed'):
                if case=='off_unconfirmed':monitor.transport.simulate_off_failure('readback')
                monitor.transport.simulate_reading('E3632A-20V' if case=='trip20' else 'E3632A-25V',current=3.)
            if case=='unknown':monitor.transport.simulate_reading('E3631A-Driver',error='injected sensor timeout')
            if case=='user_stop':stop[0]=True
            return RawAcquisition(record,9)
        def update(x,u,y,k):
            updates.append(k)
            if case=='trip_in_update':monitor.transport.simulate_reading('E3632A-25V',current=3.)
            return u.iq+(x.iq-y.iq)
        if case=='stale':monitor.transport.simulate_reading('E3631A-Driver',timestamp=-10.)
        if case=='trip_pre_update':
            class BoundaryFault(ILCProtectionAdapter):
                def check(self, *, stage, drive_id, acquisition_id=None):
                    if stage=='pre_update':monitor.transport.simulate_reading('E3632A-25V',current=3.)
                    return super().check(stage=stage,drive_id=drive_id,acquisition_id=acquisition_id)
            protection=BoundaryFault(public)
        result=run_ilc(target=target,initial_drive=initial,measure=measure,update=update,
            config=config,limits=limits,max_iterations=16,max_seconds=60,max_observations=16,
            observation_cost=1,max_observation_cost=16,tolerance_mse=1e-8,worsening_factor=1.1,
            selection='best_observed',latch=StopLatch(),stop_requested=lambda:stop[0],
            output_dir=root/case,update_rule_id='fixed-error-step; no fitted PA inverse',
            observation_adapter=adapter,protection_gate=protection)
        state=public.snapshot
        item=dict(case=case,status=result.status,reason=result.reason,
            measurement_attempts=result.measurement_attempts,accepted=result.accepted_observations,
            captures=captures,updates=updates,sg_tx_count=sg.tx_count,sg_trace=sg.trace,
            selected_drive_id=getattr(result.selected_drive,'record_id',None),
            candidate_id=getattr(result.unobserved_candidate,'record_id',None),
            power_state=state,power_trace=monitor.control_trace,gate_audit=public.audit,
            history_path=result.history_path,real_hardware_connected=False)
        if case=='healthy':
            assert result.status=='converged' and len(captures)>2
        elif case in ('stale','missing_limits','missing_power_limits'):
            assert len(captures)==sg.tx_count==0 and not updates and result.selected_drive is None
        else:
            assert len(captures)==sg.tx_count==1 and result.status!='converged'
            assert len(updates)==(1 if case=='trip_in_update' else 0)
        if case in ('trip','trip20','unknown','off_unconfirmed','user_stop'):
            assert result.selected_drive is None
        if case=='off_unconfirmed':assert state['off_error'] and not state['off_verified']
        if case in ('trip','trip20'):
            assert state['off_verified'] and state['off_attempts']==1
            assert len(monitor.control_trace)==1 and monitor.control_trace[0]['channel']=='CH3'
        results.append(item)
    report=dict(mode='synthetic/mock full safe fractional closed-loop',scenarios=results,
        no_network_or_RF=True,real_hardware_connected=False,plan_sha256=adapter.plan_sha256)
    write_json(root/'safe-scenarios.json',report)
    assert json.loads((root/'safe-scenarios.json').read_text())==report
    return report
