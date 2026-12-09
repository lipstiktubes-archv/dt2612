"""i/iii/iv/vi/vii/x research hinge candidates; NOT original-paper DVR.

No PhaseNormalize integration. Uses existing ii/carrier NN training routines and
GMP/column solver without modifying their contracts. Synthetic drive teachers.
"""
from dataclasses import asdict,dataclass,field,replace
import hashlib
import json
from pathlib import Path
from time import perf_counter
import math
import numpy as np
from carrier import Band,FilterBank,band_energy,fir
from carrier_models import _fit_nn,_predict,_matrix,_wide_features,NNState
from dvr_basis import DVRConfig,DVRState,fit_basis,contract,transform,route,merge_boundaries,independent_keys,PROVENANCE
from joint_front import FrontConfig,FrontState,KINDS,carrier_design,solve_front,predict_front
from model_a import ReferencePair,ModelConfig,frozen_array
from model_a_storage import _encode,_decode,_digest
from residual import _owners,PARAMETERS
from data_contract import IQRecord
from dpd_common import DigitalLimits,integer,positive,check_limits,validate_iq


PARTS=('train_front','train_residual','validation','test')
RESIDUAL_FRONT={'iii':'d','iv':'i','vii':'vi'}


@dataclass(frozen=True)
class DVRModelsConfig:
    front: FrontConfig=field(default_factory=FrontConfig)
    history_taps: int=2
    hidden_width: int=8
    seed: int=61
    epochs: int=12
    learning_rate: float=.01
    patience: int=4
    min_delta: float=1e-8
    expert_min_samples: int=12
    expert_min_waveforms: int=2

    def __post_init__(self):
        if not isinstance(self.front,FrontConfig):raise ValueError('FrontConfig required')
        for name in ('history_taps','hidden_width','epochs','patience','expert_min_samples','expert_min_waveforms'):
            integer(getattr(self,name),name)
        integer(self.seed,'seed',0);positive(self.learning_rate,'learning_rate')
        if not math.isfinite(self.min_delta) or self.min_delta<0:raise ValueError('Invalid min_delta')


@dataclass(frozen=True)
class DVRModelsState:
    config: DVRModelsConfig
    dvr: DVRState
    fronts: dict
    residuals: dict
    boundaries: tuple
    experts: tuple
    limits: DigitalLimits
    input_contract: tuple
    output_units: str
    output_reference_plane: str
    audit: dict
    fit_seconds: float


def _common_rows(target,config,teacher=None):
    g=max(config.front.gmp.memory_guard,config.front.dvr.memory_guard)
    start=target.valid_start+2*config.front.bank.radius+g+config.history_taps-1
    stop=target.valid_stop-2*config.front.bank.radius
    if teacher is not None:start,stop=max(start,teacher.valid_start),min(stop,teacher.valid_stop)
    if start>=stop:raise ValueError('Insufficient real shared filter/model/teacher context')
    return np.arange(start,stop)


