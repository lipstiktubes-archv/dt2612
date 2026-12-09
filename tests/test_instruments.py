"""Small failure-first instrument contracts; no external equipment."""
from dataclasses import replace
import json
import struct
import numpy as np
import pytest
from data_contract import IQRecord
from dpd_common import DigitalLimits, ExperimentConfig, BinFormat
from instruments import (MockSG, MockSA, SGRequest, SARequest, setup_sg, setup_sa,
                         power_budget, DisabledRealTransport)
from power_monitor import demo_monitor


def drive():
    return IQRecord('drive1','drive',np.array([1,0,1j,0],complex),'mock','wave','capture','op',
                    4000.,'digital_envelope','SG-digital',0,4,'identity-v1','none',0.,0.,1.,1.,
                    (), 'synthetic://four','memory','mock:0')


def request(**changes):
    r=SGRequest(ExperimentConfig(4,4000.,4,4000.,7),DigitalLimits(1.,1.),
                1e9,-20.,'waveform_average_power_dbm', 'mock-convention-v1',
                10.,1.,'mock-calibration-only','PA-input',-10.,-5.,-5.,0.,0.01,0.)
    return replace(r,**changes)


def ready():
    m=demo_monitor(now=0.)
    sg=MockSG('mock://sg','mock-smw-session')
    setup_sg(sg,drive(),request(),monitor=m,now=0.)
    return sg,m


def test_known_power_units():
    p=power_budget(drive(),request())
    assert p['rms_digital']==pytest.approx(2**-0.5)
    assert p['papr_db']==pytest.approx(3.010299956639812)
    assert p['pa_rms_worst_dbm']==-9.
    assert p['pa_peak_worst_dbm']==pytest.approx(-5.989700043360188)


@pytest.mark.parametrize('changes',[{'max_sg_rms_dbm':None},{'max_pa_rms_dbm':None},
    {'max_sg_peak_dbm':None},{'max_sg_peak_dbm':-18.,'max_sg_rms_dbm':-20.},
    {'max_pa_peak_dbm':None},{'path_gain_db':None},{'uncertainty_db':None},
    {'convention_evidence':''},{'calibration_evidence':''},{'pa_reference_plane':''},
    {'level_convention':'unverified-SMW-setting'},{'sg_rms_dbm':-9.},
    {'max_pa_rms_dbm':-10.},{'max_pa_peak_dbm':-7.},
    {'digital_limits':DigitalLimits()},{'digital_limits':DigitalLimits(.5,.4)},
    {'uncertainty_db':float('nan')}])
def test_invalid_budget_before_setup_trigger_zero(changes):
    sg=MockSG('mock://sg','mock-smw-session')
    with pytest.raises(ValueError):setup_sg(sg,drive(),request(**changes),monitor=demo_monitor(now=0.),now=0.)
    assert sg.tx_count==0 and sg.configure_count==0


def test_setup_readback_and_pretx_order():
    sg,m=ready()
    result=sg.transmit(drive(),now=0.)
    assert sg.tx_count==1 and result['mode']=='mock_not_RF'
    events=[e['event'] for e in sg.trace]
    assert events==['request','configure','readback','ready','pretx','readback','mock_tx']
    assert result['audit']['pa_reference_plane']=='PA-input'
    assert m.control_trace==[]


@pytest.mark.parametrize('field,value',[('level_dbm',-19.),('sample_rate_hz',4100.),
    ('session_id','foreign'),('model','FSW'),('waveform_sha256','changed'),('samples',5)])
def test_changed_readback_blocks_before_trigger(field,value):
    sg,m=ready();sg.simulate_readback(**{field:value})
    with pytest.raises(ValueError):sg.transmit(drive(),now=0.)
    assert sg.tx_count==0


def test_setup_mismatch_and_identity():
    sg=MockSG('mock://sg','mock-smw-session');sg.simulate_readback(level_dbm=-19.)
    with pytest.raises(ValueError):setup_sg(sg,drive(),request(),monitor=demo_monitor(now=0.),now=0.)
    assert sg.tx_count==0
    with pytest.raises(ValueError):MockSG('tcp://no','mock-smw-session')
    with pytest.raises(NotImplementedError):DisabledRealTransport('anything')


def test_waveform_changed_no_refit_no_scale():
    sg,m=ready();d=drive();d.iq.setflags(write=True);d.iq[0]=.9
    with pytest.raises(ValueError):sg.transmit(d,now=0.)
    assert sg.tx_count==0


