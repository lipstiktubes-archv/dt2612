"""Production code exercised against command-recording sessions, never equipment.
All identities/addresses/limits/calibration in this file are test fixtures only.
"""
from dataclasses import FrozenInstanceError, replace
import hashlib
import json
import os
import re
from pathlib import Path
import threading
import time
import numpy as np
import pytest
from data_contract import IQRecord
from dpd_common import BinFormat, DigitalLimits, ExperimentConfig
from hardware_sessions import (SessionBinding, OperationApproval, SessionPowerTransport,
                               RestrictedSession, decode_definite_block)

from instruments import (MockSG, SGRequest, SARequest, SessionExperimentConfig, setup_sg)
from power_monitor import (Device, Threshold, PowerPolicy, PowerMonitor, MockPowerTransport,
                           demo_monitor)
from protection import ProtectionGate
from rf_sessions import SessionSG, SessionSA
from waveform_io import Waveform, write_wv


EVIDENCE = {}


@pytest.fixture(scope='module', autouse=True)
def save_evidence():
    yield
    destination = os.environ.get('DPD_PROTECTION_EVIDENCE')
    if destination:
        Path(destination).write_text(json.dumps(EVIDENCE, indent=2, allow_nan=False))


class Clock:
    def __init__(self):
        self.now = 10.
    def __call__(self):
        return self.now


class Visa:
    """Parses a constrained SCPI surface and records actual production I/O."""
    def __init__(self, address, model, serial, trace):
        self.resource_name = address
        self.timeout = 10  # milliseconds
        maker = 'Rohde&Schwarz' if model in ('SMW200A', 'FSW-43') else 'Keysight Technologies'
        self.identity = f'{maker},{model},{serial},test-fixture-fw'
        self.model = model
        self.events = trace
        self.current = .2
        self.voltage = 5.
        self.fail = None
        self.ch3 = True
        self.rf = False
        self.freq = 1e9
        self.level = -20.
        self.rate = 4000.
        self.samples = 4
        self.path = ''
        self.arb = False
        self.callback = None
        self.raw = b''
        self.uploaded = None

    def query(self, command):
        self.events.append(dict(address=self.resource_name, kind='query', command=command))
        if self.callback:
            self.callback(command)
        if self.fail == command:
            raise TimeoutError('recording session timeout')
        if command == '*IDN?': return self.identity
        if command.startswith('MEAS:CURR?'): return str(self.current)
        if command.startswith('MEAS:VOLT?'): return str(self.voltage)
        if command == 'OUTP? (@3)': return '1' if self.ch3 else '0'
        if command == 'OUTP? (@1)': return '1'
        if command == 'OUTP1:STAT?': return '1' if self.rf else '0'
        if command in ('SOUR1:FREQ?', 'FREQ:CENT?'): return str(self.freq)
        if command == 'SOUR1:POW?': return str(self.level)
        if command in ('SOUR1:BB:ARB:CLOC?', 'TRAC:IQ:SRAT?'): return str(self.rate)
        if command == 'TRAC:IQ:RLEN?': return str(self.samples)
        if command == 'SOUR1:BB:ARB:WAV:SEL?': return "'" + self.path + "'"
        if command == 'SOUR1:BB:ARB:STAT?': return '1' if self.arb else '0'
        if command == '*OPC?': return '1'
        if command == 'SYST:ERR?': return '0,"No error"'
        raise AssertionError('Unexpected production query: ' + command)

    def write(self, command):
        self.events.append(dict(address=self.resource_name, kind='write', command=command))
        if self.fail == command:
            raise OSError('recording session write failure')
        if command == 'OUTP OFF,(@3)': self.ch3 = False
        elif command == 'OUTP1 ON': self.rf = True
        elif command == 'OUTP1 OFF': self.rf = False
        elif command.startswith(('SOUR1:FREQ ', 'FREQ:CENT ')): self.freq = float(command.split()[-1])
        elif command.startswith('SOUR1:POW '): self.level = float(command.split()[-1])
        elif command.startswith('TRAC:IQ:SRAT '): self.rate = float(command.split()[-1])
        elif command.startswith('TRAC:IQ:RLEN '): self.samples = int(command.split()[-1])
        elif command.startswith('SOUR1:BB:ARB:WAV:SEL '): self.path = command.split("'")[1]
        elif command == 'SOUR1:BB:ARB:STAT ON': self.arb = True
        elif command in ('INIT:IMM', 'FORM REAL,32', 'TRAC:IQ:DATA:FORM IQP'): pass
        elif command.startswith('TRAC:IQ:DATA:MEM? 0,'): pass
        else: raise AssertionError('Unexpected production write: ' + command)

    def write_raw(self, raw):
        assert raw.startswith(b"MMEM:DATA '/var/user/dpd_")
        block=raw.split(b"',",1)[1]
        digits=int(block[1:2]); declared=int(block[2:2+digits])
        payload=decode_definite_block(block,expected_bytes=declared)
        self.uploaded=payload
        self.samples=int(re.search(rb'\{SAMPLES:(\d+)\}',payload).group(1))
        self.rate=float(re.search(rb'\{CLOCK:([^}]+)\}',payload).group(1))
        uploaded_path=raw.split(b"'",2)[1].decode('ascii')
        assert hashlib.sha256(payload).hexdigest() in uploaded_path
        self.events.append(dict(address=self.resource_name, kind='write_raw', bytes=len(raw),
                                sha256=hashlib.sha256(raw).hexdigest(),
                                payload_sha256=hashlib.sha256(payload).hexdigest(),
                                samples=self.samples,sample_rate_hz=self.rate))
        return len(raw)

    def read_raw(self):
        self.events.append(dict(address=self.resource_name, kind='read_raw', bytes=len(self.raw)))
        return self.raw


