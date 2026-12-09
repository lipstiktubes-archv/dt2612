from dataclasses import replace
import math
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
import pytest
from data_contract import IQRecord
from metrics import ComparisonSpec, nmse, power_spectrum, aclr, am_data
from plots import plot_power_spectrum, plot_am_am, plot_am_pm


def records(x, y=None, fs=1024):
    x = np.asarray(x, dtype=complex)
    y = x.copy() if y is None else np.asarray(y, dtype=complex)
    metadata = dict(provenance='mock', waveform_id='synthetic-w', capture_group_id='synthetic-c',
        operating_point_id='synthetic-op', sample_rate_hz=fs, units='digital_arbitrary',
        reference_plane='synthetic-output-plane', valid_start=0, valid_stop=len(x),
        alignment_rule_id='fixed-identity-v1', alignment_basis='none', delay_samples=0,
        phase_rad=0, applied_gain=1, target_linear_gain=1, normalization_history=(),
        source_path='synthetic://fixture', source_format='complex128', trigger_or_time='synthetic-0')
    target = IQRecord(record_id='target',role='target',iq=x,**metadata)
    drive = IQRecord(record_id='drive',role='drive',iq=x,**metadata)
    output = IQRecord(record_id='output',role='observed_pa_output',iq=y,corresponding_drive_id='drive',**metadata)
    spec = ComparisonSpec('target','drive','output',(0,len(x)))
    return target,drive,output,spec


def tone_data():
    t = np.arange(1024)/1024
    x = np.exp(2j*np.pi*32*t) + .1*np.exp(-2j*np.pi*160*t) + .01*np.exp(2j*np.pi*160*t)
    return records(x)


def aclr_args():
    return dict(valid_interval=(0,1024),nfft=1024,window='rectangular',center_hz=0,
        observed_band_hz=(-512,512),main_band_hz=(0,64),left_band_hz=(-192,-128),right_band_hz=(128,192))


@pytest.mark.parametrize('factor,expected',[(1.1,-20),(2,0),(0,0)])
def test_known_nmse_no_gain_fit(factor,expected):
    t,d,o,s = records(np.array([1+1j,.5j,-1j]),factor*np.array([1+1j,.5j,-1j]))
    r = nmse(t,o,d,comparison=s)
    assert r['nmse_db'] == pytest.approx(expected)
    assert r['gain_fit'] is False and r['provenance'] == 'mock'


def test_nmse_perfect_zero_and_valid_interval():
    t,d,o,s = records([1,1,1],[9,1,9])
    r = nmse(t,o,d,comparison=replace(s,valid_interval=(1,2)))
    assert r['nmse_db'] == -math.inf and r['sample_count'] == 1
    t,d,o,s = records([0,0])
    r = nmse(t,o,d,comparison=s)
    assert r['status'] == 'unevaluated' and r['nmse_db'] is None


@pytest.mark.parametrize('key,value',[('units','V'),('reference_plane','different'),('alignment_rule_id','test-fit'),
    ('sample_rate_hz',2048),('waveform_id','wrong'),('target_linear_gain',2),('provenance','measured')])
def test_nmse_incompatible_target(key,value):
    t,d,o,s = records([1,2])
    with pytest.raises(ValueError): nmse(replace(t,**{key:value}),o,d,comparison=s)


@pytest.mark.parametrize('interval',[None,[0,2],(0,0),(-1,2),(0,3),(True,2)])
def test_invalid_interval(interval):
    t,d,o,s = records([1,2])
    with pytest.raises(ValueError): nmse(t,o,d,comparison=replace(s,valid_interval=interval))


