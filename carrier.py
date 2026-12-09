"""Full-rate finite-support FIR carrier analysis/synthesis (research assumption).

Centered raw-index labels explicitly compensate causal FIR group delays. No
sample-rate conversion, padding, circular extension, hidden gain or RF control.
"""
from dataclasses import asdict, dataclass, replace
from functools import lru_cache
import hashlib
import json
import math
import numpy as np
from data_contract import IQRecord
from dpd_common import integer, positive, validate_iq
from model_a import frozen_array


@dataclass(frozen=True)
class Band:
    band_id: str
    center_hz: float

    def __post_init__(self):
        if not isinstance(self.band_id,str) or not self.band_id.strip() or not math.isfinite(self.center_hz):
            raise ValueError('Explicit band ID and finite center required')


@dataclass(frozen=True)
class FilterBank:
    sample_rate_hz: float
    bands: tuple[Band,...]
    passband_hz: float = 30000.0
    transition_hz: float = 50000.0
    taps: int = 129
    kaiser_beta: float = 8.6
    phase_origin_sample: int = 0
    max_outside_fraction: float = .005

    def __post_init__(self):
        for name in ('sample_rate_hz','passband_hz','transition_hz','kaiser_beta','max_outside_fraction'):
            positive(getattr(self,name),name)
        integer(self.taps,'taps',3)
        if self.taps%2!=1 or not 0<self.max_outside_fraction<1:
            raise ValueError('Odd FIR length and valid energy tolerance required')
        if isinstance(self.phase_origin_sample,bool) or not isinstance(self.phase_origin_sample,int):
            raise ValueError('Integer absolute sample phase origin required')
        if not isinstance(self.bands,tuple) or not self.bands or not all(isinstance(b,Band) for b in self.bands):
            raise ValueError('Explicit nonempty band tuple required')
        if len({b.band_id for b in self.bands})!=len(self.bands): raise ValueError('Duplicate band IDs')
        # Canonical ID order, so channel order never assigns model/seed ownership.
        object.__setattr__(self,'bands',tuple(sorted(self.bands,key=lambda b:b.band_id)))
        stop=self.passband_hz+self.transition_hz
        if any(abs(b.center_hz)+stop>=self.sample_rate_hz/2 for b in self.bands):
            raise ValueError('Band transition touches/exceeds Nyquist')
        for i,b in enumerate(self.bands):
            if any(abs(b.center_hz-c.center_hz)<=2*stop for c in self.bands[i+1:]):
                raise ValueError('Overlapping carrier transition bands unsupported')

    @property
    def radius(self): return (self.taps-1)//2

    @property
    def cutoff_hz(self): return self.passband_hz+self.transition_hz/2

    @property
    def rule_id(self):
        return 'finite-carrier-v1:'+hashlib.sha256(json.dumps(asdict(self),sort_keys=True).encode()).hexdigest()


@lru_cache(maxsize=16)
def fir(bank):
    n=np.arange(bank.taps)-bank.radius
    cutoff=bank.cutoff_hz/bank.sample_rate_hz
    h=2*cutoff*np.sinc(2*cutoff*n)*np.kaiser(bank.taps,bank.kaiser_beta)
    return frozen_array(h/h.sum())


@lru_cache(maxsize=16)
def response(bank):
    f=np.linspace(0,bank.sample_rate_hz/2,8193)
    # Centered response explicitly removes the known causal group delay D.
    h=np.exp(-2j*np.pi*np.outer(f/bank.sample_rate_hz,np.arange(bank.taps)-bank.radius))@fir(bank)
    passband=f<=bank.passband_hz
    stop=f>=bank.passband_hz+bank.transition_hz
    return dict(cutoff_hz=bank.cutoff_hz,passband_hz=bank.passband_hz,transition_hz=bank.transition_hz,
        taps=bank.taps,kaiser_beta=bank.kaiser_beta,frequency_grid_points=8193,
        analysis_group_delay_samples=bank.radius,synthesis_group_delay_samples=bank.radius,
        roundtrip_group_delay_samples=2*bank.radius,
        roundtrip_passband_amplitude_error=float(np.max(abs(abs(h[passband])**2-1))),
        roundtrip_passband_phase_error_rad=float(np.max(abs(np.angle(h[passband]**2)))),
        stopband_amplitude=float(np.max(abs(h[stop]))),
        stopband_amplitude_db=float(20*np.log10(max(float(np.max(abs(h[stop]))),np.finfo(float).tiny))))


def _record(record,bank):
    if not isinstance(record,IQRecord) or record.sample_rate_hz!=bank.sample_rate_hz:
        raise ValueError('IQRecord and exact bank sample rate required; no resampling')
    validate_iq(record.iq)
    if record.provenance!='mock': raise ValueError('Only synthetic mock carrier processing supported')


def band_energy(record,bank):
    _record(record,bank)
    x=record.iq[record.valid_start:record.valid_stop]
    if len(x)<64: raise ValueError('Insufficient finite bandwidth-check context')
    peak=float(np.max(abs(x)))
    if peak==0: raise ValueError('Zero-energy carrier record')
    # Stable diagnostic normalization only, never modifies returned IQ or scores.
    power=abs(np.fft.fft((x/peak)*np.hanning(len(x))))**2
    f=np.fft.fftfreq(len(x),1/bank.sample_rate_hz)
    inside=np.zeros(len(f),bool)
    for b in bank.bands: inside|=abs(f-b.center_hz)<=bank.passband_hz
    outside=float(power[~inside].sum()/power.sum())
    return dict(method='finite-record Hann FFT; no padded IQ or strict bandlimit proof',
        outside_declared_bands_fraction=outside,maximum=bank.max_outside_fraction,
        accepted=bool(outside<=bank.max_outside_fraction),declared_half_bandwidth_hz=bank.passband_hz)