def approved(scope, calibration='TEST-FIXTURE calibration', configuration='TEST-FIXTURE configuration'):
    return OperationApproval('TEST-operator', 'TEST-only-not-live-approval', scope, configuration, calibration)


def production():
    trace = []
    clock = Clock()
    specs = [('E3631A-Driver', 'E3631A'), ('E3631A-Peaking', 'E3631A'),
             ('E3632A-25V', 'E3632A'), ('E3632A-20V', 'E3632A'), ('N6705C', 'N6705C')]
    sessions, bindings, devices = {}, {}, []
    for i, (key, model) in enumerate(specs):
        address = f'GPIB-TEST::{i}::INSTR'
        session = Visa(address, model, f'TEST-SERIAL-{i}', trace)
        sessions[key] = session
        bindings[key] = SessionBinding(address, session.identity, model, session, .01)
        devices.append(Device(key, model, session.identity, address, 'TEST fixture role'))
    policy = PowerPolicy(tuple(devices), tuple(Threshold(key, 2., 'A', '>') for key in
                         ('E3632A-25V', 'E3632A-20V')), 1., .01, .5,
                         'UNKNOWN_block_SG_no_new_control',
                         'TEST ONLY: literal N6705C CH3 restricted SCPI; no physical verification', 'session')
    transport = SessionPowerTransport(policy, bindings,
        approval=approved('power-monitor-and-designated-CH3-OFF'),

        e3631_outputs={'E3631A-Driver':'P6V', 'E3631A-Peaking':'P25V'}, clock=clock)
    monitor = PowerMonitor(transport, policy)
    gate = ProtectionGate(monitor, clock=clock)
    return gate, sessions, bindings, trace, clock


def drive(provenance='mock'):
    return IQRecord('drive1','drive',np.array([.5,0,.5j,0],complex),provenance,'wave','capture','op',
                    4000.,'digital_envelope','SG-digital',0,4,'identity-v1','none',0.,0.,1.,1.,
                    (), 'synthetic://fixture' if provenance=='mock' else 'fixture-input.wv', 'memory','test:0')


def request(real=False, **changes):
    config = SessionExperimentConfig(4,4000.,4,4000.) if real else ExperimentConfig(4,4000.,4,4000.,7)
    result = SGRequest(config,DigitalLimits(1.,1.),1e9,-20.,'waveform_average_power_dbm',
        'TEST-FIXTURE convention, not actual SMW calibration',10.,1.,'TEST-FIXTURE calibration',
        'TEST-PA-input',-10.,-5.,-5.,0.,.01,0.)
    return replace(result, **changes)


