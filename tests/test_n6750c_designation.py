"""Reject superseded N6750C designation; preserve its unused contract boundaries."""
from dataclasses import replace
from types import SimpleNamespace
import pytest
from power_monitor import demo_monitor
from hardware_sessions import SessionBinding, SessionPowerTransport, OperationApproval
from n6750c_session import N6750CContractPort, N6750CBoundedSession, N6750CProtocolEvidence


def session_policy(model='N6705C'):
    old = demo_monitor(now=0.).policy
    devices = tuple(replace(d, model_label=model if d.config_id == 'N6705C' else d.model_label,
        identity='Keysight Technologies,' + (model if d.config_id == 'N6705C' else d.model_label) + ',' + d.config_id + ',fixture-fw',
        address='TEST::' + d.config_id) for d in old.devices)
    return replace(old, devices=devices, transport='session',
                   model_confirmation='User corrected designation to literal N6705C CH3')


def test_literal_n6705c_session_policy_is_not_rewritten():
    p = session_policy()
    p.validate()
    assert next(d.model_label for d in p.devices if d.config_id == 'N6705C') == 'N6705C'


def test_other_model_is_not_an_actuator_alias():
    with pytest.raises(ValueError):
        session_policy('N6750C').validate()


def test_raw_n6750c_session_is_refused_without_any_io():
    p = session_policy('N6750C')
    bindings = {}
    for d in p.devices:
        raw = SimpleNamespace(resource_name=d.address, timeout=1)
        bindings[d.config_id] = SessionBinding(d.address,d.identity,d.model_label,raw,.001)
    approval = OperationApproval('test','test','power-monitor-and-designated-CH3-OFF','test','test')
    with pytest.raises(ValueError,match='Device IDs/model labels'):
        SessionPowerTransport(p,bindings,approval=approval,
            e3631_outputs={'E3631A-Driver':'P6V','E3631A-Peaking':'P25V'})


def test_expected_identity_model_cannot_be_substituted():
    p = session_policy()
    devices = tuple(replace(d,identity=d.identity.replace(',N6705C,',',N6750C,')) for d in p.devices)
    with pytest.raises(ValueError,match='literal configured model'):
        replace(p,devices=devices).validate()


def test_contract_has_no_default_backend_or_guessed_commands():
    with pytest.raises(TypeError):N6750CBoundedSession()
    d = next(d for d in session_policy('N6750C').devices if d.config_id=='N6705C')
    raw=SimpleNamespace(resource_name=d.address,timeout=1)
    b=SessionBinding(d.address,d.identity,'N6750C',raw,.001)
    with pytest.raises(ValueError):N6750CContractPort(b)
    evidence=N6750CProtocolEvidence('N6705C',d.identity,d.address,'test','test',.001)
    with pytest.raises(ValueError):evidence.validate(b)
