from dataclasses import replace
import struct
import numpy as np
import pytest
from dpd_common import (ExperimentConfig, BinFormat, DigitalLimits, MockTransport,
    read_bin, write_bin, read_waveform, validate_iq, check_limits, split_indices,
    MODEL_STATUS, run_model)


def config():
    return ExperimentConfig(4, 1e6, 4, 1e6, 42)


@pytest.mark.parametrize('dtype', ['float32', 'float64'])
@pytest.mark.parametrize('endian', ['little', 'big'])
@pytest.mark.parametrize('interleave', ['IQ', 'QI', 'planar_IQ', 'planar_QI'])
def test_bin_roundtrip(tmp_path, dtype, endian, interleave):
    # Synthetic exactly representable samples, not acquired equipment data.
    x = np.array([0.25+0.5j, -0.75-0.125j, 0+0j])
    fmt = BinFormat(dtype, endian, interleave)
    p = write_bin(tmp_path/'synthetic.bin', x, fmt=fmt)
    np.testing.assert_array_equal(read_bin(p, fmt=fmt, expected_samples=3), x)
    first, second = (x.imag, x.real) if interleave.endswith('QI') else (x.real, x.imag)
    values = np.concatenate((first, second)) if interleave.startswith('planar') else np.column_stack((first, second)).ravel()
    expected = struct.pack(('<' if endian == 'little' else '>') + ('f' if dtype == 'float32' else 'd') * 6, *values)
    assert p.read_bytes() == expected  # Independent known byte encoding, not just symmetric roundtrip.


@pytest.mark.parametrize('args', [('int16','little','IQ'), ('float32','native','IQ'), ('float32','big','guess')])
def test_reject_ambiguous_format(args):
    with pytest.raises(ValueError):
        BinFormat(*args)


def test_bin_invalid_size_nonfinite_overflow(tmp_path):
    p = tmp_path/'bad.bin'
    fmt = BinFormat('float32','little','IQ')
    p.write_bytes(b'123')
    with pytest.raises(ValueError): read_bin(p, fmt=fmt, expected_samples=1)
    with pytest.raises(TypeError): read_bin(p, expected_samples=1)
    with pytest.raises(ValueError): read_bin(p, fmt=None, expected_samples=1)
    with pytest.raises(ValueError): write_bin(p, np.array([1e100+1j]), fmt=fmt)
    p.write_bytes(struct.pack('<ff', float('nan'), 0))
    with pytest.raises(ValueError): read_bin(p, fmt=fmt, expected_samples=1)


@pytest.mark.parametrize('x', [[], [1.,2.], [[1j]], [complex(float('nan'), 0)], [complex(0,float('inf'))]])
def test_invalid_iq(x):
    with pytest.raises(ValueError): validate_iq(x)


@pytest.mark.parametrize('field,value', [('tx_samples',0),('acquisition_samples',1.2),('seed',-1),('seed',True),('tx_sample_rate_hz',float('inf')),('acquisition_sample_rate_hz',0),('transport','tcp'),('synthetic','yes')])
def test_invalid_config(field, value):
    with pytest.raises(ValueError): replace(config(), **{field:value})


@pytest.mark.parametrize('limits', [DigitalLimits(), DigitalLimits(1,None), DigitalLimits(None,1), DigitalLimits(-1,1), DigitalLimits(float('nan'),1), DigitalLimits(1,2), DigitalLimits(True,0.5)])
def test_limits_fail_closed(limits):
    t = MockTransport()
    with pytest.raises(ValueError): t.setup(config(), limits)
    assert 'mock_transmit' not in t.events


def test_peak_rms_and_no_scaling():
    with pytest.raises(ValueError): check_limits(np.array([1.1+0j,0j]), DigitalLimits(1,1))
    with pytest.raises(ValueError): check_limits(np.array([0.8+0j]*4), DigitalLimits(1,0.5))
    x = np.array([0.25+0.25j]*4)
    original = x.copy()
    t = MockTransport()
    c, limits = config(), DigitalLimits(1,0.5)
    with pytest.raises(ValueError): t.transmit(x,c,limits)
    t.setup(c,limits)
    assert t.transmit(x,c,limits)['mode'] == 'mock'
    acquired = t.acquire()
    assert acquired['aclr_db'] is None
    np.testing.assert_array_equal(acquired['iq'], original)
    np.testing.assert_array_equal(x, original)
    acquired['iq'][0] = 100j
    np.testing.assert_array_equal(t.acquire()['iq'], original)
    with pytest.raises(ValueError): t.transmit(np.array([2+0j]*4),c,limits)
    with pytest.raises(ValueError): t.transmit(x[:2],c,limits)
    with pytest.raises(ValueError): t.transmit(x,c,DigitalLimits(2,1))
    assert t.events.count('mock_transmit') == 1
    assert check_limits(np.zeros(4,dtype=complex),limits)['papr_db'] is None


def test_readback_and_acquisition_mismatch():
    class BadReadback(MockTransport):
        def readback(self): return None
    with pytest.raises(RuntimeError): BadReadback().setup(config(),DigitalLimits(1,1))
    t = MockTransport()
    with pytest.raises(ValueError): t.acquire()
    c = replace(config(), acquisition_samples=3)
    limits = DigitalLimits(1,1)
    t.setup(c,limits)
    t.transmit(np.zeros(4,dtype=complex),c,limits)
    with pytest.raises(NotImplementedError): t.acquire()


@pytest.mark.parametrize('mode,guard', [('contiguous',3), ('iid',0)])
def test_splits(mode, guard):
    a = split_indices(100,seed=10,mode=mode,guard=guard)
    b = split_indices(100,seed=10,mode=mode,guard=guard)
    for key in a: np.testing.assert_array_equal(a[key],b[key])
    combined = np.concatenate(list(a.values()))
    assert len(set(combined)) == 100-2*guard
    if mode == 'contiguous':
        assert min(a['validation']) - max(a['train']) == guard+1
        assert min(a['test']) - max(a['validation']) == guard+1
    else:
        assert not np.array_equal(a['train'],split_indices(100,seed=11,mode=mode)['train'])


@pytest.mark.parametrize('kwargs', [dict(n=2,seed=0),dict(n=10,seed=-1),dict(n=10,seed=0,train=.8,validation=.3),dict(n=10,seed=0,guard=10),dict(n=10,seed=0,mode='iid',guard=1),dict(n=10,seed=0,mode='guess')])
def test_invalid_splits(kwargs):
    with pytest.raises(ValueError): split_indices(**kwargs)


@pytest.mark.parametrize('suffix',['.mat','.wv'])
def test_unverified_formats_blocked(suffix):
    with pytest.raises(NotImplementedError): read_waveform('unverified'+suffix)


@pytest.mark.parametrize('model_id', MODEL_STATUS)
def test_models_explicitly_blocked(model_id):
    with pytest.raises(NotImplementedError): run_model(model_id)