def arm(gate):
    return gate.arm(operator='TEST-human', approval_reference='TEST-only-operation')


def mock_ready():
    clock = Clock()
    monitor = demo_monitor(now=clock())
    gate = ProtectionGate(monitor, clock=clock)
    arm(gate)
    sg = MockSG('mock://fixture', 'mock-session')
    setup_sg(sg,drive(),request(),monitor=gate,now=clock())
    return gate, sg, clock


@pytest.mark.parametrize('sensor', ['E3632A-25V', 'E3632A-20V'])
def test_production_trip_exact_sequence_and_one_ch3_off(sensor):
    gate, sessions, bindings, trace, clock = production()
    assert trace == []  # construction cannot open/query/control
    arm(gate)
    assert gate.check(stage='pre_transmit', drive_id='d').allowed is True
    sessions[sensor].current = 3.
    result = gate.check(stage='post_measurement', drive_id='d', acquisition_id='a')
    assert result.allowed is False and sensor in result.reason and result.off_verified is True
    first = result.reason
    sessions[sensor].current = .2
    assert gate.check(stage='pre_update',drive_id='d').reason == first
    commands = [(e['kind'], e['command']) for e in trace if e['address']==bindings['N6705C'].address]
    off = commands.index(('write','OUTP OFF,(@3)'))
    assert commands[off-1:off+3] == [('query','*IDN?'),('write','OUTP OFF,(@3)'),
                                      ('query','*IDN?'),('query','OUTP? (@3)')]
    writes = [e for e in trace if e['kind']=='write']
    assert writes == [dict(address=bindings['N6705C'].address,kind='write',command='OUTP OFF,(@3)')]
    assert gate.monitor.transport.output_state('CH1') is True
    with pytest.raises(FrozenInstanceError): result.allowed=True
    with pytest.raises(ValueError):
        gate.monitor.transport._off_ch3(expected_identity=bindings['N6705C'].identity,now=clock())
    gate.manual_reset(operator='TEST-human',reason='TEST inspection')
    assert not gate.snapshot['armed'] and not sessions['N6705C'].ch3
    assert not gate.check(stage='pre_transmit',drive_id='d').allowed
    EVIDENCE[sensor] = dict(decision=vars(result), trace=trace, gate_audit=gate.audit)


@pytest.mark.parametrize('failure',['OUTP OFF,(@3)','OUTP? (@3)','identity','stuck_on'])
def test_production_off_failure_latched_no_retry_reset_refused(failure):
    gate, sessions, _, trace, _ = production()
    arm(gate)
    sessions['E3632A-25V'].current=3.
    if failure=='identity': sessions['N6705C'].identity='Keysight Technologies,N6750C,TEST,fw'
    elif failure=='stuck_on':
        def stuck(command):
            if command=='OUTP? (@3)':sessions['N6705C'].ch3=True
        sessions['N6705C'].callback=stuck
    else: sessions['N6705C'].fail=failure
    result=gate.check(stage='pre_transmit',drive_id='d')
    assert not result.allowed and not result.off_verified and result.off_error
    sessions['E3632A-25V'].current=.2
    for _ in range(2): assert not gate.check(stage='pre_transmit',drive_id='d').allowed
    assert gate.snapshot['off_attempts']==1
    with pytest.raises(ValueError):gate.manual_reset(operator='TEST-human',reason='not repaired')
    EVIDENCE['off-failure-'+failure] = dict(decision=vars(result), trace=trace)


@pytest.mark.parametrize('fault',['identity','nan','communication'])
def test_production_unknown_prearm_zero_control_and_tx(fault):
    gate,sessions,_,trace,_=production()
    s=sessions['E3632A-25V']
    if fault=='identity':s.identity=s.identity.replace('E3632A','E3633A')
    elif fault=='nan':s.current=float('nan')
    else:s.fail='MEAS:CURR?'
    with pytest.raises(ValueError):arm(gate)
    assert not gate.check(stage='pre_transmit',drive_id='d').allowed
    assert gate.snapshot['status']=='UNKNOWN'
    assert not any(e['kind']=='write' for e in trace)