def fit(pairs,config,*,split,limits):
    """Fit shared i/iii/iv/vi/vii/x family; no test or instrument I/O.

    Inputs: ReferencePair complex IQ(N,) with Hz/planes, four-way grouped split,
    DVRModelsConfig and explicit DigitalLimits. Fronts/hinge knots use
    train_front; residuals/route merge/experts use train_residual, checkpoints
    validation. Returns DVRModelsState; inspect fronts/dvr/boundaries/audit.
    잔차 teacher는 teacher-drive minus frozen front이며 PA 오차가 아닙니다.
    """
    started=perf_counter();pairs=tuple(pairs)
    if not isinstance(config,DVRModelsConfig) or not all(isinstance(p,ReferencePair) for p in pairs):
        raise ValueError('ReferencePair dataset and DVRModelsConfig required')
    if not isinstance(limits,DigitalLimits):raise ValueError('Explicit shared limits required')
    limits.validate();owners=_owners(pairs,split)
    groups={part:sorted((p for p in pairs if owners[p.target.record_id]==part),key=lambda p:p.target.record_id) for part in PARTS}
    training=groups['train_front']
    masks={}
    for p in training:
        rows=carrier_design(p.target,config.front).sample_indices
        masks[p.target.record_id]=rows[(rows>=max(p.reference_drive.valid_start,p.target.valid_start+config.front.dvr.memory_guard))
                                      &(rows<p.reference_drive.valid_stop)]
    dvr=fit_basis([p.target for p in training],config.front.dvr,sample_masks=masks)
    for part in PARTS[:-1]:
        for p in groups[part]:
            check_limits(p.reference_drive.iq[p.reference_drive.valid_start:p.reference_drive.valid_stop],limits)
    fronts={kind:solve_front(training,config.front,dvr,kind=kind) for kind in KINDS}
    frozen={k:v.coefficients.tobytes() for k,v in fronts.items()}
    residuals={}
    for index,(kind,front_kind) in enumerate(RESIDUAL_FRONT.items()):
        blocks={part:[] for part in ('train_residual','validation')}
        for part in blocks:
            for p in groups[part]:
                out=predict_front(p.target,fronts[front_kind])
                features,base,rows=_wide_features(p.target,out,config,p.reference_drive)
                check_limits(base,limits)
                blocks[part].append((features,p.reference_drive.iq[rows]-base,base,rows))
        residuals[kind]=_fit_nn(blocks,config,limits,config.seed+index)
    if 0 not in dvr.config.delays:raise ValueError('Hard-route experts require current envelope delay 0')
    initial=dvr.knots[dvr.config.delays.index(0)]
    occupancy=[];bundles=independent_keys([p.target for p in groups['train_residual']])
    for p in groups['train_residual']:
        rows=_common_rows(p.target,config,p.reference_drive)
        occupancy.append((abs(p.target.iq[rows]),bundles[p.target.record_id]))
    boundaries,merge=merge_boundaries(initial,occupancy,min_samples=config.expert_min_samples,min_waveforms=config.expert_min_waveforms)
    experts=[]
    expert_rows={}
    for expert in range(len(boundaries)+1):
        blocks={part:[] for part in ('train_residual','validation')}
        expert_rows[str(expert)]={}
        for part in blocks:
            expert_rows[str(expert)][part]={}
            for p in groups[part]:
                rows=_common_rows(p.target,config,p.reference_drive)
                rows=rows[route(abs(p.target.iq[rows]),boundaries)==expert]
                expert_rows[str(expert)][part][p.target.record_id]=rows.tolist()
                if len(rows):blocks[part].append((_matrix([p.target.iq],rows,config.history_taps),
                    p.reference_drive.iq[rows],np.zeros(len(rows),complex),rows))
            if not blocks[part]:raise ValueError('Sparse expert has no validation/training samples; no zero fallback')
        experts.append(_fit_nn(blocks,config,limits,config.seed+10+expert))
    if frozen!={k:v.coefficients.tobytes() for k,v in fronts.items()}:raise RuntimeError('Frozen joint/DVR front changed')
    first=training[0]
    selection={**{k:v.audit for k,v in residuals.items()},**{f'x:{i}':v.audit for i,v in enumerate(experts)}}
    audit=dict(provenance=PROVENANCE,split={part:list(split[part]) for part in PARTS},fronts_frozen=True,
        test_used_for_selection=False,front_fit='train_front',nn_statistics_fit='train_residual',selection=selection,
        boundaries_origin='current-envelope train-front internal quantiles; train-residual-only sparse merge',
        expert_merge=merge,expert_training_rows=expert_rows,hard_route='current abs(x[n]); exact boundary belongs right',
        expert_blending_implemented=False,phase_normalize_integrated=False,phase_equivariance_nn_guaranteed=False,
        teacher='synthetic drive teacher; NOT PA/ILC',front_hashes={k:hashlib.sha256(v).hexdigest() for k,v in frozen.items()})
    # Canonical JSON-safe metadata preserves exact load equality, including tuple conversion.
    audit=_decode(json.loads(json.dumps(_encode(audit),allow_nan=False)))
    state=DVRModelsState(config,dvr,fronts,residuals,boundaries,tuple(experts),limits,contract(first.target),
        first.reference_drive.units,first.reference_drive.reference_plane,audit,perf_counter()-started)
    for part in ('train_residual','validation'):
        for p in groups[part]:
            for kind in ('i','iii','iv','vi','vii','x'):apply(p.target,state,kind=kind)
    return state


@dataclass(frozen=True)
class DVRDrive:
    iq: np.ndarray
    sample_indices: np.ndarray
    input_target_id: str
    units: str
    reference_plane: str
    safety: dict
    audit: dict
    apply_seconds: float


