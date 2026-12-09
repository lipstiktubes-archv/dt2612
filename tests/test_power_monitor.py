"""Failure-first monitor tests. Every value is a fictional mock fixture."""
from dataclasses import replace
import pytest
from power_monitor import demo_monitor, PowerMonitor, MockPowerTransport, PowerPolicy


@pytest.mark.parametrize('sensor',['E3632A-25V','E3632A-20V'])
def test_each_supply_trips_only_ch3_once_and_manual_reset(sensor):
    m=demo_monitor(now=0.)
    assert m.poll(now=0.)['status']=='CLEAR'
    m.transport.simulate_reading(sensor,current=3.)
    first=m.poll(now=.1)
    assert first['status']=='TRIPPED' and sensor in first['reason']
    assert first['off_verified'] is True and first['off_attempts']==1
    assert first['trip_time']==.1
    assert m.control_trace==[{'device_id':'N6705C','channel':'CH3','action':'OFF','time':.1}]
    for _ in range(3):m.poll(now=.1)
    assert m.snapshot['off_attempts']==1 and m.snapshot['poll_count']==5
    assert len(m.control_trace)==1 and m.snapshot['reason']==first['reason']
    assert m.transport.output_state('CH1') is True
    with pytest.raises(ValueError):m.manual_reset(operator='human',reason='checked',now=.1)
    m.transport.simulate_reading(sensor,current=.2)
    with pytest.raises(ValueError):m.manual_reset(operator='',reason='checked',now=.1)
    m.manual_reset(operator='human',reason='mock-only checked',now=.1)
    assert m.snapshot['status']=='CLEAR' and not m.snapshot['latched']
    assert m.transport.output_state('CH3') is False  # reset is never ON
    assert m.snapshot['history'][0]['reason']==first['reason']


@pytest.mark.parametrize('failure',['write','readback','identity'])
def test_off_failure_stays_latched_no_automatic_retry(failure):
    m=demo_monitor(now=0.)
    m.transport.simulate_off_failure(failure)
    m.transport.simulate_reading('E3632A-25V',current=3.)
    a=m.poll(now=0.)
    assert a['status']=='TRIPPED' and not a['off_verified']
    assert a['off_error'] and a['off_attempts']==1
    m.poll(now=.1)
    assert m.snapshot['off_attempts']==1
    assert all(x['channel']=='CH3' and x['action']=='OFF' for x in m.control_trace)
    with pytest.raises(ValueError):m.manual_reset(operator='human',reason='no repair',now=.1)


@pytest.mark.parametrize('changes',[{'current':float('nan')},{'current_units':'mA'},
    {'timestamp':-10.},{'timestamp':1.},{'identity':'other'}, {'error':'timeout'}])
def test_bad_sensor_unknown_without_new_auto_control(changes):
    m=demo_monitor(now=0.);m.transport.simulate_reading('E3631A-Driver',**changes)
    assert m.poll(now=0.)['status']=='UNKNOWN'
    assert m.control_trace==[]
    with pytest.raises(ValueError):m.require_clear(now=0.)


def test_config_missing_or_changed_identity_fails_closed():
    m=demo_monitor(now=0.)
    with pytest.raises(ValueError):PowerMonitor(m.transport,None)
    with pytest.raises(ValueError):PowerMonitor(m.transport,replace(m.policy,thresholds=()))
    with pytest.raises(ValueError):PowerMonitor(m.transport,replace(m.policy,sensor_failure_policy='off-everything'))
    with pytest.raises(ValueError):MockPowerTransport(replace(m.policy,transport='real'))
    m.transport.simulate_reading('E3632A-20V',identity='wrong',current=3.)
    assert m.poll(now=0.)['status']=='UNKNOWN' and m.control_trace==[]


def test_strict_comparator_units_and_no_reset_on_sensor_failure():
    m=demo_monitor(now=0.)
    m.transport.simulate_reading('E3632A-25V',current=2.)
    assert m.poll(now=0.)['status']=='CLEAR'  # strict > 2 A
    m.stop('manual interrupted',now=0.)
    m.transport.simulate_reading('E3631A-Peaking',error='communication')
    with pytest.raises(ValueError):m.manual_reset(operator='human',reason='checked',now=0.)
    assert m.snapshot['latched'] and m.snapshot['reason']=='manual interrupted'
    assert m.control_trace==[]


def test_snapshot_policy_copy_and_reentry():
    m=demo_monitor(now=0.)
    m.poll(now=0.)
    s=m.snapshot;s['status']='TRIPPED';s['readings'].clear()
    assert m.snapshot['status']=='CLEAR' and len(m.snapshot['readings'])==6
    m._entry.acquire()
    try:
        with pytest.raises(RuntimeError):m.poll(now=0.)
    finally:m._entry.release()
    assert m.control_trace==[]


def test_known_trip_with_unrelated_sensor_failure_only_authorized_off():
    m=demo_monitor(now=0.)
    m.transport.simulate_reading('E3632A-25V',current=3.)
    m.transport.simulate_reading('E3631A-Driver',error='timeout')
    assert m.poll(now=0.)['status']=='TRIPPED'
    assert len(m.control_trace)==1 and m.control_trace[0]['channel']=='CH3'


def test_read_only_query_cannot_actuate_and_direct_off_entry_is_gated():
    m=demo_monitor(now=0.)
    m.transport.simulate_reading('E3632A-25V',current=3.)
    readings=m.query();readings['E3632A-25V']['current']=0
    assert m.query()['E3632A-25V']['current']==3.
    assert m.control_trace==[] and m.snapshot['poll_count']==0
    with pytest.raises(ValueError):m.transport._off_ch3(expected_identity='mock:N6705C',now=0.)
    assert m.control_trace==[]


def test_missing_sensor_is_unknown(monkeypatch):
    m=demo_monitor(now=0.)
    readings=m.query();del readings['E3632A-20V']
    monkeypatch.setattr(m.transport,'read_all',lambda: readings)
    assert m.poll(now=0.)['status']=='UNKNOWN'
    assert m.control_trace==[]


def test_invalid_clock_is_unknown_and_latch_reason_preserved():
    m=demo_monitor(now=0.);m.poll(now=0.)
    with pytest.raises(ValueError):m.poll(now=float('nan'))
    assert m.snapshot['status']=='UNKNOWN'
    m.stop('first cause',now=0.)
    m.stop('later cause',now=0.)
    assert m.snapshot['reason']=='first cause'


def test_explicit_greater_equal_and_wrong_model_rejected():
    m=demo_monitor(now=0.);policy=m.policy
    p=replace(policy,thresholds=tuple(replace(t,comparator='>=') for t in policy.thresholds))
    t=MockPowerTransport(p);monitor=PowerMonitor(t,p)
    t.simulate_reading('E3632A-20V',current=2.)
    assert monitor.poll(now=0.)['status']=='TRIPPED'
    changed=tuple(replace(d,model_label='N6750C') if d.config_id=='N6705C' else d for d in policy.devices)
    with pytest.raises(ValueError):MockPowerTransport(replace(policy,devices=changed))