@pytest.mark.parametrize('fault',[{'current_units':'mA'},{'timestamp':-10.},
    {'timestamp':100.},{'current':float('nan')},{'error':'timeout'}, {'identity':'foreign'}])
def test_unknown_after_arm_latches_and_blocks_additional_mock_tx(fault):
    gate,sg,clock=mock_ready()
    assert sg.transmit(drive(),now=clock())['tx_count']==1
    gate.monitor.transport.simulate_reading('E3631A-Driver',**fault)
    assert not gate.check(stage='post_measurement',drive_id='d').allowed
    first=gate.snapshot['gate_reason']
    gate.monitor.transport.simulate_reading('E3631A-Driver',current=.2,current_units='A',
        timestamp=clock(),error=None,identity='mock:E3631A-Driver')
    with pytest.raises(ValueError):sg.transmit(drive(),now=clock())
    assert sg.tx_count==1 and gate.snapshot['gate_reason']==first
    assert gate.monitor.control_trace==[]


def test_missing_limits_and_unarmed_are_zero_tx():
    clock=Clock();gate=ProtectionGate(demo_monitor(now=clock()),clock=clock)
    sg=MockSG('mock://unarmed','mock-unarmed')
    with pytest.raises(ValueError):setup_sg(sg,drive(),request(),monitor=gate,now=clock())
    arm(gate)
    with pytest.raises(ValueError):setup_sg(sg,drive(),request(max_pa_rms_dbm=None),monitor=gate,now=clock())
    assert sg.tx_count==sg.configure_count==0
    gate2,_,bindings,trace,_=production()
    with pytest.raises(ValueError):MockPowerTransport(gate2.monitor.policy)
    with pytest.raises(ValueError):SessionBinding('x','Keysight Technologies,N6750C,s,fw','N6750C',None,.01).validate({'N6705C'})
    with pytest.raises(ValueError):PowerMonitor(gate2.monitor.transport,replace(gate2.monitor.policy,thresholds=()))
    with pytest.raises(ValueError):SessionSG(bindings['N6705C'],approval=approved('SG-configure-and-transmit'))
    assert trace==[]


def test_exact_identity_resource_timeout_and_command_surface():
    gate,_,bindings,trace,_=production()
    b=bindings['E3632A-25V']
    for changed in (replace(b,address='other'),replace(b,model='E3633A'),replace(b,io_timeout_s=.001)):
        with pytest.raises(ValueError):changed.validate({'E3632A'})
    p=RestrictedSession(b,['MEAS:CURR?'])
    for command in ('VOLT 1','CURR 1','OUTP ON','OUTP OFF,(@1)','OUTP OFF,(@3)','*RST','*CLS'):
        with pytest.raises(ValueError):p.write(command)
    with pytest.raises(ValueError):p.query('MEAS:CURR?;OUTP ON')
    assert trace==[]


def test_deterministic_stale_and_response_record():
    gate,sg,clock=mock_ready()
    clock.now += 1.01
    with pytest.raises(ValueError):sg.transmit(drive(),now=clock())
    assert sg.tx_count==0 and gate.snapshot['latched']
    assert 'Stale' in gate.snapshot['gate_reason']
    assert gate.audit[-1]['elapsed_s']>=0
    assert gate.audit[-1]['response_budget_s']==.2
    EVIDENCE['deterministic_stale']=dict(fake_clock_advance_s=1.01,
        max_age_s=1.,tx_count=sg.tx_count,audit=gate.audit)


def test_thread_lifecycle_independent_trip_and_zero_further_tx():
    gate,sg,clock=mock_ready()
    gate.monitor.transport.simulate_reading('E3632A-20V',current=3.)
    started=time.monotonic()
    gate.start()
    # Event wait is bounded; no unbounded polling/sleep loop.
    assert gate._halt.wait(1.)
    gate.stop_polling('test shutdown',timeout=1.)
    elapsed=time.monotonic()-started
    assert not gate._thread.is_alive() and elapsed<1.5
    assert gate.snapshot['off_verified'] and 'E3632A-20V' in gate.snapshot['gate_reason']
    with pytest.raises(ValueError):sg.transmit(drive(),now=clock())
    assert sg.tx_count==0
    EVIDENCE['thread_lifecycle']=dict(elapsed_s=elapsed,wait_bound_s=1.,join_bound_s=1.,
        assertion_upper_s=1.5,poll_interval_s=gate.monitor.policy.poll_interval_s,
        tx_count=sg.tx_count,state=gate.snapshot,audit=gate.audit)


