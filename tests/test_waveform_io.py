"""Explicit offline waveform I/O only; no RF or model training."""
from dataclasses import replace
from pathlib import Path
import hashlib
import json
import struct
import numpy as np
import pytest
from scipy.io import savemat,loadmat
from waveform_io import (Waveform,IOLimits,MatSelection,UnsupportedFormat,read_wv,write_wv,
    read_bin,write_bin,read_mat,write_mat,read_waveform,write_waveform)
from dpd_common import BinFormat


SOURCE=Path('/home/openclaw/.config/orca/agent-session-attachments/d00621d9-8fc9-4ea7-b258-63fe5228c6b5/xorg.wv')
SOURCE_SHA='0231c483b5469c2f77b3ef8807fc31a284a040c563970a59cb7f194a27601c44'


def wv_blob(payload=struct.pack('<hhhh',123,125,-32768,32767),samples=2,declared=9):
    return (f'{{TYPE:SMU-WV,0}}{{SAMPLES:{samples}}}{{CLOCK:1000}}{{LEVEL OFFS:8.13,0.0000}}{{WAVEFORM-{declared}:#'.encode()
            +payload+b'}')


def test_wv_independent_binary_braces_lsb_iq_and_metadata(tmp_path):
    path=tmp_path/'known.wv';raw=wv_blob();path.write_bytes(raw)
    record=read_wv(path)
    np.testing.assert_array_equal(record.iq,np.array([123+125j,-32768+32767j])/32768)
    assert record.sample_rate_hz==1000 and record.metadata['level_offs']==[8.13,0.]
    assert record.metadata['level_offs_applied'] is False
    assert record.metadata['tags']['LEVEL OFFS']=='8.13,0.0000'
    assert record.metadata['payload_bytes']==8 and record.metadata['trailing_bytes']==0
    assert record.metadata['source_sha256']==hashlib.sha256(raw).hexdigest()
    assert path.read_bytes()==raw
    with pytest.raises(ValueError):read_wv(path,expected_sha256='0'*64)
    with pytest.raises(ValueError):record.iq[0]=0
    with pytest.raises(ValueError):write_wv(record,path,level_offs=(8.13,0.),rounding='nearest_ties_even')


def test_wv_write_independent_payload_quantization_policy_and_bound(tmp_path):
    x=np.array([.25-.5j,-32767/32768+32767j/32768])
    record=Waveform(x,2000)
    path=tmp_path/'written.wv'
    result=write_wv(record,path,level_offs=(8.13,0.),rounding='nearest_ties_even')
    data=path.read_bytes()
    prefix=b'{TYPE:SMU-WV,0}{SAMPLES:2}{CLOCK:2000}{LEVEL OFFS:8.13,0}{WAVEFORM-9:#'
    assert data==prefix+struct.pack('<hhhh',8192,-16384,-32767,32767)+b'}'
    assert result['quantization']['automatic_scaling'] is False
    assert result['quantization']['component_error_bound']==.5/32768
    np.testing.assert_array_equal(read_wv(path).iq,x)
    half=Waveform(np.array([.5+1.5j,-.5-1.5j])/32768,1000)
    p=tmp_path/'half.wv';write_wv(half,p,level_offs=(0.,0.),rounding='nearest_ties_even')
    assert p.read_bytes().endswith(struct.pack('<hhhh',0,2,0,-2)+b'}')
    arbitrary=Waveform(np.array([.123456-.654321j]),1000)
    p=tmp_path/'arbitrary.wv';write_wv(arbitrary,p,level_offs=(0.,0.),rounding='nearest_ties_even')
    error=read_wv(p).iq-arbitrary.iq
    assert np.max(abs(error.real))<=.5/32768 and np.max(abs(error.imag))<=.5/32768


@pytest.mark.parametrize('bad',[b'',wv_blob()[:-1],wv_blob()+b'\n',wv_blob()[:-3],
    wv_blob(samples=1),wv_blob(samples=0),wv_blob(declared=8),wv_blob(declared=10),
    wv_blob(payload=b'1234567'),wv_blob().replace(b'SAMPLES:2',b'SAMPLES:999999999999999'),
    wv_blob().replace(b'CLOCK:1000',b'CLOCK:nan'),wv_blob().replace(b'CLOCK:1000',b'CLOCK:0'),
    wv_blob().replace(b'LEVEL OFFS:8.13,0.0000',b'LEVEL OFFS:inf,0'),
    b'{CLOCK:1000}'+wv_blob(),wv_blob().replace(b'SAMPLES:2',b'SAMPLES:2}{COMMENT:unknown'),
    wv_blob().replace(b'SMU-WV,0',b'SMU-WV,123'),wv_blob().replace(b'SMU-WV,0',b'ENCRYPTED,0'),
    wv_blob().replace(b'WAVEFORM-9',b'WWAVEFORM-9'),b'{CHECKSUM:123}'+wv_blob(),
    wv_blob()+b'{WAVEFORM-1:#}',wv_blob().replace(b':#',b':!')])
