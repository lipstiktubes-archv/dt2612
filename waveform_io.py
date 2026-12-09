"""Explicit offline BIN / narrow SMU-WV / selected-variable MAT v5 I/O.

No RF scaling, guessed variables, training, implicit normalization or clipping.
SMU-WV support is only the exact TYPE=SMU-WV,0 single unencrypted IQ variant.
"""
from dataclasses import asdict,dataclass,field
from pathlib import Path
import argparse
import hashlib
import json
import math
import re
import struct
import sys
import numpy as np
from dpd_common import (BinFormat,positive,integer,validate_iq,
                       read_bin as _read_bin,write_bin as _write_bin)


class UnsupportedFormat(ValueError):
    """A specifically unsupported variant, never a silently guessed layout."""


@dataclass(frozen=True)
class IOLimits:
    max_file_bytes: int=64*1024*1024
    max_samples: int=8_000_000
    max_header_bytes: int=8192
    max_tag_bytes: int=512
    max_mat_variables: int=64

    def __post_init__(self):
        for name,value in asdict(self).items():integer(value,name)


@dataclass(frozen=True)
class Waveform:
    iq: np.ndarray
    sample_rate_hz: float
    metadata: dict=field(default_factory=dict)
    source_path: str | None=None

    def __post_init__(self):
        positive(self.sample_rate_hz,'sample_rate_hz')
        x=validate_iq(self.iq).copy()
        if x.dtype.kind!='c' or x.dtype.itemsize not in (8,16):raise ValueError('complex64/complex128 waveform required')
        x.flags.writeable=False
        object.__setattr__(self,'iq',x)
        if not isinstance(self.metadata,dict):raise ValueError('Explicit metadata dictionary required')
        if self.source_path is not None:object.__setattr__(self,'source_path',str(Path(self.source_path).resolve()))


def _limit(limits):
    if not isinstance(limits,IOLimits):raise ValueError('IOLimits required')


def _source_size(path,limits):
    _limit(limits);path=Path(path)
    if not path.is_file():raise ValueError('Regular input file required')
    size=path.stat().st_size
    if not 0<size<=limits.max_file_bytes:raise ValueError('Empty file or file-size limit exceeded')
    return size


def _sample_count(samples,limits):
    integer(samples,'samples')
    if samples>limits.max_samples:raise ValueError('Declared sample count exceeds configured limit')


def _bytes(path,limits):
    _source_size(path,limits)
    with Path(path).open('rb') as stream:raw=stream.read(limits.max_file_bytes+1)
    if len(raw)>limits.max_file_bytes:raise ValueError('File grew past size limit')
    return raw


def _sha(raw):return hashlib.sha256(raw).hexdigest()


def _expected_sha(actual,expected):
    if expected is not None:
        if not isinstance(expected,str) or not re.fullmatch('[0-9a-f]{64}',expected):raise ValueError('Expected SHA256 must be exact lowercase 64-hex')
        if actual!=expected:raise ValueError('Source SHA256 mismatch')


def _destination(record,path):
    if not isinstance(record,Waveform):raise ValueError('Waveform required')
    validate_iq(record.iq)
    path=Path(path)
    if record.source_path is not None and path.resolve()==Path(record.source_path):raise ValueError('Raw source overwrite forbidden')
    if path.exists():raise FileExistsError(f'No overwrite allowed: {path}')
    if not path.parent.is_dir():raise ValueError('Output parent must already exist')
    return path


def _write_bytes(record,path,data,limits):
    path=_destination(record,path);_limit(limits)
    if not 0<len(data)<=limits.max_file_bytes:raise ValueError('Output file-size limit exceeded')
    with path.open('xb') as stream:stream.write(data)
    return path


