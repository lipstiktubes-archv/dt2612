"""v per-carrier frozen GMP -> wideband residual NN; ix unshared direct NNs.

Uses ii's actual pure tanh/backprop/Adam routines without modifying ii or A.
All assumptions are research choices; synthetic drive teachers, never PA outputs.
"""
from dataclasses import asdict, dataclass, field, replace
import hashlib
import json
from pathlib import Path
from time import perf_counter
import math
import numpy as np
from carrier import Band, FilterBank, Channel, analyze, synthesize, roundtrip, band_energy, fir
from data_contract import IQRecord
from dpd_common import DigitalLimits, check_limits, integer, positive, validate_iq
from model_a import ModelConfig, ReferencePair, frozen_array, fit as fit_gmp, apply as apply_gmp
from model_a_storage import save_state as save_gmp, load_state as load_gmp
from residual import initialize, loss_grad, adam_step, _forward, _owners, PARAMETERS


PARTS=('train_front','train_residual','validation','test')


@dataclass(frozen=True)
class CarrierConfig:
    bank: FilterBank
    gmp: ModelConfig = field(default_factory=lambda:ModelConfig(gmp_memory=2,gmp_powers=(0,2),
        cross_lags=(),hidden_nodes=(),feature_taps=1,output_taps=1))
    history_taps: int = 2
    hidden_width: int = 8
    seed: int = 41
    epochs: int = 20
    learning_rate: float = .01
    patience: int = 6
    min_delta: float = 1e-8

    def __post_init__(self):
        if not isinstance(self.bank,FilterBank) or not isinstance(self.gmp,ModelConfig) or self.gmp.hidden_nodes:
            raise ValueError('Explicit bank and GMP-only front required')
        for name in ('history_taps','hidden_width','epochs','patience'): integer(getattr(self,name),name)
        integer(self.seed,'seed',0)
        positive(self.learning_rate,'learning_rate')
        if not math.isfinite(self.min_delta) or self.min_delta<0: raise ValueError('Invalid min_delta')

    @property
    def common_guard(self):
        return 2*self.bank.radius+self.gmp.memory_guard+self.history_taps-1


@dataclass(frozen=True)
class NNState:
    feature_mean: np.ndarray
    feature_rms: np.ndarray
    label_rms: float
    parameters: dict
    audit: dict


def _matrix(streams,rows,taps):
    return np.column_stack([component for stream in streams for k in range(taps)
        for component in (stream[rows-k].real,stream[rows-k].imag)]).astype(np.float64)


def _predict(nn,features):
    try:
        with np.errstate(over='raise',invalid='raise',divide='raise'):
            x=(features-nn.feature_mean)/nn.feature_rms
            y=_forward(nn.parameters,x)[0]
            return validate_iq(nn.label_rms*(y[:,0]+1j*y[:,1]))
    except FloatingPointError as exc:
        raise ValueError('Nonfinite carrier NN inference') from exc