def test_wv_malformed_unsupported_and_oversize_rejected(tmp_path,bad):
    p=tmp_path/'bad.wv';p.write_bytes(bad)
    with pytest.raises(ValueError):read_wv(p)


@pytest.mark.parametrize('value',[-1+0j,1+0j,0+1j,-1j,1e100+0j])
def test_wv_writer_rejects_range_without_clipping(tmp_path,value):
    record=Waveform(np.array([value]),1000)
    with pytest.raises(ValueError):write_wv(record,tmp_path/'bad.wv',level_offs=(0.,0.),rounding='nearest_ties_even')
    assert not (tmp_path/'bad.wv').exists()


def test_limits_nonfinite_dispatch_and_no_overwrite(tmp_path):
    p=tmp_path/'small.wv';p.write_bytes(wv_blob())
    with pytest.raises(ValueError):read_wv(p,limits=IOLimits(max_samples=1))
    with pytest.raises(ValueError):read_wv(p,limits=IOLimits(max_file_bytes=32))
    with pytest.raises(ValueError):Waveform(np.array([complex(np.nan,0)]),1000)
    with pytest.raises(ValueError):Waveform(np.ones(2,complex),0)
    with pytest.raises(ValueError):Waveform(np.zeros(0,complex),1000)
    with pytest.raises(UnsupportedFormat):read_waveform(tmp_path/'unknown.foo')
    with pytest.raises(ValueError):write_wv(Waveform(np.ones(2,complex)*.1,1000),tmp_path/'x.wv',level_offs=(0,0),rounding='truncate')
    source=read_wv(p)
    with pytest.raises(ValueError):write_wv(source,tmp_path/'bad.wv',level_offs=(np.nan,0),rounding='nearest_ties_even')
    target=tmp_path/'exists.wv';target.write_bytes(b'keep')
    with pytest.raises(FileExistsError):write_wv(source,target,level_offs=(0,0),rounding='nearest_ties_even')
    assert target.read_bytes()==b'keep'


@pytest.mark.parametrize('dtype',['float32','float64'])
@pytest.mark.parametrize('endian',['little','big'])
@pytest.mark.parametrize('order',['IQ','QI','planar_IQ','planar_QI'])
def test_bin_existing_explicit_api_and_independent_bytes(tmp_path,dtype,endian,order):
    x=np.array([.125+.25j,-.5+.75j],np.complex64 if dtype=='float32' else np.complex128)
    record=Waveform(x,1e6);fmt=BinFormat(dtype,endian,order);p=tmp_path/'sample.bin'
    write_bin(record,p,fmt=fmt)
    components=[.125,.25,-.5,.75] if order=='IQ' else ([.25,.125,.75,-.5] if order=='QI' else
        ([.125,-.5,.25,.75] if order=='planar_IQ' else [.25,.75,.125,-.5]))
    assert p.read_bytes()==struct.pack(('<' if endian=='little' else '>')+('f' if dtype=='float32' else 'd')*4,*components)
    result=read_bin(p,fmt=fmt,expected_samples=2,sample_rate_hz=1e6)
    np.testing.assert_array_equal(result.iq,x)
    assert result.metadata['bin_format']==dict(dtype=dtype,endian=endian,interleave=order)
    with pytest.raises(ValueError):read_bin(p,fmt=fmt,expected_samples=3,sample_rate_hz=1e6)


@pytest.mark.parametrize('compressed',[False,True])
@pytest.mark.parametrize('dtype',[np.complex64,np.complex128])
@pytest.mark.parametrize('shape',['row','column'])
def test_mat_v5_complex_precision_shape_rate_and_official_readback(tmp_path,compressed,dtype,shape):
    x=np.array([.123456+.2j,-.3+.876543j,0j],dtype=dtype)
    dimensions=(1,3) if shape=='row' else (3,1)
    src=tmp_path/'source.mat';savemat(src,{'signal':x.reshape(dimensions,order='F'),'fs':np.array([[1e6]],np.float64)},do_compression=compressed)
    before=src.read_bytes()
    selection=MatSelection(complex_variable='signal',shape=shape,sample_rate_variable='fs')
    record=read_mat(src,selection=selection)
    np.testing.assert_array_equal(record.iq,x)
    assert record.iq.dtype==np.dtype(dtype)
    assert record.metadata['mat_shape']==list(dimensions)
    assert record.metadata['column_order']=='F'
    assert record.metadata['mat_version']==[1,0]
    dst=tmp_path/'roundtrip.mat';write_mat(record,dst,selection=selection,compression=compressed,endian='preserve')
    independent=loadmat(dst,appendmat=False,squeeze_me=False,mat_dtype=False,verify_compressed_data_integrity=True,spmatrix=False)
    assert independent['signal'].dtype==dtype and independent['signal'].shape==dimensions
    np.testing.assert_array_equal(independent['signal'].ravel(order='F'),x)
    np.testing.assert_array_equal(read_mat(dst,selection=selection).iq,x)
    assert struct.unpack('<I',dst.read_bytes()[128:132])[0]==(15 if compressed else 14)
    assert src.read_bytes()==before


