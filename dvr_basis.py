"""DVR-principle delayed complex hinge candidate, NOT paper-equivalent DVR."""
from dataclasses import dataclass
import math
import numpy as np
from data_contract import IQRecord
from dpd_common import integer, positive, validate_iq
from model_a import frozen_array


PROVENANCE='DVR-principle hinge candidate; NOT original-paper equivalence'


@dataclass(frozen=True)
class DVRConfig:
    delays: tuple[int,...]=(0,1)
    quantiles: tuple[float,...]=(.33,.67)
    cross_pairs: tuple[tuple[int,int],...]=()
    min_samples: int=8
    min_waveforms: int=2

    def __post_init__(self):
        if not isinstance(self.delays,tuple) or not self.delays or len(set(self.delays))!=len(self.delays):
            raise ValueError('Unique explicit delay tuple required')
        for m in self.delays:integer(m,'delay',0)
        if not isinstance(self.quantiles,tuple) or any(not math.isfinite(q) or not 0<=q<=1 for q in self.quantiles):
            raise ValueError('Explicit finite quantiles in [0,1] required')
        if not isinstance(self.cross_pairs,tuple):raise ValueError('Explicit cross-pair tuple required')
        for pair in self.cross_pairs:
            if not isinstance(pair,tuple) or len(pair)!=2 or pair[0]==pair[1] or any(m not in self.delays for m in pair):
                raise ValueError('Cross pair must be two distinct configured delays')
        integer(self.min_samples,'min_samples');integer(self.min_waveforms,'min_waveforms')

    @property
    def memory_guard(self):return max(self.delays)


def hinge(x,boundary):
    z=validate_iq(x)
    if not math.isfinite(boundary) or boundary<0:raise ValueError('Finite nonnegative boundary required')
    r=abs(z);active=r>boundary
    out=np.zeros(z.shape,complex)
    # No epsilon and no division on zero/inactive entries, even transiently.
    out[active]=z[active]*(1-boundary/r[active])
    return out


def route(amplitude,boundaries):
    r=np.asarray(amplitude)
    if np.iscomplexobj(r) or not np.all(np.isfinite(r)) or np.any(r<0):raise ValueError('Finite nonnegative envelope required')
    b=tuple(boundaries)
    if any(not math.isfinite(x) or x<=0 for x in b) or tuple(sorted(set(b)))!=b:raise ValueError('Strict positive ordered boundaries required')
    return np.searchsorted(np.asarray(b),r,side='right')


def merge_boundaries(boundaries,records,*,min_samples,min_waveforms):
    integer(min_samples,'min_samples');integer(min_waveforms,'min_waveforms')
    records=tuple(records)
    if not records:raise ValueError('Nonempty training envelopes required')
    b=list(sorted(set(float(v) for v in boundaries)));removed=[]
    def occupancy():
        count=np.zeros(len(b)+1,int);waves=[set() for _ in count]
        for amplitude,waveform in records:
            owners=route(amplitude,tuple(b))
            for i in range(len(count)):
                count[i]+=int(np.count_nonzero(owners==i))
                if np.any(owners==i):waves[i].add(waveform)
        return count,[len(w) for w in waves]
    while True:
        count,waves=occupancy()
        sparse=[i for i in range(len(count)) if count[i]<min_samples or waves[i]<min_waveforms]
        if not sparse:break
        if not b:raise ValueError('Insufficient samples/independent waveforms even after sparse expert merge')
        index=0 if sparse[0]==0 else sparse[0]-1
        removed.append(b.pop(index))
    return tuple(b),dict(removed_boundaries=removed,bin_samples=count.tolist(),bin_independent_waveforms=waves,
        rule='training only; first sparse bin merged left (first bin right); exact boundary belongs right')


@dataclass(frozen=True)
class DVRState:
    config: DVRConfig
    knots: tuple[tuple[float,...],...]
    envelope_rms: float
    training_max: float
    training_record_ids: tuple
    input_contract: tuple
    audit: dict
    provenance: str=PROVENANCE


def contract(r):
    return (r.sample_rate_hz,r.units,r.reference_plane,r.alignment_rule_id,r.alignment_basis,r.provenance,r.target_linear_gain)


def independent_keys(records):
    """Connected waveform/capture/trajectory bundles, not merely record counts."""
    records=tuple(records);parent=list(range(len(records)));seen={}
    def root(i):
        while parent[i]!=i:parent[i]=parent[parent[i]];i=parent[i]
        return i
    for i,r in enumerate(records):
        for kind,key in (('waveform',r.waveform_id),('capture',r.capture_group_id),('trajectory',r.ilc_trajectory_id)):
            if key is None:continue
            if (kind,key) in seen:parent[root(i)]=root(seen[kind,key])
            else:seen[kind,key]=i
    names={root(i):min(r.record_id for j,r in enumerate(records) if root(j)==root(i)) for i in range(len(records))}
    return {r.record_id:names[root(i)] for i,r in enumerate(records)}