def apply(target,state,*,kind,residual_enabled=True):
    """Frozen native family -> complex drive(valid_N,) + original sample_indices.

    kind chooses i/iii/iv/vi/vii/x (or supported diagnostics); units/plane/Hz
    must match state. x keeps hard right-boundary routing, no blending/filtering
    to bypass a downstream fractional unsupported-band result. No refit or I/O.
    """
    started=perf_counter()
    if not isinstance(state,DVRModelsState) or not isinstance(target,IQRecord) or target.role!='target' or contract(target)!=state.input_contract:
        raise ValueError('Target/frozen state input contract mismatch')
    validate_iq(target.iq)
    if not isinstance(residual_enabled,bool):raise ValueError('Boolean residual switch required')
    rows=_common_rows(target,state.config)
    if kind in KINDS:
        out=predict_front(target,state.fronts[kind]);iq=out.iq[np.searchsorted(out.sample_indices,rows)]
    elif kind in RESIDUAL_FRONT:
        out=predict_front(target,state.fronts[RESIDUAL_FRONT[kind]])
        features,base,actual_rows=_wide_features(target,out,state.config)
        mask=np.searchsorted(actual_rows,rows)
        if not np.array_equal(actual_rows[mask],rows):raise ValueError('Residual common mask mismatch')
        iq=base[mask]+(_predict(state.residuals[kind],features[mask]) if residual_enabled else 0)
    elif kind=='x':
        owners=route(abs(target.iq[rows]),state.boundaries);iq=np.empty(len(rows),complex)
        for index,expert in enumerate(state.experts):
            use=owners==index
            if np.any(use):iq[use]=_predict(expert,_matrix([target.iq],rows[use],state.config.history_taps))
    else:raise ValueError('Unsupported DVR-principle candidate kind')
    validate_iq(iq);safety=check_limits(iq,state.limits)
    hinge_audit=transform(target,state.dvr,sample_mask=rows).audit
    audit=dict(provenance=PROVENANCE,kind=kind,teacher_used=False,common_reference_interval=[int(rows[0]),int(rows[-1])+1],
        raw_support=[target.valid_start,target.valid_stop],excluded_edges=[[target.valid_start,int(rows[0])],[int(rows[-1])+1,target.valid_stop]],
        analysis_group_delay=state.config.front.bank.radius,synthesis_group_delay=state.config.front.bank.radius,
        filter_delay_compensated_in_raw_centers=True,history_taps=state.config.history_taps,
        padding=False,autoscale=False,clipping=False,hinge_extrapolation={k:v for k,v in hinge_audit.items() if k!='rows'},
        hard_route_boundaries=list(state.boundaries) if kind=='x' else None)
    return DVRDrive(frozen_array(iq),frozen_array(rows),target.record_id,state.output_units,state.output_reference_plane,safety,audit,perf_counter()-started)


def _front_config(raw):
    raw=dict(raw);g=dict(raw['gmp']);d=dict(raw['dvr']);b=dict(raw['bank'])
    for k in ('gmp_powers','cross_lags','hidden_nodes'):g[k]=tuple(g[k])
    d['delays']=tuple(d['delays']);d['quantiles']=tuple(d['quantiles']);d['cross_pairs']=tuple(tuple(p) for p in d['cross_pairs'])
    b['bands']=tuple(Band(**v) for v in b['bands'])
    return FrontConfig(gmp=ModelConfig(**g),dvr=DVRConfig(**d),bank=FilterBank(**b),ridge=raw['ridge'])