def test_thread_healthy_poll_stop_close_and_no_auto_reset():
    gate,sg,clock=mock_ready()
    gate.start()
    gate.stop_polling('operator interruption',timeout=1.)
    assert not gate._thread.is_alive()
    with pytest.raises(ValueError):sg.transmit(drive(),now=clock())
    gate.manual_reset(operator='TEST-human',reason='TEST inspected')
    with pytest.raises(ValueError):gate.require_clear()
    arm(gate)
    gate.close(now=clock())
    with pytest.raises(ValueError):arm(gate)
    assert gate.snapshot['closed'] and gate.monitor.control_trace==[]


def test_stop_race_and_callback_reentrancy_fail_closed(monkeypatch):
    gate,sg,clock=mock_ready()
    entered=threading.Event(); release=threading.Event(); errors=[]
    original=sg._readback
    def paused():
        entered.set()
        assert release.wait(1.)
        return original()
    monkeypatch.setattr(sg,'_readback',paused)
    def tx():
        try:sg.transmit(drive(),now=clock())
        except Exception as exc:errors.append(str(exc))
    sender=threading.Thread(target=tx);sender.start()
    assert entered.wait(1.)
    stopper=threading.Thread(target=lambda:gate.stop('race-stop',now=clock()))
    stopper.start()
    assert gate._halt.wait(1.)
    release.set();sender.join(1.);stopper.join(1.)
    assert not sender.is_alive() and not stopper.is_alive() and errors and sg.tx_count==0
    assert gate.snapshot['gate_reason']=='race-stop'
    gate2,sg2,clock2=mock_ready()
    def reentrant():return gate2.require_clear(now=clock2())
    monkeypatch.setattr(sg2,'_readback',reentrant)
    with pytest.raises(RuntimeError):sg2.transmit(drive(),now=clock2())
    assert sg2.tx_count==0
    EVIDENCE['stop_race']=dict(tx_count=sg.tx_count,errors=errors,state=gate.snapshot,
                              thread_join_bounds_s=[1.,1.],reentrant_tx_count=sg2.tx_count)


def ready_real_sg(tmp_path, *, changes=None):
    gate,sessions,bindings,trace,clock=production()
    arm(gate)
    session=Visa('TCPIP-TEST::SG','SMW200A','SG-TEST',trace)
    binding=SessionBinding(session.resource_name,session.identity,session.model,session,.01)
    sg=SessionSG(binding,approval=approved('SG-configure-and-transmit'))
    d=drive('unevaluated')
    wv=tmp_path/'drive.wv'
    write_wv(Waveform(d.iq,d.sample_rate_hz),wv,level_offs=(0.,0.),rounding='nearest_ties_even')
    digest=hashlib.sha256(wv.read_bytes()).hexdigest()
    setup=sg.setup(d,request(True,**(changes or {})),gate=gate,wv_path=wv,
                   expected_wv_sha256=digest,now=clock())
    return gate,sg,session,d,sessions,trace,clock,setup