def _fit_nn(blocks,config,limits,seed):
    # Each block is (raw real features, complex label, physical base, raw rows).
    try:
        with np.errstate(over='raise',invalid='raise',divide='raise'):
            xx=np.vstack([b[0] for b in blocks['train_residual']])
            yy=np.concatenate([b[1] for b in blocks['train_residual']])
            mean=xx.mean(axis=0)
            rms=np.sqrt(np.mean((xx-mean)**2,axis=0));rms=np.where(rms>0,rms,1)
            scale=float(np.sqrt(np.mean(abs(yy)**2)))
            if scale==0:scale=1.0
            x={part:(np.vstack([b[0] for b in bs])-mean)/rms for part,bs in blocks.items()}
            labels={part:np.concatenate([b[1] for b in bs]) for part,bs in blocks.items()}
            y={part:np.column_stack((a.real,a.imag))/scale for part,a in labels.items()}
    except FloatingPointError as exc:
        raise ValueError('Nonfinite carrier fit-only statistics') from exc
    if not all(np.all(np.isfinite(a)) for a in (mean,rms,*x.values(),*y.values())) or not math.isfinite(scale):
        raise ValueError('Nonfinite NN training statistics')
    def evaluate(parameters,part):
        loss=loss_grad(parameters,x[part],y[part])[0]
        output=_forward(parameters,x[part])[0]
        offset=0
        for block in blocks[part]:
            count=len(block[1]);base=block[2]
            candidate=scale*(output[offset:offset+count,0]+1j*output[offset:offset+count,1])+base
            check_limits(candidate,limits)
            offset+=count
        return loss
    parameters=initialize(xx.shape[1],config.hidden_width,seed=seed)
    best={k:v.copy() for k,v in parameters.items()}
    best_loss=evaluate(parameters,'validation')
    trace=[dict(epoch=0,train_loss=evaluate(parameters,'train_residual'),validation_loss=best_loss)]
    selected,stale,m,v=0,0,None,None
    for epoch in range(1,config.epochs+1):
        gradient=loss_grad(parameters,x['train_residual'],y['train_residual'])[1]
        parameters,m,v=adam_step(parameters,gradient,m,v,step=epoch,learning_rate=config.learning_rate)
        train_loss,val_loss=evaluate(parameters,'train_residual'),evaluate(parameters,'validation')
        trace.append(dict(epoch=epoch,train_loss=train_loss,validation_loss=val_loss))
        if val_loss<best_loss-config.min_delta:
            best_loss,selected,stale=val_loss,epoch,0
            best={k:a.copy() for k,a in parameters.items()}
        else:stale+=1
        if stale>=config.patience:break
    audit=dict(seed=seed,selected_epoch=selected,epochs_executed=len(trace)-1,trace=trace,
        raw_row_intervals={part:[[int(b[3][0]),int(b[3][-1])+1] for b in bs] for part,bs in blocks.items()},
        normalization_partition='train_residual',test_used=False,
        selection='earliest validation improvement > min_delta; epoch0 allowed; fixed patience',
        optimizer='ii pure full-batch Adam beta1=.9 beta2=.999 eps=1e-8; no clipping')
    return NNState(frozen_array(mean),frozen_array(rms),scale,{k:frozen_array(a) for k,a in best.items()},audit)


def _front_output(target,config,fronts):
    channels=analyze(target,config.bank)
    predicted=[]
    for c in channels:
        try:drive=apply_gmp(c.record,fronts[c.band_id])
        except FloatingPointError as exc:raise ValueError('Nonfinite per-carrier GMP') from exc
        rows=c.sample_indices[drive.sample_indices]
        r=replace(c.record,iq=drive.iq,valid_start=0,valid_stop=len(rows),role='drive',
            units=drive.units,reference_plane=drive.reference_plane)
        predicted.append(replace(c,record=r,sample_indices=rows))
    return synthesize(tuple(predicted),config.bank)


def _wide_features(target,u0,config,teacher=None):
    start=int(u0.sample_indices[0])+config.history_taps-1
    stop=int(u0.sample_indices[-1])+1
    if teacher is not None:start,stop=max(start,teacher.valid_start),min(stop,teacher.valid_stop)
    if start>=stop:raise ValueError('Insufficient wideband residual common context')
    rows=np.arange(start,stop)
    local=rows-int(u0.sample_indices[0])
    features=np.column_stack((_matrix([target.iq],rows,config.history_taps),
                             _matrix([u0.iq],local,config.history_taps)))
    return features,u0.iq[local],rows


def _direct_features(channel,config,teacher=None):
    start=int(channel.sample_indices[0])+config.history_taps-1
    stop=int(channel.sample_indices[-1])+1
    if teacher is not None:
        start=max(start,int(teacher.sample_indices[0]));stop=min(stop,int(teacher.sample_indices[-1])+1)
    if start>=stop:raise ValueError('Insufficient direct NN common context')
    rows=np.arange(start,stop)
    features=_matrix([channel.record.iq],rows-int(channel.sample_indices[0]),config.history_taps)
    return features,rows


@dataclass(frozen=True)
class CarrierState:
    config: CarrierConfig
    fronts: dict
    residual: NNState
    direct: dict
    limits: DigitalLimits
    input_contract: tuple
    output_units: str
    output_reference_plane: str
    audit: dict
    fit_seconds: float


def _contract(r):
    return (r.sample_rate_hz,r.units,r.reference_plane,r.alignment_rule_id,r.alignment_basis,r.provenance,r.target_linear_gain)