@dataclass(frozen=True)
class Channel:
    band_id: str
    record: IQRecord
    sample_indices: np.ndarray  # original raw-reference centers, not causal emit indices
    bank_rule_id: str
    source_interval: tuple[int,int]


def analyze(record,bank):
    _record(record,bank)
    diagnostic=band_energy(record,bank)
    if not diagnostic['accepted']:
        raise ValueError(f"Energy outside declared bands: {diagnostic['outside_declared_bands_fraction']}")
    s,e=record.valid_start,record.valid_stop
    if e-s<bank.taps: raise ValueError('Insufficient real analysis FIR support')
    if response(bank)['roundtrip_passband_amplitude_error']>1e-3 or response(bank)['stopband_amplitude']>1e-3:
        raise ValueError('Unsupported FIR response; increase explicit design support')
    n=np.arange(s,e)
    rows=np.arange(s+bank.radius,e-bank.radius)
    channels=[]
    try:
        with np.errstate(over='raise',invalid='raise',divide='raise'):
            for b in bank.bands:
                mixed=record.iq[s:e]*np.exp(-2j*np.pi*b.center_hz/bank.sample_rate_hz*(n-bank.phase_origin_sample))
                iq=validate_iq(np.convolve(mixed,fir(bank),mode='valid'))
                history=json.dumps(dict(carrier=b.band_id,bank=bank.rule_id,raw_centers=[int(rows[0]),int(rows[-1])+1],
                    causal_group_delay=bank.radius,decimation=1,padding=False),sort_keys=True)
                r=replace(record,iq=iq,valid_start=0,valid_stop=len(iq),alignment_rule_id=bank.rule_id,
                    normalization_history=record.normalization_history+(history,))
                channels.append(Channel(b.band_id,r,frozen_array(rows),bank.rule_id,(s,e)))
    except FloatingPointError as exc:
        raise ValueError('Nonfinite carrier analysis') from exc
    return tuple(channels)


@dataclass(frozen=True)
class CarrierOutput:
    iq: np.ndarray
    sample_indices: np.ndarray
    audit: dict


def synthesize(channels,bank):
    by_id={c.band_id:c for c in channels}
    if len(by_id)!=len(channels) or set(by_id)!={b.band_id for b in bank.bands}:
        raise ValueError('Exactly one channel for each configured band required')
    for c in channels:
        _record(c.record,bank)
        rows=c.sample_indices
        if (c.bank_rule_id!=bank.rule_id or len(rows)!=len(c.record.iq) or len(rows)==0
                or not np.issubdtype(rows.dtype,np.integer) or not np.all(np.diff(rows)==1)):
            raise ValueError('Carrier identity/contiguous original-index mismatch')
    first=channels[0].record
    for c in channels:
        for key in ('waveform_id','capture_group_id','ilc_trajectory_id','sample_rate_hz','units','reference_plane'):
            if getattr(c.record,key)!=getattr(first,key): raise ValueError('Synthesis channel context mismatch')
    start=max(int(c.sample_indices[c.record.valid_start]) for c in channels)
    stop=min(int(c.sample_indices[c.record.valid_stop-1])+1 for c in channels)
    if stop-start<bank.taps: raise ValueError('Insufficient common real synthesis FIR support')
    rows=np.arange(start+bank.radius,stop-bank.radius)
    outputs=[]
    try:
        with np.errstate(over='raise',invalid='raise',divide='raise'):
            for b in bank.bands:
                c=by_id[b.band_id]
                offset=int(c.sample_indices[0])
                filtered=np.convolve(c.record.iq[start-offset:stop-offset],fir(bank),mode='valid')
                outputs.append(filtered*np.exp(2j*np.pi*b.center_hz/bank.sample_rate_hz*(rows-bank.phase_origin_sample)))
            iq=validate_iq(np.sum(outputs,axis=0))
    except FloatingPointError as exc:
        raise ValueError('Nonfinite carrier synthesis') from exc
    source_start=max(c.source_interval[0] for c in channels)
    source_stop=min(c.source_interval[1] for c in channels)
    audit=dict(bank=asdict(bank),bank_rule_id=bank.rule_id,filter_response=response(bank),
        index_convention='indices are raw centers; causal FIR group delays compensated explicitly',
        raw_support_interval=[source_start,source_stop],analysis_group_delay_samples=bank.radius,
        synthesis_group_delay_samples=bank.radius,causal_filter_latency_samples=2*bank.radius,
        model_memory_guard_samples=start-source_start-bank.radius,
        common_reference_interval=[int(rows[0]),int(rows[-1])+1],
        excluded_edges=[[source_start,int(rows[0])],[int(rows[-1])+1,source_stop]],
        padding=False,circular_extension=False,decimation=1,resampling=False,
        phase_origin_sample=bank.phase_origin_sample,canonical_band_order=[b.band_id for b in bank.bands])
    return CarrierOutput(frozen_array(iq),frozen_array(rows),audit)


def roundtrip(record,bank):
    result=synthesize(analyze(record,bank),bank)
    result.audit['input_band_energy']=band_energy(record,bank)
    return result