def read_bin(path,*,fmt,expected_samples,sample_rate_hz,limits=IOLimits()):
    """BIN bytes -> owned complex128 Waveform(N,), with explicit Hz clock.

    입력 component dtype/endian/IQ 순서/표본수는 fmt와 count로 지정합니다.
    단위·기준면은 caller가 부여하며 RF scaling/정규화/resampling은 없습니다.
    정확한 byte count와 전후 SHA256을 검사하고 원 파일은 수정하지 않습니다.
    """
    _limit(limits);_sample_count(expected_samples,limits);positive(sample_rate_hz,'sample_rate_hz')
    if not isinstance(fmt,BinFormat):raise ValueError('Explicit BinFormat required')
    size=_source_size(path,limits)
    if size!=expected_samples*2*fmt.numpy_dtype.itemsize:raise ValueError('BIN byte length/sample declaration mismatch')
    # Actual existing project API; no alternate interpretation or physical scaling.
    before=_sha(_bytes(path,limits))
    iq=_read_bin(path,fmt=fmt,expected_samples=expected_samples)
    raw=_bytes(path,limits)
    if _sha(raw)!=before:raise ValueError('BIN source changed during legacy API read')
    return Waveform(iq,sample_rate_hz,dict(format='bin',bin_format=asdict(fmt),source_sha256=_sha(raw),
        source_endian=fmt.endian,
        source_bytes=len(raw),samples=expected_samples,sample_rate_origin='explicit argument',
        complex_dtype=str(iq.dtype),component_dtype=fmt.numpy_dtype.str,scaling_applied=False),str(path))


def write_bin(record,path,*,fmt,limits=IOLimits()):
    """Waveform(N,) -> exclusive new BIN plus format/rate/hash audit dict.

    Hz clock is sidecar/audit only (BIN has no header); caller must preserve it.
    float32 selection quantizes components; no clipping or RF scaling occurs.
    원본/기존 목적지 덮어쓰기는 거부하며 부모 디렉터리는 먼저 생성해야 합니다.
    """
    path=_destination(record,path);_limit(limits);_sample_count(record.iq.size,limits)
    if not isinstance(fmt,BinFormat):raise ValueError('Explicit BinFormat required')
    if record.iq.size*2*fmt.numpy_dtype.itemsize>limits.max_file_bytes:raise ValueError('BIN output size limit exceeded')
    # Keep the unchanged legacy writer away from the destination/source: stage
    # in a private directory (runtime TMPDIR), then publish with exclusive open.
    import tempfile
    with tempfile.TemporaryDirectory(prefix='waveform-io-') as directory:
        staged=Path(directory)/'encoded.bin'
        _write_bin(staged,record.iq,fmt=fmt)
        _write_bytes(record,path,_bytes(staged,limits),limits)
    return dict(format='bin',path=str(path.resolve()),samples=record.iq.size,bin_format=asdict(fmt),
        sample_rate_hz=record.sample_rate_hz,sample_rate_embedded=False,automatic_scaling=False,
        source_complex_dtype=str(record.iq.dtype),component_dtype=fmt.numpy_dtype.str,
        source_preserved=True,sha256=_sha(_bytes(path,limits)))


def _decimal(value,name):
    if not re.fullmatch(r'[0-9]+',value):raise ValueError(f'{name} must be unsigned decimal')
    if len(value)>20:raise ValueError(f'{name} declaration too large')
    return int(value)