def fit(pairs,config,*,split,limits):
    """Fit native v/ix family from explicit synthetic ReferencePairs/four-way split.

    Full-rate complex IQ(N,), Hz bank clock and declared planes are mandatory.
    train_front fits per-carrier GMP; train_residual fits wideband residual v
    and independent-channel direct ix NNs; validation selects, never test.
    config holds FIR/memory/history/seed/Adam budgets; returns CarrierState
    with fronts/residual/direct/audit. Family fitting has shared cost; no I/O.
    """
    started=perf_counter();pairs=tuple(pairs)
    if not isinstance(config,CarrierConfig) or not all(isinstance(p,ReferencePair) for p in pairs):
        raise ValueError('CarrierConfig and ReferencePair dataset required')
    if not isinstance(limits,DigitalLimits):raise ValueError('Explicit common limits required')
    limits.validate()
    owners=_owners(pairs,split)  # unchanged ii four-way waveform/capture/trajectory rejection
    grouped={part:sorted((p for p in pairs if owners[p.target.record_id]==part),key=lambda p:p.target.record_id) for part in PARTS}
    first=grouped['train_front'][0]
    if first.target.sample_rate_hz!=config.bank.sample_rate_hz:raise ValueError('Bank rate mismatch')
    # Never analyze/use test IQ or its teachers for fitting or checkpoint selection.
    channels={}
    band_diagnostics={}
    for part in PARTS[:-1]:
        for p in grouped[part]:
            check_limits(p.reference_drive.iq[p.reference_drive.valid_start:p.reference_drive.valid_stop],limits)
            xx=analyze(p.target,config.bank);tt=analyze(p.reference_drive,config.bank)
            # GMP's existing local-row API requires both channel arrays to have
            # the SAME raw origin, even when original valid intervals differ.
            aligned_x,aligned_t=[],[]
            for x,t in zip(xx,tt):
                start=max(int(x.sample_indices[0]),int(t.sample_indices[0]))
                stop=min(int(x.sample_indices[-1])+1,int(t.sample_indices[-1])+1)
                if start>=stop:raise ValueError('No common real target/teacher analysis interval')
                for c,destination in ((x,aligned_x),(t,aligned_t)):
                    offset=int(c.sample_indices[0])
                    iq=c.record.iq[start-offset:stop-offset]
                    destination.append(replace(c,record=replace(c.record,iq=iq,valid_start=0,valid_stop=len(iq)),
                        sample_indices=frozen_array(np.arange(start,stop))))
            xx,tt=tuple(aligned_x),tuple(aligned_t)
            channels[p.target.record_id]={c.band_id:c for c in xx}
            channels[p.reference_drive.record_id]={c.band_id:c for c in tt}
            band_diagnostics[p.target.record_id]=band_energy(p.target,config.bank)
            band_diagnostics[p.reference_drive.record_id]=band_energy(p.reference_drive,config.bank)
    fronts={}
    # GMP-only fitter has no validation selection: mapping only supplies its three-way contract.
    front_split=dict(status='partitioned_not_scored',train=split['train_front'],
        validation=split['train_residual'],test=split['validation'])
    for band in config.bank.bands:
        pp=[ReferencePair(channels[p.target.record_id][band.band_id].record,
            channels[p.reference_drive.record_id][band.band_id].record,'synthetic_teacher')
            for part in PARTS[:-1] for p in grouped[part]]
        try:fronts[band.band_id]=fit_gmp(pp,config.gmp,split=front_split)
        except FloatingPointError as exc:raise ValueError('Nonfinite carrier GMP training') from exc
    frozen={name:g.coefficients.tobytes() for name,g in fronts.items()}
    blocks={part:[] for part in ('train_residual','validation')}
    rows_audit={part:{} for part in ('train_residual','validation')}
    for part in blocks:
        for p in grouped[part]:
            u0=_front_output(p.target,config,fronts)
            features,base,rows=_wide_features(p.target,u0,config,p.reference_drive)
            check_limits(base,limits)
            blocks[part].append((features,p.reference_drive.iq[rows]-base,base,rows))
            rows_audit[part][p.target.record_id]=[int(rows[0]),int(rows[-1])+1]
    residual=_fit_nn(blocks,config,limits,config.seed)
    direct={}
    for index,band in enumerate(config.bank.bands):
        blocks={part:[] for part in ('train_residual','validation')}
        for part in blocks:
            for p in grouped[part]:
                x=channels[p.target.record_id][band.band_id];t=channels[p.reference_drive.record_id][band.band_id]
                features,rows=_direct_features(x,config,t)
                teacher=t.record.iq[rows-int(t.sample_indices[0])]
                blocks[part].append((features,teacher,np.zeros(len(rows),complex),rows))
        direct[band.band_id]=_fit_nn(blocks,config,limits,config.seed+index+1)
    if frozen!={name:g.coefficients.tobytes() for name,g in fronts.items()}:raise RuntimeError('Frozen GMP changed')
    selection={'v':residual.audit,**{f'ix:{k}':v.audit for k,v in direct.items()}}
    audit=dict(version='carrier-v-ix-v1',design_assumptions=['fixed full-rate FIR bank','unshared carrier NNs',
        'v uses one post-synthesis wideband residual NN'],split={part:list(split[part]) for part in PARTS},
        rows=rows_audit,selection=selection,gmp_frozen=True,test_used_for_selection=False,
        teacher_kind='synthetic drive teacher; NOT PA/ILC',raw_rescale=False,phase_equivariance_guaranteed=False,
        front_sha256={k:hashlib.sha256(v).hexdigest() for k,v in frozen.items()},band_diagnostics=band_diagnostics)
    state=CarrierState(config,fronts,residual,direct,limits,_contract(first.target),first.reference_drive.units,
        first.reference_drive.reference_plane,audit,perf_counter()-started)
    # A joint sum may violate limits even if each independent NN channel did not.
    for part in ('train_residual','validation'):
        for p in grouped[part]:
            for kind in ('gmp','v','ix'):apply(p.target,state,kind=kind)
    return state