def _rows(record,config,sample_mask=None):
    if not isinstance(record,IQRecord) or record.role!='target' or record.provenance!='mock':
        raise ValueError('Synthetic target IQRecord required')
    validate_iq(record.iq)
    start,stop=record.valid_start+config.memory_guard,record.valid_stop
    if start>=stop:raise ValueError('No real delayed hinge context')
    rows=np.arange(start,stop)
    if sample_mask is not None:
        mask=np.asarray(sample_mask)
        if mask.ndim!=1 or not np.issubdtype(mask.dtype,np.integer) or not len(mask) or not np.all(np.diff(mask)>0):
            raise ValueError('Strict ordered original sample indices required')
        if not np.all(np.isin(mask,rows)):raise ValueError('Requested subset lacks real memory context')
        rows=mask
    return rows


def fit_basis(train,config,*,sample_masks=None):
    train=tuple(sorted(train,key=lambda r:r.record_id))
    if not isinstance(config,DVRConfig) or not train:raise ValueError('Training records and DVRConfig required')
    if len({r.record_id for r in train})!=len(train):raise ValueError('Duplicate training record IDs')
    if sample_masks is not None and set(sample_masks)!={r.record_id for r in train}:raise ValueError('Training mask ID coverage mismatch')
    values={m:[] for m in config.delays};row_audit={};bundles=independent_keys(train)
    for r in train:
        if contract(r)!=contract(train[0]):raise ValueError('DVR input contract mismatch')
        rows=_rows(r,config,None if sample_masks is None else sample_masks[r.record_id])
        row_audit[r.record_id]=rows.tolist()
        for m in config.delays:values[m].append((abs(r.iq[rows-m]),bundles[r.record_id]))
    all_values=np.concatenate([a for m in config.delays for a,_ in values[m]])
    try:
        with np.errstate(over='raise',invalid='raise'):
            rms=float(np.sqrt(np.mean(all_values**2)))
    except FloatingPointError as exc:raise ValueError('DVR envelope numeric range exceeded') from exc
    positive(rms,'training envelope RMS')
    knots=[];audits=[]
    for m in config.delays:
        amplitude=np.concatenate([a for a,_ in values[m]])
        maximum=float(np.max(amplitude))
        raw=np.quantile(amplitude,config.quantiles) if config.quantiles else []
        internal=tuple(sorted({float(b) for b in raw if 0<b<maximum}))
        merged,audit=merge_boundaries(internal,values[m],min_samples=config.min_samples,min_waveforms=config.min_waveforms)
        knots.append(merged);audits.append(dict(delay=m,candidate_quantiles=list(config.quantiles),positive_internal=internal,**audit))
    return DVRState(config,tuple(knots),rms,float(np.max(all_values)),tuple(r.record_id for r in train),
        contract(train[0]),dict(partition='train_front',rows=row_audit,knot_selection=audits,
            zero_max_duplicate_knots_excluded=True,denominator_epsilon=False))


@dataclass(frozen=True)
class HingeDesign:
    matrix: np.ndarray
    sample_indices: np.ndarray
    labels: tuple
    target_id: str
    input_contract: tuple
    group_contract: tuple
    audit: dict


def group_contract(r):
    return (r.waveform_id,r.capture_group_id,r.ilc_trajectory_id,r.sample_rate_hz,r.alignment_rule_id,r.alignment_basis,r.provenance)


def transform(record,state,*,sample_mask=None):
    if not isinstance(state,DVRState) or contract(record)!=state.input_contract:raise ValueError('Frozen DVR/input contract mismatch')
    rows=_rows(record,state.config,sample_mask);columns=[];labels=[]
    try:
        with np.errstate(over='raise',invalid='raise',divide='raise'):
            for m,knots in zip(state.config.delays,state.knots):
                z=record.iq[rows-m];columns.append(z);labels.append(('d_linear',m))
                for b in knots:columns.append(hinge(z,b));labels.append(('d_hinge',m,b,'x_m*(1-b/abs(x_m)) if abs(x_m)>b else 0'))
            for m,l in state.config.cross_pairs:
                for b in state.knots[state.config.delays.index(l)]:
                    columns.append(record.iq[rows-m]*np.maximum(abs(record.iq[rows-l])-b,0)/state.envelope_rms)
                    labels.append(('d_cross',m,l,b,'x_m*max(abs(x_l)-b,0)/train_rms'))
            matrix=np.column_stack(columns)
    except FloatingPointError as exc:raise ValueError('Nonfinite DVR basis') from exc
    if not np.all(np.isfinite(matrix)):raise ValueError('Nonfinite DVR basis')
    r=abs(record.iq[rows]);excess=np.maximum(r-state.training_max,0)
    return HingeDesign(frozen_array(matrix),frozen_array(rows),tuple(labels),record.record_id,contract(record),group_contract(record),
        dict(provenance=state.provenance,training_max=state.training_max,above_training_max_fraction=float(np.mean(excess>0)),
            maximum_excess=float(np.max(excess)),memory_guard=state.config.memory_guard,rows=rows.tolist()))
