"""Current N6705C SCPI restoration: fake sessions only, no ILC learning or RF.

Every address, identity, limit and approval is TEST ONLY, not a bench setting.
"""
from dataclasses import replace
import json
import pytest
from hardware_sessions import RestrictedSession, SessionPowerTransport
from ilc_closed_loop import ILCProtectionAdapter
from test_protection_sessions import production, arm, approved, EVIDENCE


@pytest.mark.parametrize('sensor', ['E3632A-25V', 'E3632A-20V'])
@pytest.mark.parametrize('stage', ['pre_transmit', 'post_measurement', 'pre_update'])
def test_current_session_trip_reaches_public_ilc_boundary_without_learning(sensor, stage):
    gate, sessions, bindings, trace, _ = production()
    arm(gate)
    adapter = ILCProtectionAdapter(gate)
    assert adapter.check(stage='pre_transmit', drive_id='test-drive').allowed
    sessions[sensor].current = 3.
    result = adapter.check(stage=stage, drive_id='test-drive', acquisition_id='test-acquisition')
    assert not result.allowed and sensor in result.reason
    state = json.loads(result.snapshot_json)
    assert state['latched'] and state['stopped'] and not state['armed']
    assert state['off_verified'] and state['off_attempts'] == 1
    writes = [e for e in trace if e['kind'] == 'write']
    assert writes == [dict(address=bindings['N6705C'].address, kind='write', command='OUTP OFF,(@3)')]
    sessions[sensor].current = .2
    for boundary in ('pre_transmit', 'post_measurement', 'pre_update'):
        again = adapter.check(stage=boundary, drive_id='test-drive')
        assert not again.allowed and again.reason == result.reason
    assert len([e for e in trace if e['kind'] == 'write']) == 1
    EVIDENCE[f'current-ilc-{sensor}-{stage}'] = dict(decision=vars(result), trace=trace)


@pytest.mark.parametrize('response', ['', 'OFF', '0,0', 'false', '2', '0.0'])
def test_ambiguous_off_readback_latches_and_refuses_reset(response):
    gate, sessions, _, trace, _ = production()
    arm(gate)
    actuator = sessions['N6705C']
    original = actuator.query
    def query(command):
        answer = original(command)
        return response if command == 'OUTP? (@3)' else answer
    actuator.query = query
    sessions['E3632A-20V'].current = 3.
    decision = gate.check(stage='post_measurement', drive_id='test-drive')
    assert not decision.allowed and not decision.off_verified and decision.off_error
    sessions['E3632A-20V'].current = .2
    with pytest.raises(ValueError):
        gate.manual_reset(operator='TEST-human', reason='unconfirmed OFF')
    assert gate.snapshot['latched']
    assert [e['command'] for e in trace if e['kind'] == 'write'] == ['OUTP OFF,(@3)']


@pytest.mark.parametrize('fault', ['serial', 'firmware', 'resource', 'timeout'])
def test_actuator_binding_drift_prevents_off_without_retargeting(fault):
    gate, sessions, bindings, trace, _ = production()
    arm(gate)
    actuator = sessions['N6705C']
    if fault == 'serial': actuator.identity = actuator.identity.replace('TEST-SERIAL-4', 'OTHER-SERIAL')
    elif fault == 'firmware': actuator.identity = actuator.identity.replace('test-fixture-fw', 'other-fw')
    elif fault == 'resource': actuator.resource_name = 'TEST::OTHER'
    else: actuator.timeout = float('inf')
    sessions['E3632A-25V'].current = 3.
    result = gate.check(stage='pre_transmit', drive_id='test-drive')
    assert result.latched and not result.allowed and not result.off_verified and result.off_error
    assert not [e for e in trace if e['kind'] == 'write']
    assert bindings['N6705C'].model == 'N6705C'


def test_identity_change_after_off_cannot_confirm_or_rearm():
    gate, sessions, _, trace, _ = production()
    arm(gate)
    actuator = sessions['N6705C']
    def callback(command):
        if command == '*IDN?' and not actuator.ch3:
            actuator.identity = actuator.identity.replace('TEST-SERIAL-4', 'OTHER-SERIAL')
    actuator.callback = callback
    sessions['E3632A-25V'].current = 3.
    result = gate.check(stage='pre_update', drive_id='test-drive')
    assert result.latched and not result.off_verified and result.off_error
    assert not any(e.get('command') == 'OUTP? (@3)' for e in trace)
    with pytest.raises(ValueError): arm(gate)
    assert [e['command'] for e in trace if e['kind'] == 'write'] == ['OUTP OFF,(@3)']


def test_n6705c_fixed_surface_excludes_on_other_channels_and_chained_commands():
    _, _, bindings, trace, _ = production()
    binding = bindings['N6705C']
    for command in ('OUTP ON,(@3)', 'OUTP OFF,(@1)', 'OUTP OFF,(@2)',
                    'OUTP OFF,(@4)', 'OUTP OFF,(@1,3)', 'VOLT 1,(@3)',
                    'CURR 1,(@3)', '*RST', 'OUTP OFF,(@3);OUTP ON,(@1)'):
        with pytest.raises(ValueError): RestrictedSession(binding, [], [command])
    port = RestrictedSession(binding, ['OUTP? (@3)'], ['OUTP OFF,(@3)'])
    with pytest.raises(ValueError): port.query('OUTP? (@3);OUTP ON,(@1)')
    assert trace == []


def test_missing_current_limits_and_io_budget_refused_before_any_io():
    gate, _, bindings, trace, _ = production()
    for policy in (replace(gate.monitor.policy, thresholds=()),
                   replace(gate.monitor.policy, response_budget_s=.01)):
        with pytest.raises(ValueError):
            SessionPowerTransport(policy, bindings,
                approval=approved('power-monitor-and-designated-CH3-OFF'),
                e3631_outputs={'E3631A-Driver':'P6V', 'E3631A-Peaking':'P25V'})
    assert trace == []


def test_stop_and_current_mock_helper_share_corrected_gate_without_actuation():
    from artifacts.comparison.mock_workflow import _monitor, WorkflowSettings
    monitor = _monitor(WorkflowSettings())
    assert monitor.poll(now=0.)['status'] == 'CLEAR'
    assert next(d.model_label for d in monitor.policy.devices if d.config_id == 'N6705C') == 'N6705C'
    gate, _, _, trace, _ = production()
    arm(gate)
    adapter = ILCProtectionAdapter(gate)
    adapter.stop('TEST operator stop')
    assert not adapter.check(stage='pre_transmit', drive_id='test-drive').allowed
    assert not [e for e in trace if e['kind'] == 'write']
    assert gate.snapshot['stopped'] and not gate.snapshot['armed']