def test_real_sg_sa_full_session_trace_and_trip_blocks_additional_enable(tmp_path):
    gate,sg,session,d,supplies,trace,clock,setup=ready_real_sg(tmp_path)
    assert sg.tx_count==0 and not session.rf
    assert setup['transfer_bytes_verified'] and not setup['device_file_digest_readback']
    assert hashlib.sha256(session.uploaded).hexdigest()==setup['wv_sha256']
    assert sg.transmit(d,now=clock())['tx_count']==1
    receiver=Visa('TCPIP-TEST::SA','FSW-43','SA-TEST',trace)
    b=SessionBinding(receiver.resource_name,receiver.identity,receiver.model,receiver,.01)
    evidence='TEST-only explicitly fixed REAL32 little IQP'
    sa=SessionSA(b,approval=approved('SA-raw-IQ-acquisition',configuration=evidence),
                 fmt=BinFormat('float32','little','IQ'),format_evidence=evidence)
    spec=SARequest(4,4000.,1e9,(1e9-2000.,1e9+2000.),(1e9-500.,1e9+500.),
        (1e9-1500.,1e9-500.),(1e9+500.,1e9+1500.),4,'rectangular')
    sa.setup(spec,gate=gate,now=clock())
    payload=np.array([.5,0,0,0,0,.5,0,0],dtype='<f4').tobytes()
    receiver.raw=b'#232'+payload+b'\n'
    result=sa.acquire(sg,tmp_path/'live-fixture.bin',now=clock())
    assert result['record'].provenance=='measured' and result['drive'].provenance=='unevaluated'
    assert result['record'].corresponding_drive_id==d.record_id
    assert result['record'].source_path==str((tmp_path/'live-fixture.bin').resolve())
    np.testing.assert_array_equal(result['record'].iq,d.iq)
    supplies['E3632A-25V'].current=3.
    with pytest.raises(ValueError):sg.transmit(d,now=clock())
    assert sg.tx_count==1
    assert len([e for e in trace if e.get('command')=='OUTP1 ON'])==1
    assert [e['command'] for e in trace if e['kind']=='write' and e['address'].startswith('GPIB')]==['OUTP OFF,(@3)']
    sg.close()
    assert session.rf is False
    EVIDENCE['production_RF_SA_trace']=dict(setup=setup,trace=trace,sg_trace=sg.trace,
        sa_trace=sa.trace,post_trip_tx_count=sg.tx_count,record_metadata={
            'provenance':result['record'].provenance,'drive_provenance':result['drive'].provenance,
            'corresponding_drive_id':result['record'].corresponding_drive_id,
            'raw_units':result['record'].units,'sample_rate_hz':result['record'].sample_rate_hz},
        binary_payload_sha256=result['binary_payload_sha256'])


@pytest.mark.parametrize('fault',['identity','level','rate','waveform','callback_stop'])
def test_real_sg_readback_pre_tx_blocks_enable(tmp_path,fault):
    gate,sg,s,d,_,trace,clock,_=ready_real_sg(tmp_path)
    if fault=='identity':s.identity=s.identity.replace('SMW200A','SMBV100B')
    elif fault=='level':s.level=-9.
    elif fault=='rate':s.rate=4100.
    elif fault=='waveform':s.path='other.wv'
    else:
        def stop(command):
            if command=='SOUR1:POW?':gate.stop('callback interruption',now=clock())
        s.callback=stop
    with pytest.raises((ValueError,OSError,RuntimeError)):sg.transmit(d,now=clock())
    assert sg.tx_count==0 and not any(e.get('command')=='OUTP1 ON' for e in trace)


@pytest.mark.parametrize('field',['max_sg_rms_dbm','max_sg_peak_dbm','max_pa_rms_dbm','max_pa_peak_dbm',
                                 'path_gain_db','uncertainty_db','calibration_evidence'])
def test_real_missing_limits_calibration_zero_commands(tmp_path,field):
    with pytest.raises(ValueError):ready_real_sg(tmp_path,changes={field:None})


@pytest.mark.parametrize('raw',[b'#0abc',b'#132ab',b'#232'+b'a'*31,b'#232'+b'a'*33,
    b'#232'+b'a'*32+b'extra',b'#x32',b'#2x2'])
def test_live_binblock_rejects_ambiguous_length(raw):
    with pytest.raises(ValueError):decode_definite_block(raw,expected_bytes=32)


def test_sa_missing_or_wrong_format_rejected_before_io():
    trace=[];s=Visa('TEST::SA','FSW-43','S',trace)
    b=SessionBinding(s.resource_name,s.identity,s.model,s,.01)
    for fmt,evidence in ((None,''),(BinFormat('float64','little','IQ'),'x'),
                         (BinFormat('float32','big','IQ'),'x'),(BinFormat('float32','little','IQ'),'')):
        with pytest.raises(ValueError):SessionSA(b,approval=approved('SA-raw-IQ-acquisition'),fmt=fmt,format_evidence=evidence)
    assert trace==[]