def test_explicit_pairing_and_provenance_gates():
    t,d,o,s = records([1,2])
    with pytest.raises(ValueError): nmse(t,o,d,comparison=replace(s,target_record_id='other'))
    with pytest.raises(TypeError): nmse(t,o,d)
    with pytest.raises(ValueError): nmse(d,o,d,comparison=s)
    for wrong_drive in (replace(d,record_id='new-drive'),replace(d,provenance='measured'),replace(d,operating_point_id='other'),replace(d,sample_rate_hz=2048),replace(d,alignment_rule_id='different'),replace(d,alignment_basis='train')):
        with pytest.raises(ValueError): nmse(t,o,wrong_drive,comparison=s)
        with pytest.raises(ValueError): am_data(wrong_drive,o,valid_interval=(0,2),zero_threshold=0,phase_policy='principal')
        with pytest.raises(ValueError): power_spectrum(o,drive=wrong_drive,valid_interval=(0,2),nfft=2,window='rectangular',center_hz=0)
    with pytest.raises(ValueError): power_spectrum(o,valid_interval=(0,2),nfft=2,window='rectangular',center_hz=0)
    with pytest.raises(ValueError): power_spectrum(replace(t,provenance='unevaluated'),valid_interval=(0,2),nfft=2,window='rectangular',center_hz=0)


@pytest.mark.parametrize('window',['rectangular','hann_periodic'])
@pytest.mark.parametrize('nfft',[1024,2048])
def test_psd_tone_parseval(window,nfft):
    x = .5*np.exp(2j*np.pi*32*np.arange(1024)/1024)
    t,_,_,_ = records(x)
    r = power_spectrum(t,valid_interval=(0,1024),nfft=nfft,window=window,center_hz=1e6)
    assert r['integrated_power'] == pytest.approx(.25)
    assert r['frequency_hz'][np.argmax(r['psd'])] == pytest.approx(1e6+32)
    assert r['df_hz'] == 1024/nfft
    assert r['absolute_rf_power'] is False
    assert r['psd_units'] == '(digital_arbitrary)^2/Hz'
    assert r['method'] == 'fft_periodogram_not_FSW'


def test_psd_no_detrend_and_weighted_normalization():
    t,_,_,_ = records(np.ones(8))
    assert power_spectrum(t,valid_interval=(0,8),nfft=8,window='rectangular',center_hz=0)['integrated_power'] == pytest.approx(1)
    x = np.arange(8)+1j
    t,_,_,_ = records(x)
    w = np.hanning(9)[:-1]
    r = power_spectrum(t,valid_interval=(0,8),nfft=16,window='hann_periodic',center_hz=0)
    assert r['integrated_power'] == pytest.approx(np.sum(np.abs(x*w)**2)/np.sum(w*w))


@pytest.mark.parametrize('kwargs',[dict(nfft=0),dict(nfft=2),dict(nfft=True),dict(window='guess'),dict(center_hz=float('nan'))])
def test_invalid_fft(kwargs):
    t,_,_,_ = records([1,2,3,4])
    params = dict(valid_interval=(0,4),nfft=4,window='rectangular',center_hz=0)|kwargs
    with pytest.raises(ValueError): power_spectrum(t,**params)


def test_known_tone_band_powers_and_aclr():
    _,d,o,_ = tone_data()
    r = aclr(o,d,**aclr_args())
    assert r['main_power'] == pytest.approx(1)
    assert r['left']['adjacent_power'] == pytest.approx(.01)
    assert r['right']['adjacent_power'] == pytest.approx(.0001)
    assert r['left']['aclr_db'] == pytest.approx(20)
    assert r['right']['aclr_db'] == pytest.approx(40)
    assert r['method'] == 'fft_periodogram_not_FSW' and r['provenance'] == 'mock'


def test_aclr_side_specific_missing_coverage():
    _,d,o,_ = tone_data()
    r = aclr(o,d,**(aclr_args()|dict(observed_band_hz=(-100,512))))
    assert r['left']['status'] == 'unevaluated' and r['left']['aclr_db'] is None
    assert r['right']['aclr_db'] == pytest.approx(40)
    r = aclr(o,d,**(aclr_args()|dict(right_band_hz=None)))
    assert r['left']['aclr_db'] == pytest.approx(20)
    assert r['right']['status'] == 'unevaluated'
    for params in (dict(main_band_hz=None),dict(observed_band_hz=None),dict(observed_band_hz=(100,512))):
        r = aclr(o,d,**(aclr_args()|params))
        assert all(r[side]['status'] == 'unevaluated' and r[side]['reason'] for side in ('left','right'))