def save_state(state,path):
    if not isinstance(state,DVRModelsState):raise ValueError('DVRModelsState required')
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    arrays={'fir':fir(state.config.front.bank)};front_meta={};nn_meta={}
    for kind,f in state.fronts.items():
        arrays[f'{kind}_coefficients']=f.coefficients;arrays[f'{kind}_column_rms']=f.column_rms
        front_meta[kind]=dict(labels=f.labels,training_ids=f.training_ids,audit=f.audit)
    nns={**state.residuals,**{f'x{i}':v for i,v in enumerate(state.experts)}}
    for name,nn in nns.items():
        arrays.update({f'{name}_{k}':a for k,a in dict(mean=nn.feature_mean,rms=nn.feature_rms,**nn.parameters).items()})
        nn_meta[name]=dict(label_rms=nn.label_rms,audit=nn.audit)
    metadata=dict(version=1,provenance=PROVENANCE,config=asdict(state.config),dvr=asdict(state.dvr),boundaries=state.boundaries,
        fronts=front_meta,nn=nn_meta,limits=asdict(state.limits),input_contract=state.input_contract,
        output_units=state.output_units,output_reference_plane=state.output_reference_plane,audit=state.audit,
        fit_seconds=state.fit_seconds,array_sha256={k:_digest(a) for k,a in arrays.items()})
    with path.open('wb') as stream:np.savez_compressed(stream,manifest=np.asarray(json.dumps(_encode(metadata),allow_nan=False)),**arrays)
    return path


def load_state(path):
    with np.load(path,allow_pickle=False) as archive:
        m=_decode(json.loads(str(archive['manifest'].item())))
        if m['version']!=1 or m['provenance']!=PROVENANCE or set(archive.files)!={'manifest',*m['array_sha256']}:
            raise ValueError('Archive provenance/version/keys mismatch')
        arrays={k:frozen_array(archive[k]) for k in m['array_sha256']}
    for k,a in arrays.items():
        expected=np.dtype('complex128') if k.endswith('coefficients') else np.dtype('float64')
        if a.dtype!=expected or not np.all(np.isfinite(a)) or _digest(a)!=m['array_sha256'][k]:raise ValueError('Array dtype/finite/integrity mismatch')
    raw=m['config'];raw['front']=_front_config(raw['front']);config=DVRModelsConfig(**raw)
    if not np.array_equal(arrays['fir'],fir(config.front.bank)):raise ValueError('FIR/config mismatch')
    d=m['dvr']
    dvr=DVRState(config.front.dvr,tuple(tuple(v) for v in d['knots']),d['envelope_rms'],d['training_max'],
        tuple(d['training_record_ids']),tuple(d['input_contract']),d['audit'],d['provenance'])
    positive(dvr.envelope_rms,'DVR train RMS');positive(dvr.training_max,'training max')
    if len(dvr.knots)!=len(config.front.dvr.delays):raise ValueError('Knot/delay shape mismatch')
    for knots in dvr.knots:route(np.array([0.]),knots)
    fronts={}
    if set(m['fronts'])!=set(KINDS):raise ValueError('Missing front state')
    for kind,f in m['fronts'].items():
        labels=tuple(tuple(v) for v in f['labels']);coeff=arrays[f'{kind}_coefficients'];rms=arrays[f'{kind}_column_rms']
        if coeff.shape!=(len(labels),) or rms.shape!=coeff.shape or np.any(rms<=0):raise ValueError('Front shape/scales invalid')
        fronts[kind]=FrontState(kind,config.front,dvr,coeff,rms,labels,tuple(m['input_contract']),m['output_units'],
            m['output_reference_plane'],tuple(f['training_ids']),f['audit'])
    def nn(name,width):
        a={k:arrays[f'{name}_{k}'] for k in PARAMETERS};mean=arrays[f'{name}_mean'];rms=arrays[f'{name}_rms']
        if mean.shape!=(width,) or rms.shape!=(width,) or np.any(rms<=0) or a['w1'].shape!=(width,config.hidden_width):raise ValueError('NN shape/scales invalid')
        from residual import _forward
        _forward(a,np.zeros((1,width)));positive(m['nn'][name]['label_rms'],'label RMS')
        return NNState(mean,rms,m['nn'][name]['label_rms'],a,m['nn'][name]['audit'])
    residuals={k:nn(k,4*config.history_taps) for k in RESIDUAL_FRONT}
    boundaries=tuple(m['boundaries']);route(np.array([0.]),boundaries)
    experts=tuple(nn(f'x{i}',2*config.history_taps) for i in range(len(boundaries)+1))
    if set(m['nn'])!={*RESIDUAL_FRONT,*[f'x{i}' for i in range(len(experts))]}:raise ValueError('Untrained/missing expert')
    limits=DigitalLimits(**m['limits']);limits.validate()
    return DVRModelsState(config,dvr,fronts,residuals,boundaries,experts,limits,tuple(m['input_contract']),
        m['output_units'],m['output_reference_plane'],m['audit'],m['fit_seconds'])