@dataclass(frozen=True)
class ModelOutput:
    iq: np.ndarray
    sample_indices: np.ndarray
    input_target_id: str
    units: str
    reference_plane: str
    safety: dict
    audit: dict
    apply_seconds: float


def apply(target,state,*,kind):
    """Target -> selected native complex drive and original finite-support rows.

    kind selects filters/gmp/v_off/v/ix; no teacher or PA output is accepted.
    Output units/plane come from state, not an inferred RF calibration.
    실제 FIR context만 사용하며 resampling/padding/장비 전송은 없습니다.
    """
    started=perf_counter()
    if not isinstance(state,CarrierState) or not isinstance(target,IQRecord) or target.role!='target':
        raise ValueError('Target and fitted CarrierState required')
    if _contract(target)!=state.input_contract:raise ValueError('Input contract mismatch')
    if kind not in ('filters','gmp','v_off','v','ix'):raise ValueError('Unknown carrier model')
    config=state.config
    if kind=='filters':
        out=roundtrip(target,config.bank)
        units,plane=target.units,target.reference_plane
    elif kind in ('gmp','v_off','v'):
        out=_front_output(target,config,state.fronts)
        units,plane=state.output_units,state.output_reference_plane
        if kind=='v':
            features,base,rows=_wide_features(target,out,config)
            out=replace(out,iq=frozen_array(base+_predict(state.residual,features)),sample_indices=frozen_array(rows))
    else:
        channels=[]
        for c in analyze(target,config.bank):
            features,rows=_direct_features(c,config)
            iq=_predict(state.direct[c.band_id],features)
            r=replace(c.record,iq=iq,valid_start=0,valid_stop=len(iq),role='drive',
                units=state.output_units,reference_plane=state.output_reference_plane)
            channels.append(replace(c,record=r,sample_indices=frozen_array(rows)))
        out=synthesize(tuple(channels),config.bank)
        units,plane=state.output_units,state.output_reference_plane
    # Common comparison mask includes both FIRs, GMP memory AND wideband NN history.
    start=target.valid_start+config.common_guard
    stop=target.valid_stop-2*config.bank.radius
    if start>=stop:raise ValueError('Insufficient common carrier/model memory context')
    mask=(out.sample_indices>=start)&(out.sample_indices<stop)
    rows=out.sample_indices[mask];iq=validate_iq(out.iq[mask])
    if not np.array_equal(rows,np.arange(start,stop)):raise ValueError('Incomplete real common mask')
    safety=check_limits(iq,state.limits)
    audit=dict(out.audit,kind=kind,teacher_used=False,common_reference_interval=[start,stop],
        excluded_edges=[[target.valid_start,start],[stop,target.valid_stop]],output_valid_interval=[0,len(rows)],
        common_model_memory_guard=config.gmp.memory_guard+config.history_taps-1,
        comparison_mask_policy='intersection all filters/GMP/v/ix real support and memory',
        input_band_energy=band_energy(target,config.bank),output_units=units,output_plane=plane)
    return ModelOutput(frozen_array(iq),frozen_array(rows),target.record_id,units,plane,safety,audit,perf_counter()-started)