@pytest.mark.parametrize('kwargs',[dict(main_band_hz=(1,0)),dict(left_band_hz=(-10,10)),dict(right_band_hz=(10,20)),
    dict(observed_band_hz=(-600,512)),dict(left_band_hz=(float('nan'),0)),dict(main_band_hz='guess')])
def test_invalid_aclr_bands(kwargs):
    _,d,o,_ = tone_data()
    with pytest.raises(ValueError): aclr(o,d,**(aclr_args()|kwargs))


def test_aclr_no_bins_zero_power_and_wrong_drive():
    _,d,o,_ = tone_data()
    r = aclr(o,d,**(aclr_args()|dict(left_band_hz=(-160.9,-160.1))))
    assert r['left']['status'] == 'unevaluated' and 'bin' in r['left']['reason']
    with pytest.raises(ValueError): aclr(o,replace(d,record_id='new'),**aclr_args())
    _,d,o,_ = records(np.zeros(1024))
    r = aclr(o,d,**aclr_args())
    assert r['left']['aclr_db'] is None and r['right']['aclr_db'] is None


def test_am_am_known_gain_phase_wrap_zero_handling():
    x = np.array([0,1,2,1,1,1],dtype=complex)
    y = np.array([1,2j,4*np.exp(1j*np.pi),2*np.exp(1j*3*np.pi/2),0,1e-9j])
    _,d,o,_ = records(x,y)
    r = am_data(d,o,valid_interval=(0,6),zero_threshold=1e-8,phase_policy='principal')
    np.testing.assert_allclose(r['input_amplitude'],np.abs(x))
    np.testing.assert_allclose(r['output_amplitude'],np.abs(y))
    np.testing.assert_allclose(r['phase_difference_rad'][1:4],[np.pi/2,-np.pi,-np.pi/2])
    assert np.all(np.isnan(r['phase_difference_rad'][[0,4,5]]))
    assert r['excluded_phase_samples'] == 3


@pytest.mark.parametrize('kwargs',[dict(zero_threshold=-1),dict(zero_threshold=float('nan')),dict(zero_threshold=True),dict(phase_policy='unwrap')])
def test_invalid_phase_policy(kwargs):
    _,d,o,_ = records([1,2])
    with pytest.raises(ValueError): am_data(d,o,**(dict(valid_interval=(0,2),zero_threshold=0,phase_policy='principal')|kwargs))


def test_plot_artifacts_and_input_unchanged(tmp_path):
    _,d,o,_ = tone_data()
    before = o.iq.copy()
    spectrum_ax,spectrum = plot_power_spectrum(o,drive=d,valid_interval=(0,1024),nfft=1024,window='rectangular',center_hz=0)
    amplitude_ax,amp = plot_am_am(d,o,valid_interval=(0,1024))
    phase_ax,phase = plot_am_pm(d,o,valid_interval=(0,1024),zero_threshold=0,phase_policy='principal')
    for i,ax in enumerate((spectrum_ax,amplitude_ax,phase_ax)):
        path = tmp_path/f'plot-{i}.png'
        ax.figure.savefig(path)
        image = plt.imread(path)
        assert image.ndim == 3 and image.size > 0
        plt.close(ax.figure)
    np.testing.assert_array_equal(o.iq,before)
    assert spectrum['provenance'] == amp['provenance'] == phase['provenance'] == 'mock'


def test_declared_valid_region_and_numerical_boundaries():
    t,d,o,s = records([1,2,3])
    with pytest.raises(ValueError): nmse(replace(t,valid_start=1),o,d,comparison=s)
    t,d,o,s = records([1e200+0j])
    with pytest.raises(ValueError): nmse(t,o,d,comparison=s)
    with pytest.raises(ValueError): power_spectrum(t,valid_interval=(0,1),nfft=1,window='rectangular',center_hz=0)
    t,d,o,s = records([1+0j])
    with pytest.raises(ValueError): power_spectrum(t,valid_interval=(0,1),nfft=1,window='hann_periodic',center_hz=0)
    _,d,o,_ = records([0j,0j])
    r = am_data(d,o,valid_interval=(0,2),zero_threshold=0,phase_policy='principal')
    assert r['excluded_phase_samples'] == 2 and np.all(np.isnan(r['phase_difference_rad']))