def test_production_fake_clock_stale_read_rejected():
    gate,sessions,_,trace,clock=production()
    advanced=False
    def slow_sensor(command):
        nonlocal advanced
        if command=='MEAS:VOLT? P6V' and not advanced:
            clock.now += 2.
            advanced=True
    sessions['E3631A-Driver'].callback=slow_sensor
    with pytest.raises(ValueError):arm(gate)
    assert gate.snapshot['status']=='UNKNOWN'
    assert 'Stale' in gate.snapshot['reason']
    assert not any(e['kind']=='write' for e in trace)
    EVIDENCE['production_fake_clock_stale']=dict(fake_elapsed_s=2.,max_age_s=1.,state=gate.snapshot)


def test_response_budget_overrun_blocks_after_arm(monkeypatch):
    clock=Clock()
    old=demo_monitor(now=clock())
    policy=replace(old.policy,response_budget_s=.01)
    transport=MockPowerTransport(policy)
    for sensor in transport.read_all():transport.simulate_reading(sensor,timestamp=clock())
    gate=ProtectionGate(PowerMonitor(transport,policy),clock=clock)
    arm(gate)
    original=transport.read_all
    delay=threading.Event()
    def slow_read():
        delay.wait(.025)
        return original()
    monkeypatch.setattr(transport,'read_all',slow_read)
    result=gate.check(stage='post_measurement',drive_id='d')
    assert not result.allowed and gate.snapshot['latched']
    assert 'response budget' in gate.snapshot['gate_reason']
    assert gate.audit[-1]['elapsed_s']>=.02 and gate.audit[-1]['budget_exceeded']
    EVIDENCE['response_budget_overrun']=dict(injected_wait_s=.025,
        response_budget_s=.01,decision=vars(result),audit=gate.audit)


def test_guard_polls_during_blocked_production_analyzer_io(tmp_path):
    gate,sg,_,d,supplies,trace,clock,_=ready_real_sg(tmp_path)
    sg.transmit(d,now=clock())
    receiver=Visa('TCPIP-TEST::BLOCKED-SA','FSW-43','SA-BLOCK-TEST',trace)
    b=SessionBinding(receiver.resource_name,receiver.identity,receiver.model,receiver,.01)
    evidence='TEST-only explicitly fixed REAL32 little IQP'
    sa=SessionSA(b,approval=approved('SA-raw-IQ-acquisition',configuration=evidence),
        fmt=BinFormat('float32','little','IQ'),format_evidence=evidence)
    spec=SARequest(4,4000.,1e9,(1e9-2000.,1e9+2000.),(1e9-500.,1e9+500.),
        (1e9-1500.,1e9-500.),(1e9+500.,1e9+1500.),4,'rectangular')
    sa.setup(spec,gate=gate,now=clock())
    entered=threading.Event();release=threading.Event();errors=[]
    def blocked(command):
        if command=='*OPC?':
            entered.set()
            assert release.wait(1.)
    receiver.callback=blocked
    receiver.raw=b'#232'+b'\0'*32+b'\n'
    def acquire():
        try:sa.acquire(sg,tmp_path/'should-not-be-written.bin',now=clock())
        except Exception as exc:errors.append(str(exc))
    thread=threading.Thread(target=acquire);thread.start()
    assert entered.wait(1.)
    supplies['E3632A-20V'].current=3.
    started=time.monotonic()
    gate.start()
    assert gate._halt.wait(1.)
    assert not supplies['N6705C'].ch3 and thread.is_alive()
    trip_elapsed=time.monotonic()-started
    release.set();thread.join(1.)
    gate.stop_polling('test shutdown',timeout=1.)
    assert not thread.is_alive() and errors
    assert not (tmp_path/'should-not-be-written.bin').exists()
    with pytest.raises(ValueError):sg.transmit(d,now=clock())
    assert sg.tx_count==1
    EVIDENCE['independent_guard_during_analyzer_io']=dict(trip_elapsed_s=trip_elapsed,
        wait_bound_s=1.,io_release_after_off=True,tx_count=sg.tx_count,errors=errors,trace=trace)