def _digest(a):
    return hashlib.sha256(json.dumps([a.dtype.str,list(a.shape)]).encode()+a.tobytes()).hexdigest()


def save_state(state,path):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    if not isinstance(state,CarrierState):raise ValueError('CarrierState required')
    arrays={'fir':fir(state.config.bank)};nn_metadata={};fronts={}
    names=[('v',state.residual)]+[(f'ix{i}',state.direct[b.band_id]) for i,b in enumerate(state.config.bank.bands)]
    for name,nn in names:
        for k,a in dict(mean=nn.feature_mean,rms=nn.feature_rms,**nn.parameters).items():arrays[f'{name}_{k}']=a
        nn_metadata[name]=dict(label_rms=nn.label_rms,audit=nn.audit)
    for i,b in enumerate(state.config.bank.bands):
        companion=path.with_name(path.name+f'.gmp{i}.npz')
        save_gmp(state.fronts[b.band_id],companion)
        fronts[b.band_id]=hashlib.sha256(companion.read_bytes()).hexdigest()
    metadata=dict(version=1,config=asdict(state.config),limits=asdict(state.limits),audit=state.audit,
        input_contract=state.input_contract,output_units=state.output_units,output_reference_plane=state.output_reference_plane,
        fit_seconds=state.fit_seconds,nn=nn_metadata,front_sha256=fronts,array_sha256={k:_digest(a) for k,a in arrays.items()})
    with path.open('wb') as stream:
        np.savez_compressed(stream,manifest=np.asarray(json.dumps(metadata,allow_nan=False)),**arrays)
    return path


def load_state(path):
    path=Path(path)
    with np.load(path,allow_pickle=False) as archive:
        m=json.loads(str(archive['manifest'].item()))
        if m['version']!=1 or set(archive.files)!={'manifest',*m['array_sha256']}:raise ValueError('Archive version/keys mismatch')
        arrays={k:frozen_array(archive[k]) for k in m['array_sha256']}
    for k,a in arrays.items():
        if a.dtype!=np.dtype('float64') or not np.all(np.isfinite(a)) or _digest(a)!=m['array_sha256'][k]:
            raise ValueError('Array dtype/finite/integrity mismatch')
    raw=m['config'];bank=raw.pop('bank');bank['bands']=tuple(Band(**b) for b in bank['bands'])
    for k in ('gmp_powers','cross_lags','hidden_nodes'):raw['gmp'][k]=tuple(raw['gmp'][k])
    config=CarrierConfig(bank=FilterBank(**bank),**dict(raw,gmp=ModelConfig(**raw['gmp'])))
    if not np.array_equal(arrays['fir'],fir(config.bank)):raise ValueError('Saved FIR/config mismatch')
    def nn(name,width):
        mean,rms=arrays[f'{name}_mean'],arrays[f'{name}_rms']
        parameters={k:arrays[f'{name}_{k}'] for k in PARAMETERS}
        if mean.shape!=(width,) or rms.shape!=(width,) or np.any(rms<=0):raise ValueError('NN normalization shape/range invalid')
        if parameters['w1'].shape!=(width,config.hidden_width):raise ValueError('NN hidden shape invalid')
        _forward(parameters,np.zeros((1,width)))
        positive(m['nn'][name]['label_rms'],'label scale')
        return NNState(mean,rms,m['nn'][name]['label_rms'],parameters,m['nn'][name]['audit'])
    residual=nn('v',4*config.history_taps);direct={};fronts={}
    for i,b in enumerate(config.bank.bands):
        direct[b.band_id]=nn(f'ix{i}',2*config.history_taps)
        companion=path.with_name(path.name+f'.gmp{i}.npz')
        if hashlib.sha256(companion.read_bytes()).hexdigest()!=m['front_sha256'][b.band_id]:raise ValueError('GMP archive integrity mismatch')
        fronts[b.band_id]=load_gmp(companion)
        if fronts[b.band_id].config!=config.gmp:raise ValueError('GMP configuration mismatch')
    limits=DigitalLimits(**m['limits']);limits.validate()
    return CarrierState(config,fronts,residual,direct,limits,tuple(m['input_contract']),m['output_units'],
        m['output_reference_plane'],m['audit'],m['fit_seconds'])