def test_mat_separate_explicit_iq_variables_and_rate_argument(tmp_path):
    p=tmp_path/'iq.mat'
    i=np.array([[.25],[-.5]],np.float32);q=np.array([[.75],[.125]],np.float32)
    savemat(p,{'real_i':i,'imag_q':q,'unselected':np.ones((2,2))})
    selection=MatSelection(i_variable='real_i',q_variable='imag_q',shape='column',sample_rate_hz=1234)
    r=read_mat(p,selection=selection)
    assert r.iq.dtype==np.complex64
    np.testing.assert_array_equal(r.iq,(i[:,0]+1j*q[:,0]))
    out=tmp_path/'iq-out.mat';write_mat(r,out,selection=selection,compression=True,endian='little')
    raw=loadmat(out,spmatrix=False)
    np.testing.assert_array_equal(raw['real_i'],i);np.testing.assert_array_equal(raw['imag_q'],q)
    assert 'unselected' not in raw
    assert 'unselected' in r.metadata['variable_inventory']


def big_endian_mat():
    def element(kind,payload):return struct.pack('>II',kind,len(payload))+payload+b'\0'*((-len(payload))%8)
    flags=element(6,struct.pack('>II',6|0x800,0))
    dims=element(5,struct.pack('>ii',2,1));name=element(1,b'wave')
    real=element(9,struct.pack('>dd',.25,-.5));imag=element(9,struct.pack('>dd',.75,.125))
    header=b'MATLAB 5.0 MAT-file, independent big-endian test'.ljust(116,b' ')+b'\0'*8+struct.pack('>H',0x100)+b'MI'
    return header+element(14,flags+dims+name+real+imag)


def test_mat_independent_big_endian_fixture_and_explicit_write_limitation(tmp_path):
    p=tmp_path/'big.mat';p.write_bytes(big_endian_mat())
    selection=MatSelection(complex_variable='wave',shape='column',sample_rate_hz=1000)
    r=read_mat(p,selection=selection)
    np.testing.assert_array_equal(r.iq,[.25+.75j,-.5+.125j])
    assert r.metadata['source_endian']=='big'
    with pytest.raises(UnsupportedFormat):write_mat(r,tmp_path/'preserve.mat',selection=selection,compression=False,endian='preserve')
    out=tmp_path/'explicit-little.mat';write_mat(r,out,selection=selection,compression=False,endian='little')
    assert out.read_bytes()[126:128]==b'IM'
    np.testing.assert_array_equal(read_mat(out,selection=selection).iq,r.iq)


@pytest.mark.parametrize('kind',['missing','real-not-complex','matrix','nan','rate','rate-conflict','iq-shape','iq-precision','cell','empty','v4','v73','duplicates'])
def test_mat_unsupported_ambiguous_or_malformed(tmp_path,kind):
    p=tmp_path/'bad.mat';selection=MatSelection(complex_variable='wave',shape='column',sample_rate_variable='fs')
    values={'wave':np.array([[.25+.5j],[.125-.5j]]),'fs':np.array([[1000.]])}
    if kind=='missing':values.pop('wave')
    elif kind=='real-not-complex':values['wave']=np.ones((2,1))
    elif kind=='matrix':values['wave']=np.ones((2,2),complex)
    elif kind=='nan':values['wave'][0,0]=np.nan
    elif kind=='rate':values['fs']=np.array([[np.inf]])
    elif kind=='rate-conflict':selection=replace(selection,sample_rate_hz=2000)
    elif kind in ('iq-shape','iq-precision'):
        selection=MatSelection(i_variable='I',q_variable='Q',shape='column',sample_rate_hz=1000)
        values={'I':np.ones((2,1),np.float32),'Q':np.ones((3,1) if kind=='iq-shape' else (2,1),np.float64)}
    elif kind=='cell':values['wave']=np.array([[{'inside':1}]],object)
    elif kind=='empty':values['wave']=np.empty((0,1),complex)
    if kind=='v4':savemat(p,values,format='4')
    elif kind=='v73':p.write_bytes(b'MATLAB 7.3 MAT-file'.ljust(512,b' ')+b'\x89HDF\r\n\x1a\n')
    elif kind=='duplicates':
        savemat(p,values);payload=p.read_bytes();p.write_bytes(payload+payload[128:])
    else:savemat(p,values)
    with pytest.raises(ValueError):read_mat(p,selection=selection)


