"""Explicit offline BIN and narrow SMU-WV I/O for PA surrogate.

Extracted BIN/WV implementation from waveform_io, with unchanged safety and
format contracts. No MAT, CLI, physical scaling, implicit clipping or hardware.
SMU-WV support is only the exact TYPE=SMU-WV,0 single unencrypted IQ variant.
"""
from dataclasses import asdict,dataclass,field
from pathlib import Path
import hashlib
import math
import re
import numpy as np
from pa_common import (BinFormat,positive,integer,validate_iq,
                       read_bin as _read_bin,write_bin as _write_bin)


class UnsupportedFormat(ValueError):
    """A specifically unsupported variant, never a silently guessed layout."""


@dataclass(frozen=True)
class IOLimits:
    max_file_bytes: int=64*1024*1024
    max_samples: int=8_000_000
    max_header_bytes: int=8192
    max_tag_bytes: int=512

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
    """Explicit BIN bytes -> owned complex128 Waveform(N,), with Hz clock.

    No physical scaling, normalization or resampling; byte count and pre/post
    source hashes are verified without modifying the input.
    """
    _limit(limits);_sample_count(expected_samples,limits);positive(sample_rate_hz,'sample_rate_hz')
    if not isinstance(fmt,BinFormat):raise ValueError('Explicit BinFormat required')
    size=_source_size(path,limits)
    if size!=expected_samples*2*fmt.numpy_dtype.itemsize:raise ValueError('BIN byte length/sample declaration mismatch')
    before=_sha(_bytes(path,limits))
    iq=_read_bin(path,fmt=fmt,expected_samples=expected_samples)
    raw=_bytes(path,limits)
    if _sha(raw)!=before:raise ValueError('BIN source changed during legacy API read')
    return Waveform(iq,sample_rate_hz,dict(format='bin',bin_format=asdict(fmt),source_sha256=_sha(raw),
        source_endian=fmt.endian,
        source_bytes=len(raw),samples=expected_samples,sample_rate_origin='explicit argument',
        complex_dtype=str(iq.dtype),component_dtype=fmt.numpy_dtype.str,scaling_applied=False),str(path))


def write_bin(record,path,*,fmt,limits=IOLimits()):
    """Write new BIN exclusively; explicit format, no source/existing overwrite."""
    path=_destination(record,path);_limit(limits);_sample_count(record.iq.size,limits)
    if not isinstance(fmt,BinFormat):raise ValueError('Explicit BinFormat required')
    if record.iq.size*2*fmt.numpy_dtype.itemsize>limits.max_file_bytes:raise ValueError('BIN output size limit exceeded')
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
    """Supported SMU-WV signed16 subset; LEVEL OFFS remains metadata only."""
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
    # Conservative generator range +/-32767; reader accepts stored -32768.
    components=np.column_stack((record.iq.real,record.iq.imag)).astype(np.float64)
    maximum=32767/32768
    if np.any(components < -maximum) or np.any(components > maximum):raise ValueError('WV writer component range +/-32767/32768 exceeded; no clipping or scaling')
    codes=np.rint(components*32768).astype('<i2')
    error=codes.astype(np.float64)/32768-components
    clock=format(float(record.sample_rate_hz),'.17g')
    level=','.join(str(int(v)) if float(v).is_integer() and abs(v)<1e16 else repr(float(v)) for v in level_offs)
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