def _finite_number(value,name):
    if not re.fullmatch(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?',value):
        raise ValueError(f'Invalid finite numeric {name}')
    number=float(value)
    if not math.isfinite(number):raise ValueError(f'Nonfinite {name}')
    return number


def _level(value):
    parts=value.split(',')
    if len(parts)!=2:raise ValueError('LEVEL OFFS must have exactly two explicit finite values')
    return tuple(_finite_number(v,'LEVEL OFFS') for v in parts)


def read_wv(path,*,limits=IOLimits(),expected_sha256=None):
    """Supported SMU-WV signed16 subset -> Waveform complex128(N,), header Hz.

    optional expected_sha256 binds the exact source version. LEVEL OFFS is
    metadata, not permission to infer RF power/scaling. 지원하지 않는 header/
    encrypted variant는 거부하며 단위/역할은 caller가 별도 지정합니다. 읽기 전용.
    """
    raw=_bytes(path,limits);digest=_sha(raw);_expected_sha(digest,expected_sha256)
    position=0;tags={};allowed={'TYPE','SAMPLES','CLOCK','LEVEL OFFS'}
    while True:
        if position>=limits.max_header_bytes or raw[position:position+1]!=b'{':raise ValueError('Missing/bounded ASCII WV declaration')
        colon=raw.find(b':',position+1,min(position+limits.max_tag_bytes,len(raw)))
        if colon<0:raise ValueError('Unterminated/oversized WV declaration')
        try:key=raw[position+1:colon].decode('ascii')
        except UnicodeDecodeError as exc:raise ValueError('Non-ASCII WV tag name') from exc
        if key.startswith('WAVEFORM-'):
            declared=_decimal(key[len('WAVEFORM-'):],'WAVEFORM length')
            if set(tags)!=allowed:raise UnsupportedFormat('WV requires exactly TYPE/SAMPLES/CLOCK/LEVEL OFFS before single WAVEFORM')
            if tags['TYPE']!='SMU-WV,0':raise UnsupportedFormat('Only SMU-WV,0 is supported; nonzero TYPE suffix/checksum/encrypted variants rejected')
            samples=_decimal(tags['SAMPLES'],'SAMPLES');_sample_count(samples,limits)
            clock=_finite_number(tags['CLOCK'],'CLOCK');positive(clock,'CLOCK')
            level=_level(tags['LEVEL OFFS'])
            if declared!=samples*4+1:raise ValueError('WAVEFORM length must be 4*SAMPLES+1 including #')
            if colon+2>limits.max_header_bytes:raise ValueError('WV header-size limit exceeded')
            if raw[colon+1:colon+2]!=b'#':raise ValueError('Missing WV binary marker #')
            payload_start=colon+2;payload_stop=payload_start+declared-1
            if payload_stop>=len(raw) or raw[payload_stop:payload_stop+1]!=b'}':raise ValueError('Truncated/odd WV payload or wrong closing brace')
            if payload_stop+1!=len(raw):raise UnsupportedFormat('Trailing bytes/multiple WV segments unsupported')
            # Never scan binary braces or split binary bytes using a text regex.
            codes=np.frombuffer(raw,dtype='<i2',count=2*samples,offset=payload_start).reshape(samples,2)
            iq=(codes[:,0].astype(np.float64)+1j*codes[:,1].astype(np.float64))/32768
            metadata=dict(format='wv',variant='SMU-WV,0/single/uncompressed/16-bit LSB-first interleaved I,Q',
                tags=tags,samples=samples,source_bytes=len(raw),source_sha256=digest,source_endian='little',
                component_dtype='<i2',complex_dtype='complex128',iq_order='IQ',digital_scale=1/32768,
                level_offs=list(level),level_offs_applied=False,rf_gain_inferred=False,
                declared_waveform_length=declared,payload_start=payload_start,payload_stop_exclusive=payload_stop,
                payload_bytes=payload_stop-payload_start,closing_brace_offset=payload_stop,trailing_bytes=0,
                checksum_validation='No guessed checksum algorithm; only exact TYPE SMU-WV,0; checksum-bearing tags/suffixes unsupported')
            return Waveform(iq,clock,metadata,str(path))
        if key not in allowed:raise UnsupportedFormat(f'Unsupported WV tag/variant {key!r}; checksum/encrypted/multisegment/unknown tags not ignored')
        if key in tags:raise ValueError(f'Conflicting duplicate WV tag {key}')
        end=raw.find(b'}',colon+1,min(position+limits.max_tag_bytes,len(raw)))
        if end<0:raise ValueError('Unterminated/oversized ASCII WV tag')
        try:value=raw[colon+1:end].decode('ascii')
        except UnicodeDecodeError as exc:raise ValueError('Non-ASCII WV metadata') from exc
        if '{' in value:raise ValueError('Malformed nested WV tag')
        tags[key]=value;position=end+1


def write_wv(record,path,*,level_offs,rounding,limits=IOLimits()):
    _destination(record,path);_limit(limits);_sample_count(record.iq.size,limits)
    if rounding!='nearest_ties_even':raise ValueError('Explicit nearest_ties_even WV quantization required')
    if not isinstance(level_offs,tuple) or len(level_offs)!=2:raise ValueError('Explicit LEVEL OFFS tuple required')
    for value in level_offs:
        if isinstance(value,bool) or not isinstance(value,(int,float,np.number)) or not math.isfinite(value):raise ValueError('Finite LEVEL OFFS required')
    # Conservative generator range +/-32767 from supplied R&S format basis.
    # Reader accepts stored -32768; writer intentionally does NOT promise it is
    # a device-compatible generator value and rejects -1 digital coordinate.
    components=np.column_stack((record.iq.real,record.iq.imag)).astype(np.float64)
    maximum=32767/32768
    if np.any(components < -maximum) or np.any(components > maximum):raise ValueError('WV writer component range +/-32767/32768 exceeded; no clipping or scaling')
    codes=np.rint(components*32768).astype('<i2')
    error=codes.astype(np.float64)/32768-components
    clock=format(float(record.sample_rate_hz),'.17g')
    level=','.join(str(int(v)) if float(v).is_integer() and abs(v)<1e16 else repr(float(v)) for v in level_offs)
    # Preserve exact source spelling of supported clock/level tags when their
    # numeric values are unchanged; never infer or apply RF LEVEL OFFS gain.
    tags=record.metadata.get('tags',{})
    if 'CLOCK' in tags and _finite_number(tags['CLOCK'],'CLOCK')==record.sample_rate_hz:clock=tags['CLOCK']
    if 'LEVEL OFFS' in tags and _level(tags['LEVEL OFFS'])==tuple(level_offs):level=tags['LEVEL OFFS']
    declarations=[f'{{TYPE:SMU-WV,0}}',f'{{SAMPLES:{len(record.iq)}}}',f'{{CLOCK:{clock}}}',
                  f'{{LEVEL OFFS:{level}}}',f'{{WAVEFORM-{len(record.iq)*4+1}:#']
    if any(len(part.encode('ascii'))>limits.max_tag_bytes for part in declarations):raise ValueError('WV output tag-size limit exceeded')
    header=''.join(declarations).encode('ascii')
    if len(header)>limits.max_header_bytes:raise ValueError('WV output header-size limit exceeded')
    data=header+codes.tobytes(order='C')+b'}';path=_write_bytes(record,path,data,limits)
    return dict(format='wv',path=str(path.resolve()),variant='SMU-WV,0 single IQ variant only',samples=len(record.iq),
        sample_rate_hz=record.sample_rate_hz,level_offs=list(level_offs),level_offs_applied=False,rf_gain_inferred=False,
        quantization=dict(rounding=rounding,component_range=[-maximum,maximum],reader_accepts_negative_32768=True,
            automatic_scaling=False,clipping=False,lsb=1/32768,component_error_bound=.5/32768,
            complex_error_bound=float(np.sqrt(2)*.5/32768),measured_max_component_error=float(np.max(abs(error)))),
        checksum='Only exact SMU-WV,0; checksum variants not written',instrument_playback_verified=False,sha256=_sha(data))


@dataclass(frozen=True)
class MatSelection:
    shape: str
    complex_variable: str | None=None
    i_variable: str | None=None
    q_variable: str | None=None
    sample_rate_variable: str | None=None
    sample_rate_hz: float | None=None

    def __post_init__(self):
        complex_mode=self.complex_variable is not None
        if complex_mode:
            if self.i_variable is not None or self.q_variable is not None:raise ValueError('Choose complex variable OR separate named I/Q vectors')
        elif self.i_variable is None or self.q_variable is None:raise ValueError('Explicit complex variable or I/Q variable pair required')
        if self.shape not in ('row','column'):raise ValueError('Explicit row/column vector orientation required')
        names=[v for v in (self.complex_variable,self.i_variable,self.q_variable,self.sample_rate_variable) if v is not None]
        if any(not isinstance(v,str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,62}',v) for v in names):raise ValueError('Explicit MATLAB identifiers required (no silent ignored names)')
        if len(set(names))!=len(names):raise ValueError('Conflicting selected MAT variable names')
        if self.sample_rate_variable is None and self.sample_rate_hz is None:raise ValueError('Explicit sample-rate variable or argument required')
        if self.sample_rate_hz is not None:positive(self.sample_rate_hz,'sample_rate_hz')

    @property
    def waveform_variables(self):return (self.complex_variable,) if self.complex_variable is not None else (self.i_variable,self.q_variable)


def _scipy():
    try:
        from scipy.io import loadmat,savemat,whosmat
        from scipy.io.matlab import matfile_version
    except ImportError as exc:raise UnsupportedFormat('MAT v5 requires project-venv SciPy; no automatic installation') from exc
    return loadmat,savemat,whosmat,matfile_version


def _orientation(shape,selection,limits):
    if len(shape)!=2 or (shape[0]!=1 if selection.shape=='row' else shape[1]!=1):raise ValueError('Selected MAT shape is not the explicitly requested row/column vector')
    samples=math.prod(shape);_sample_count(samples,limits)
    return samples


def read_mat(path,*,selection,limits=IOLimits()):
    """Selected MAT v5 variable(s) -> complex Waveform(N,) and explicit Hz clock.

    MatSelection fixes row/column orientation, complex or I/Q names, and rate
    variable/constant. 변수/shape/rate를 추측하지 않으며 v7.3/HDF5는 미지원.
    Preserves numeric amplitude (no normalization/clipping); reads only.
    """
    if not isinstance(selection,MatSelection):raise ValueError('Explicit MatSelection required')
    raw=_bytes(path,limits)
    if raw.startswith(b'MATLAB 7.3') or any(raw[k:k+8]==b'\x89HDF\r\n\x1a\n' for k in (0,512,1024,2048)):
        raise UnsupportedFormat('MAT v7.3/HDF5 compound/reference datasets explicitly unsupported; h5py not used')
    loadmat,_,whosmat,matfile_version=_scipy()
    # All public SciPy passes inspect the same bounded immutable byte snapshot,
    # not three separately opened potentially changing source files.
    import io
    try:version=matfile_version(io.BytesIO(raw),appendmat=False)
    except (ValueError,TypeError,IndexError,OSError) as exc:raise ValueError('Unrecognized/truncated MAT header') from exc
    if version[0]!=1:raise UnsupportedFormat(f'MAT version {version} unsupported; only Level-5 v5/v6/v7-7.2 container')
    if len(raw)<128 or raw[126:128] not in (b'IM',b'MI'):raise ValueError('Invalid MAT v5 endian header')
    source_endian='little' if raw[126:128]==b'IM' else 'big'
    try:inventory_list=whosmat(io.BytesIO(raw),appendmat=False)
    except Exception as exc:raise ValueError('Invalid MAT directory/compressed data') from exc
    if len(inventory_list)>limits.max_mat_variables:raise ValueError('MAT variable-count limit exceeded')
    if len({v[0] for v in inventory_list})!=len(inventory_list):raise ValueError('Duplicate/conflicting MAT variable names')
    inventory={name:dict(shape=list(shape),matlab_class=kind) for name,shape,kind in inventory_list}
    requested=list(selection.waveform_variables)+([selection.sample_rate_variable] if selection.sample_rate_variable else [])
    for name in requested:
        if name not in inventory:raise ValueError(f'Explicitly selected MAT variable missing: {name}')
        if inventory[name]['matlab_class'] not in ('single','double','int8','uint8','int16','uint16','int32','uint32','int64','uint64'):
            raise UnsupportedFormat(f'Selected MAT variable {name} has unsupported class {inventory[name]["matlab_class"]}; no cells/structs/sparse/references')
        if name in selection.waveform_variables:_orientation(inventory[name]['shape'],selection,limits)
        elif math.prod(inventory[name]['shape'])!=1:raise ValueError('Sample-rate MAT variable must be one real scalar')
    try:
        values=loadmat(io.BytesIO(raw),appendmat=False,variable_names=requested,squeeze_me=False,mat_dtype=False,
            struct_as_record=True,simplify_cells=False,verify_compressed_data_integrity=True,spmatrix=False)
    except Exception as exc:raise ValueError('MAT variable/compressed payload loading failed integrity checks') from exc
    arrays={name:np.asarray(values[name]) for name in requested}
    for name,a in arrays.items():
        if a.dtype.hasobject or a.dtype.fields or a.dtype.kind not in ('f','c','i','u') or not np.all(np.isfinite(a)):
            raise ValueError(f'Finite plain numeric MAT variable required: {name}')
    first=arrays[selection.waveform_variables[0]];samples=_orientation(first.shape,selection,limits)
    if selection.complex_variable:
        if first.dtype.kind!='c' or first.dtype.itemsize not in (8,16):raise ValueError('Explicit complex64/complex128 vector required; real data not guessed as IQ')
        iq=first.ravel(order='F')
    else:
        i,q=(arrays[name] for name in selection.waveform_variables)
        if i.shape!=q.shape or i.dtype.kind!='f' or q.dtype.kind!='f' or i.dtype.itemsize not in (4,8) or i.dtype.itemsize!=q.dtype.itemsize:
            raise ValueError('Separate I/Q must have identical explicit vector shape and float32/float64 precision')
        dtype=np.complex64 if i.dtype.itemsize==4 else np.complex128
        iq=np.empty(samples,dtype=dtype);iq.real=i.ravel(order='F');iq.imag=q.ravel(order='F')
    fs=selection.sample_rate_hz;rate_metadata=None
    if selection.sample_rate_variable:
        rate=arrays[selection.sample_rate_variable]
        if rate.size!=1 or np.iscomplexobj(rate):raise ValueError('MAT rate must be a real scalar')
        selected_rate=float(rate.item());positive(selected_rate,'MAT sample_rate_hz')
        if rate.dtype.kind in ('i','u') and int(rate.item())!=int(selected_rate):
            raise ValueError('Integer MAT sample rate is not exactly representable in float64')
        if fs is not None and fs!=selected_rate:raise ValueError('MAT rate variable and explicit rate argument conflict')
        fs=selected_rate;rate_metadata=dict(dtype=rate.dtype.str,shape=list(rate.shape))
    metadata=dict(format='mat',mat_version=list(version),source_endian=source_endian,
        source_sha256=_sha(raw),source_bytes=len(raw),selection=asdict(selection),mat_shape=list(first.shape),
        component_dtypes={name:arrays[name].dtype.str for name in selection.waveform_variables},complex_dtype=str(iq.dtype),
        column_order='F',iq_order='explicit named complex vector or explicit I and Q variables',
        variable_inventory=inventory,rate_variable_metadata=rate_metadata,
        mat_header=values.get('__header__',b'').decode('latin1') if isinstance(values.get('__header__'),bytes) else str(values.get('__header__','')),
        mat_container_version=values.get('__version__'),mat_globals=values.get('__globals__',[]),
        unselected_values_loaded=False,unselected_values_will_be_copied=False,automatic_scaling=False)
    return Waveform(iq,fs,metadata,str(path))


def write_mat(record,path,*,selection,compression,endian,limits=IOLimits()):
    _destination(record,path);_limit(limits);_sample_count(record.iq.size,limits)
    if not isinstance(selection,MatSelection) or not isinstance(compression,bool):raise ValueError('Explicit MAT selection and compression boolean required')
    if endian not in ('preserve','little'):raise UnsupportedFormat('MAT writer supports explicit little endian only; SciPy savemat has no byte_order write option')
    requested=record.metadata.get('source_endian','little') if endian=='preserve' else endian
    if requested!='little' or not np.little_endian:raise UnsupportedFormat('Cannot preserve big endian with public SciPy savemat; request explicit endian=little conversion')
    if selection.sample_rate_hz is not None and selection.sample_rate_hz!=record.sample_rate_hz:raise ValueError('Selected output sample rate differs from waveform; no resampling')
    shape=(1,len(record.iq)) if selection.shape=='row' else (len(record.iq),1)
    variables={}
    if selection.complex_variable:variables[selection.complex_variable]=record.iq.reshape(shape,order='F')
    else:
        variables[selection.i_variable]=record.iq.real.reshape(shape,order='F')
        variables[selection.q_variable]=record.iq.imag.reshape(shape,order='F')
    if selection.sample_rate_variable:
        rate_info=record.metadata.get('rate_variable_metadata')
        # Preserve numeric scalar dtype/shape when read from MAT; no invented
        # precision or layout. New rate metadata uses explicit float64 scalar.
        dtype=np.dtype(rate_info['dtype']) if rate_info else np.dtype('float64')
        rate_shape=tuple(rate_info['shape']) if rate_info else (1,1)
        rate=np.full(rate_shape,record.sample_rate_hz,dtype=dtype)
        if float(rate.item())!=record.sample_rate_hz:raise ValueError('Output rate dtype cannot represent exact selected sample rate')
        variables[selection.sample_rate_variable]=rate
    variables={name:np.asarray(a,dtype=a.dtype.newbyteorder('<')) for name,a in variables.items()}
    # Preflight decoded payload in addition to the final on-disk size bound.
    if sum(a.nbytes for a in variables.values())+128>limits.max_file_bytes:raise ValueError('MAT output numeric-payload size limit exceeded')
    _,savemat,_,_=_scipy()
    import io
    buffer=io.BytesIO()
    savemat(buffer,variables,appendmat=False,format='5',do_compression=compression,oned_as='column',long_field_names=True)
    data=buffer.getvalue();path=_write_bytes(record,path,data,limits)
    return dict(format='mat',path=str(path.resolve()),mat_version=[1,0],compression=compression,endian='little',
        source_endian=record.metadata.get('source_endian'),selection=asdict(selection),column_order='F',
        complex_dtype=str(record.iq.dtype),mat_shape=list(shape),variable_dtypes={k:v.dtype.str for k,v in variables.items()},
        unselected_variables_copied=False,automatic_scaling=False,source_preserved=True,sha256=_sha(data))


def read_waveform(path,**kwargs):
    suffix=Path(path).suffix.lower()
    if suffix=='.bin':return read_bin(path,**kwargs)
    if suffix=='.wv':return read_wv(path,**kwargs)
    if suffix=='.mat':return read_mat(path,**kwargs)
    raise UnsupportedFormat(f'Unsupported waveform extension {suffix!r}; no format guessing')


def write_waveform(record,path,**kwargs):
    suffix=Path(path).suffix.lower()
    if suffix=='.bin':return write_bin(record,path,**kwargs)
    if suffix=='.wv':return write_wv(record,path,**kwargs)
    if suffix=='.mat':return write_mat(record,path,**kwargs)
    raise UnsupportedFormat(f'Unsupported waveform extension {suffix!r}')


def statistics(record):
    x=record.iq;power=abs(x)**2;mean=float(np.mean(power));peak=float(np.max(power))
    return dict(samples=len(x),sample_rate_hz=record.sample_rate_hz,peak_magnitude=float(np.sqrt(peak)),
        rms_magnitude=float(np.sqrt(mean)),mean_power=mean,peak_power=peak,
        papr_db=None if mean==0 else float(10*np.log10(peak/mean)),
        dc=[float(x.real.mean()),float(x.imag.mean())],complex_dtype=str(x.dtype),rf_calibration=False)


def self_check(output,*,xorg=None,expected_sha256=None,prior_json=None):
    """Small actual conversion plus optional read-only xorg verification; no models."""
    output=Path(output);output.mkdir(parents=True,exist_ok=False)
    original=Waveform(np.array([.125+.25j,-.5+.75j,.012345-.023456j],np.complex64),1e6)
    wv=output/'known.wv';bin_path=output/'known.bin';mat=output/'known.mat';back=output/'back.wv'
    first_write=write_wv(original,wv,level_offs=(8.13,0.),rounding='nearest_ties_even')
    decoded=read_wv(wv)
    fmt=BinFormat('float64','big','QI');bin_audit=write_bin(decoded,bin_path,fmt=fmt)
    binary=read_bin(bin_path,fmt=fmt,expected_samples=3,sample_rate_hz=1e6)
    selection=MatSelection(shape='column',complex_variable='iq',sample_rate_variable='sample_rate_hz')
    mat_audit=write_mat(binary,mat,selection=selection,compression=True,endian='little')
    matlab=read_mat(mat,selection=selection)
    back_audit=write_wv(matlab,back,level_offs=(8.13,0.),rounding='nearest_ties_even')
    np.testing.assert_array_equal(decoded.iq,binary.iq);np.testing.assert_array_equal(decoded.iq,matlab.iq)
    assert wv.read_bytes()==back.read_bytes()
    # Independent byte checks, not just writer + inverse cancelling one bug.
    prefix=wv.read_bytes().split(b':#',1)[0]+b':#'
    assert wv.read_bytes()[len(prefix):-1]==struct.pack('<hhhhhh',4096,8192,-16384,24576,405,-769)
    assert struct.unpack('>dddddd',bin_path.read_bytes())==tuple(v for z in decoded.iq for v in (float(z.imag),float(z.real)))
    assert mat.read_bytes()[126:128]==b'IM' and struct.unpack('<I',mat.read_bytes()[128:132])[0]==15
    summary=dict(mode='offline I/O only; no model/PA/ILC/SG playback',output=str(output.resolve()),
        small_samples=3,wv_bin_mat_wv_payload_identical=True,independent_byte_checks=True,
        first_write=first_write,bin_write=bin_audit,mat_write=mat_audit,back_write=back_audit,
        max_component_error_vs_original=float(max(np.max(abs(decoded.iq.real-original.iq.real)),np.max(abs(decoded.iq.imag-original.iq.imag)))),
        libraries=dict(numpy=np.__version__,scipy=__import__('scipy').__version__),source_checks=None)
    if xorg is not None:
        before=_sha(_bytes(xorg,IOLimits()));_expected_sha(before,expected_sha256)
        record=read_wv(xorg,expected_sha256=expected_sha256);stats=statistics(record)
        after=_sha(_bytes(xorg,IOLimits()))
        if before!=after:raise ValueError('xorg source changed')
        match=None
        if prior_json is not None:
            prior=json.loads(Path(prior_json).read_text())
            assert record.metadata['tags']==prior['header']
            np.testing.assert_allclose(stats['peak_magnitude']*32768,prior['digital']['peak_complex_counts'],rtol=0,atol=1e-8)
            np.testing.assert_allclose(stats['rms_magnitude']*32768,prior['digital']['rms_complex_counts'],rtol=0,atol=1e-8)
            match=True
        summary['source_checks']=dict(path=str(Path(xorg).resolve()),sha256_before=before,sha256_after=after,
            raw_unchanged=True,prior_metadata_statistics_match=match,metadata=record.metadata,statistics=stats,
            role='unknown; filename/IQ do not identify target x versus corrected drive teacher')
    summary['file_sha256']={p.name:_sha(p.read_bytes()) for p in (wv,bin_path,mat,back)}
    (output/'verification.json').write_text(json.dumps(summary,indent=2,allow_nan=False)+'\n')
    print(json.dumps(summary,indent=2,allow_nan=False));return summary


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='command',required=True)
    check=sub.add_parser('self-check');check.add_argument('--output',required=True)
    check.add_argument('--xorg');check.add_argument('--expected-sha256');check.add_argument('--prior-json')
    convert=sub.add_parser('convert');convert.add_argument('source');convert.add_argument('destination')
    convert.add_argument('--sample-rate-hz',type=float);convert.add_argument('--expected-samples',type=int)
    convert.add_argument('--dtype',choices=('float32','float64'));convert.add_argument('--endian',choices=('little','big'))
    convert.add_argument('--interleave',choices=('IQ','QI','planar_IQ','planar_QI'))
    convert.add_argument('--complex-variable');convert.add_argument('--i-variable');convert.add_argument('--q-variable')
    convert.add_argument('--shape',choices=('row','column'));convert.add_argument('--rate-variable')
    convert.add_argument('--output-complex-variable');convert.add_argument('--output-i-variable');convert.add_argument('--output-q-variable')
    convert.add_argument('--output-shape',choices=('row','column'));convert.add_argument('--output-rate-variable')
    convert.add_argument('--mat-compression',choices=('yes','no'));convert.add_argument('--mat-endian',choices=('little','preserve'))
    convert.add_argument('--level-offs',type=float,nargs=2);convert.add_argument('--wv-rounding',choices=('nearest_ties_even',))
    args=parser.parse_args()
    if args.command=='self-check':
        self_check(args.output,xorg=args.xorg,expected_sha256=args.expected_sha256,prior_json=args.prior_json);return
    source=Path(args.source);destination=Path(args.destination)
    try:
        fmt=None
        if source.suffix.lower()=='.bin' or destination.suffix.lower()=='.bin':
            fmt=BinFormat(args.dtype,args.endian,args.interleave)
        if source.suffix.lower()=='.bin':
            record=read_bin(source,fmt=fmt,expected_samples=args.expected_samples,sample_rate_hz=args.sample_rate_hz)
        elif source.suffix.lower()=='.mat':
            selection=MatSelection(shape=args.shape,complex_variable=args.complex_variable,i_variable=args.i_variable,
                q_variable=args.q_variable,sample_rate_variable=args.rate_variable,sample_rate_hz=args.sample_rate_hz)
            record=read_mat(source,selection=selection)
        elif source.suffix.lower()=='.wv':record=read_wv(source)
        else:raise UnsupportedFormat('Explicit .bin/.wv/.mat source extension required')
        if destination.suffix.lower()=='.bin':result=write_bin(record,destination,fmt=fmt)
        elif destination.suffix.lower()=='.wv':
            result=write_wv(record,destination,level_offs=tuple(args.level_offs) if args.level_offs is not None else None,rounding=args.wv_rounding)
        elif destination.suffix.lower()=='.mat':
            selection=MatSelection(shape=args.output_shape,complex_variable=args.output_complex_variable,i_variable=args.output_i_variable,
                q_variable=args.output_q_variable,sample_rate_variable=args.output_rate_variable,sample_rate_hz=record.sample_rate_hz)
            if args.mat_compression is None or args.mat_endian is None:raise ValueError('Explicit --mat-compression and --mat-endian required')
            result=write_mat(record,destination,selection=selection,compression=args.mat_compression=='yes',endian=args.mat_endian)
        else:raise UnsupportedFormat('Explicit .bin/.wv/.mat destination extension required')
    except (ValueError,FileExistsError) as exc:parser.error(str(exc))
    readback_digest=_sha(_bytes(destination,IOLimits()))
    if readback_digest!=result['sha256']:raise ValueError('Written output readback SHA256 mismatch')
    print(json.dumps(dict(source=str(source.resolve()),source_sha256=record.metadata['source_sha256'],output=result,
        output_readback_sha256=readback_digest),indent=2,allow_nan=False))


if __name__=='__main__':main()