@pytest.mark.parametrize('kwargs',[dict(complex_variable='wave',shape='column'),
    dict(complex_variable='wave',i_variable='I',q_variable='Q',shape='column',sample_rate_hz=1),
    dict(complex_variable='wave',shape='guess',sample_rate_hz=1),
    dict(i_variable='I',q_variable='I',shape='column',sample_rate_hz=1),
    dict(complex_variable='fs',sample_rate_variable='fs',shape='column'),
    dict(complex_variable='_hidden',shape='column',sample_rate_hz=1)])
def test_mat_explicit_selection_required(kwargs):
    with pytest.raises(ValueError):MatSelection(**kwargs)


def test_mat_size_preflight_and_bin_finite(tmp_path):
    p=tmp_path/'large.mat';savemat(p,{'wave':np.ones((10,1),complex)})
    selection=MatSelection(complex_variable='wave',shape='column',sample_rate_hz=1)
    with pytest.raises(ValueError):read_mat(p,selection=selection,limits=IOLimits(max_samples=2))
    p=tmp_path/'bad.bin';p.write_bytes(struct.pack('<ff',float('nan'),0))
    with pytest.raises(ValueError):read_bin(p,fmt=BinFormat('float32','little','IQ'),expected_samples=1,sample_rate_hz=1)


def test_compressed_corruption_and_large_declared_mat_dimensions(tmp_path):
    p=tmp_path/'compressed.mat';savemat(p,{'wave':np.ones((10,1),complex)},do_compression=True)
    p.write_bytes(p.read_bytes()[:-5])
    selection=MatSelection(complex_variable='wave',shape='column',sample_rate_hz=1)
    with pytest.raises(ValueError):read_mat(p,selection=selection)
    p=tmp_path/'huge.mat'
    p.write_bytes(big_endian_mat().replace(struct.pack('>ii',2,1),struct.pack('>ii',2_000_000_000,1)))
    selection=MatSelection(complex_variable='wave',shape='column',sample_rate_hz=1)
    with pytest.raises(ValueError,match='limit'):read_mat(p,selection=selection)


def test_rate_integer_precision_and_bin_endian_preserve_is_explicit(tmp_path):
    p=tmp_path/'rate.mat';savemat(p,{'wave':np.ones((2,1),complex),'fs':np.array([[2**53+1]],np.uint64)})
    selection=MatSelection(complex_variable='wave',shape='column',sample_rate_variable='fs')
    with pytest.raises(ValueError,match='representable'):read_mat(p,selection=selection)
    p=tmp_path/'big.bin';p.write_bytes(struct.pack('>ff',.25,.5))
    record=read_bin(p,fmt=BinFormat('float32','big','IQ'),expected_samples=1,sample_rate_hz=1000)
    assert record.metadata['source_endian']=='big'
    selection=MatSelection(complex_variable='wave',shape='column',sample_rate_hz=1000)
    with pytest.raises(UnsupportedFormat):write_mat(record,tmp_path/'preserve.mat',selection=selection,compression=False,endian='preserve')


def test_writer_header_limits_and_dispatch_no_source_overwrite(tmp_path):
    p=tmp_path/'source.wv';p.write_bytes(wv_blob(payload=struct.pack('<hhhh',123,125,-32767,32767)))
    record=read_waveform(p)
    with pytest.raises(ValueError):write_waveform(record,p,level_offs=(8.13,0),rounding='nearest_ties_even')
    out=tmp_path/'out.wv'
    with pytest.raises(ValueError):write_wv(record,out,level_offs=(8.13,0),rounding='nearest_ties_even',limits=IOLimits(max_tag_bytes=8))
    assert not out.exists()


def test_real_xorg_read_only_metadata_and_prior_stat_match():
    prior=json.loads(Path('results/history/xorg_analysis.json').read_text())
    before=hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    assert before==SOURCE_SHA
    r=read_wv(SOURCE,expected_sha256=SOURCE_SHA)
    assert r.iq.size==1966080 and r.sample_rate_hz==1966080000
    assert r.metadata['tags']==prior['header']
    assert r.metadata['payload_start']==93 and r.metadata['payload_stop_exclusive']==7864413
    assert float(np.max(abs(r.iq)))*32768==pytest.approx(prior['digital']['peak_complex_counts'],abs=1e-8)
    assert float(np.sqrt(np.mean(abs(r.iq)**2)))*32768==pytest.approx(prior['digital']['rms_complex_counts'],abs=1e-8)
    assert hashlib.sha256(SOURCE.read_bytes()).hexdigest()==before