def test_unknown_and_live_stop_block_trigger():
    for kind in ('stale','stop','trip','nan','comm'):
        sg,m=ready()
        if kind=='stop':m.stop('operator interruption',now=0.)
        elif kind=='trip':m.transport.simulate_reading('E3632A-25V',current=3.)
        elif kind=='nan':m.transport.simulate_reading('E3631A-Driver',current=float('nan'))
        elif kind=='comm':m.transport.simulate_reading('E3631A-Driver',error='timeout')
        with pytest.raises(ValueError):sg.transmit(drive(),now=10. if kind=='stale' else 0.)
        assert sg.tx_count==0


def test_output_audit_and_snapshots_cannot_modify_control_state():
    sg,m=ready();t=sg.trace;t[0]['event']='corrupt'
    rb=sg.readback();rb['session_id']='corrupt'
    snap=m.snapshot;snap['status']='CLEAR';snap['readings'].clear()
    assert sg.transmit(drive(),now=0.)['mode']=='mock_not_RF'
    assert sg.trace[0]['event']=='request'
    sg._entry.acquire()
    try:
        with pytest.raises(RuntimeError):sg.transmit(drive(),now=0.)
    finally:sg._entry.release()
    assert sg.tx_count==1


def test_sa_setup_independent_dump_byte_readback_and_metrics(tmp_path):
    sg,m=ready();d=drive();sg.transmit(d,now=0.)
    sa=MockSA('mock://sa','mock-fsw-session')
    spec=SARequest(4,4000.,0.,(-2000.,2000.),(-500.,500.),(-1500.,-500.),(500.,1500.),4,'rectangular')
    setup_sa(sa,spec)
    result=sa.acquire(sg,tmp_path/'capture.bin',fmt=BinFormat('float64','big','QI'))
    assert result['record'].corresponding_drive_id==d.record_id
    assert result['record'].provenance=='mock'
    assert result['dump']['samples']==4 and result['dump']['sample_rate_hz']==4000.
    expected=b''.join(struct.pack('>dd',float(x.imag),float(x.real)) for x in d.iq)
    assert (tmp_path/'capture.bin').read_bytes()==expected
    np.testing.assert_array_equal(result['record'].iq,d.iq)
    assert result['aclr']['method']=='fft_periodogram_not_FSW'
    assert result['aclr']['left']['band_hz']==(-1500.,-500.)
    assert result['aclr']['left']['aclr_db']==pytest.approx(0.)
    assert result['aclr']['right']['aclr_db']==pytest.approx(0.)
    assert m.control_trace==[]


def test_sa_requires_transmission_and_readback_match(tmp_path):
    sg,m=ready();sa=MockSA('mock://sa','mock-fsw-session')
    spec=SARequest(4,4000.,0.,(-2000.,2000.),(-500.,500.),(-1500.,-500.),(500.,1500.),4,'rectangular')
    setup_sa(sa,spec)
    with pytest.raises(ValueError):sa.acquire(sg,tmp_path/'absent.bin',fmt=BinFormat('float64','little','IQ'))
    sa.simulate_readback(samples=5)
    with pytest.raises(ValueError):sa.acquire(sg,tmp_path/'bad.bin',fmt=BinFormat('float64','little','IQ'))
    assert not list(tmp_path.iterdir())


def test_tolerance_does_not_authorize_limit_excess_and_failed_arm_stays_invalid():
    m=demo_monitor(now=0.);sg=MockSG('mock://sg','mock-session')
    setup_sg(sg,drive(),request(max_pa_rms_dbm=-9.),monitor=m,now=0.)
    sg.simulate_readback(level_dbm=-19.995)  # within .01 dB, but above PA RMS limit
    with pytest.raises(ValueError):sg.transmit(drive(),now=0.)
    sg.simulate_readback(level_dbm=-20.)
    with pytest.raises(ValueError):sg.transmit(drive(),now=0.)  # explicit setup required
    assert sg.tx_count==0


def test_input_and_returned_records_are_not_canonical_state():
    m=demo_monitor(now=0.);sg=MockSG('mock://sg','mock-session');d=drive()
    setup_sg(sg,d,request(),monitor=m,now=0.)
    d.iq.setflags(write=True);d.iq[:]=99
    sg.transmit(drive(),now=0.)
    returned=sg.acquisition_drive();returned.iq.setflags(write=True);returned.iq[:]=99
    np.testing.assert_array_equal(sg.acquisition_drive().iq,drive().iq)


@pytest.mark.parametrize('bad_drive',[replace(drive(),units='V'),
    replace(drive(),iq=np.zeros(4,complex)),replace(drive(),iq=np.full(4,1e300+0j))])
def test_units_zero_and_extreme_drive_block(bad_drive):
    sg=MockSG('mock://sg','mock-session')
    with pytest.raises(ValueError):setup_sg(sg,bad_drive,request(),monitor=demo_monitor(now=0.),now=0.)
    assert sg.tx_count==0 and sg.configure_count==0
