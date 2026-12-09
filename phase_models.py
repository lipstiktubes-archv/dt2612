"""Optional phase coordinates for v/ix/iii/iv/vii/x, no native API edits.

OFF wraps native v1 models exactly. ON reinitializes NNs, keeping frozen fronts,
DVR knots, routing boundaries, fixed mixers, delays and raw reference indices.
"""
from dataclasses import asdict, dataclass, replace
import hashlib
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from carrier import analyze, synthesize
import carrier_models as cm
import dvr_models as dm
from dvr_basis import route
from joint_front import predict_front
from data_contract import IQRecord
from dpd_common import check_limits, validate_iq
from model_a import frozen_array
from residual import _owners
from phase_normalize import PhaseNormalizeConfig, normalize_phase, encode_target, restore_phase, pack_iq


KINDS = ('v','ix','iii','iv','vii','x')


@dataclass(frozen=True)
class PhaseModelsConfig:
    phase_mode: str = 'off'
    tau: float = 0.
    zero_response_assumed: bool = False

    def __post_init__(self):
        if self.phase_mode not in ('off','on'):
            raise ValueError('Explicit off/on phase mode required')
        p = PhaseNormalizeConfig(enabled=self.phase_mode=='on',zero_threshold=self.tau,
                                 zero_response_assumed=self.zero_response_assumed)
        object.__setattr__(self,'tau',p.zero_threshold)


def _family(model):
    if isinstance(model,cm.CarrierState):return 'carrier'
    if isinstance(model,dm.DVRModelsState):return 'dvr'
    raise ValueError('Native fitted CarrierState or DVRModelsState required')


def _nns(model):
    if _family(model)=='carrier':
        return [('v',model.residual)]+[(f'ix:{b.band_id}',model.direct[b.band_id]) for b in model.config.bank.bands]
    return list(model.residuals.items())+[(f'x:{i}',n) for i,n in enumerate(model.experts)]


def _fingerprints(model):
    return {k:hashlib.sha256(f.coefficients.tobytes()).hexdigest() for k,f in model.fronts.items()}


def _manifest(model,config):
    family=_family(model)
    bank=model.config.bank if family=='carrier' else model.config.front.bank
    H=model.config.history_taps
    guard=model.config.gmp.memory_guard if family=='carrier' else max(
        model.config.front.gmp.memory_guard,model.config.front.dvr.memory_guard)
    past=2*bank.radius+guard+H-1
    return json.loads(json.dumps(dict(schema='phase-models-v1',family=family,phase_config=asdict(config),
        native_config=asdict(model.config),front_coefficients_sha256=_fingerprints(model),
        input_contract=model.input_contract,output_units=model.output_units,output_reference_plane=model.output_reference_plane,
        raw_rescaling=False,phase_context_dtype='complex128',nn_dtype='float64',output_dtype='complex128',
        accepted_input_dtype=['complex64','complex128'],tau_units=model.input_contract[1],lowenergy='diagnostic only',
        residual_anchor_domain='raw target complete finite FIR/model dependency support at original centers',
        anchor_policy='max magnitude; first exact maximum in declared order; no near-tie tolerance',
        residual_anchor_offsets=[0]+list(range(-1,-past-1,-1))+list(range(1,2*bank.radius+1)),
        residual_latency_lookahead_samples=2*bank.radius,
        ix_anchor='each analyzed channel output complete NN history; no cross-channel complex context',
        ix_independent_rotation_assumption=True,channel_order=[b.band_id for b in bank.bands],
        direct_anchor_offsets=list(range(0,-H,-1)),feature_order='streams then current-to-past taps; I,Q pairs',
        x_route='unchanged current abs(raw x); exact boundary belongs right',
        boundaries=list(model.boundaries) if family=='dvr' else None,
        knots=model.dvr.knots if family=='dvr' else None,
        state_contract='finite stateless models only; no external recurrent/filter state',
        restore='residual delta restored once then raw u0 added; direct output restored once',
        mode_binding='trained mode fixed; ON requires new NN initialization',
        legacy='native v1 is OFF only; load natively then explicitly wrap OFF; no direct phase archive migration',
        claim='synthetic drive reproduction only; DVR-principle candidate not paper equivalence')))


@dataclass(frozen=True)
class PhaseModelsState:
    config: PhaseModelsConfig
    family: str
    model: object
    manifest: dict

    def networks(self):
        return tuple(n for _,n in _nns(self.model))


def _validate(state,phase_mode=None):
    if not isinstance(state,PhaseModelsState):raise ValueError('PhaseModelsState required')
    if phase_mode is not None and phase_mode!=state.config.phase_mode:
        raise ValueError('Requested phase mode differs from trained mode')
    if state.family!=_family(state.model) or state.manifest!=_manifest(state.model,state.config):
        raise ValueError('Trained phase contract changed; refit required')
    if state.config.phase_mode=='on' and any(n.audit.get('phase_mode')!='on' for _,n in _nns(state.model)):
        raise ValueError('NN trained mode conflict')
    if state.model.audit.get('phase_mode','off')!=state.config.phase_mode:
        raise ValueError('Native/phase trained mode conflict')
    state.model.limits.validate()


@dataclass(frozen=True)
class PhaseContext:
    raw_features: np.ndarray
    base: np.ndarray
    rows: np.ndarray
    phase: object
    offsets: tuple
    anchor_domain: str

    @property
    def features(self):
        return pack_iq(self.phase.related).reshape(self.raw_features.shape)


def make_context(history,features,base,rows,config,units,offsets,anchor_domain,*,complex_features=None):
    """Pure explicit context; history includes every declared finite dependency."""
    features=np.asarray(features,dtype=np.float64)
    rows=np.asarray(rows)
    base=np.asarray(base,dtype=np.complex128)
    if (features.ndim!=2 or features.shape[0]!=len(rows) or features.shape[1]%2 or base.shape!=(len(rows),)
            or not np.all(np.isfinite(features)) or rows.ndim!=1 or not np.issubdtype(rows.dtype,np.integer)
            or not np.all(np.diff(rows)>0)):
        raise ValueError('Finite paired IQ features, base and increasing raw indices required')
    streams=features[:,0::2]+1j*features[:,1::2] if complex_features is None else np.asarray(complex_features,dtype=np.complex128)
    if streams.shape!=(len(rows),features.shape[1]//2):raise ValueError('Complex companion shape mismatch')
    p=PhaseNormalizeConfig(enabled=config.phase_mode=='on',amplitude_units=units,
        zero_threshold=config.tau,zero_response_assumed=config.zero_response_assumed)
    phase=normalize_phase(np.asarray(history,dtype=np.complex128),config=p,u0=base,related=streams)
    if config.phase_mode=='on' and not np.all(phase.valid_mask):
        raise ValueError(f'Invalid ON phase context: {phase.invalid_reason}; zero-response assumption required at origin')
    return PhaseContext(frozen_array(features),frozen_array(base),frozen_array(rows),phase,tuple(offsets),anchor_domain)


def _raw_context(target,features,base,rows,state,*,direct=False):
    H=state.model.config.history_taps
    offsets=tuple(range(0,-H,-1)) if direct else tuple(state.manifest['residual_anchor_offsets'])
    indices=rows[:,None]+np.array(offsets)
    if np.any(indices<target.valid_start) or np.any(indices>=target.valid_stop):
        raise ValueError('Incomplete real dependency support; no padding or assumed-zero past state')
    return make_context(target.iq[indices],features,base,rows,state.config,target.units,offsets,'raw_target')


def _wide(target,state,kind,teacher=None):
    if state.family=='carrier':
        out=cm._front_output(target,state.model.config,state.model.fronts)
    else:
        out=predict_front(target,state.model.fronts[dm.RESIDUAL_FRONT[kind]])
    features,base,rows=cm._wide_features(target,out,state.model.config,teacher)
    # DVR common mask is intentionally conservative and shared by every structure.
    if state.family=='dvr':
        common=dm._common_rows(target,state.model.config,teacher)
        keep=np.isin(rows,common)
        features,base,rows=features[keep],base[keep],rows[keep]
    return _raw_context(target,features,base,rows,state)


def _channel_context(channel,config,state,teacher=None):
    features,rows=cm._direct_features(channel,config,teacher)
    H=config.history_taps
    local=rows-int(channel.sample_indices[0])
    indices=local[:,None]-np.arange(H)
    if np.any(indices<channel.record.valid_start) or np.any(indices>=channel.record.valid_stop):
        raise ValueError('Incomplete analyzed-channel history')
    return make_context(channel.record.iq[indices],features,np.zeros(len(rows),complex),rows,state.config,
        channel.record.units,tuple(range(0,-H,-1)),f'analyzed_channel:{channel.band_id}')


def contexts(target,state,*,kind):
    """Teacher-free inference contexts, carrying exact original raw center rows."""
    _validate(state)
    _target(target,state)
    if kind in ('v','iii','iv','vii'):
        if (kind=='v')!=(state.family=='carrier'):raise ValueError('Wrong family/kind')
        return (_wide(target,state,kind),)
    if kind=='ix' and state.family=='carrier':
        return tuple(_channel_context(c,state.model.config,state) for c in analyze(target,state.model.config.bank))
    if kind=='x' and state.family=='dvr':
        rows=dm._common_rows(target,state.model.config)
        features=cm._matrix([target.iq],rows,state.model.config.history_taps)
        return (_raw_context(target,features,np.zeros(len(rows),complex),rows,state,direct=True),)
    raise ValueError('Unsupported phase kind')


def predict_context(nn,context):
    """Return restored delta/direct output ONLY; origin bias is gated by helper."""
    canonical=np.zeros(len(context.rows),complex)
    active=context.phase.active_mask
    if np.any(active):canonical[active]=cm._predict(nn,context.features[active])
    return restore_phase(canonical,context.phase)


def _subset(context,use):
    fields={}
    for name in ('history','u0','label','q','anchor_index','active_mask','valid_mask',
                 'related','state','anchor_mag','allzero','lowenergy'):
        value=getattr(context.phase,name)
        fields[name]=None if value is None else frozen_array(value[use])
    fields['invalid_reason']=tuple(np.asarray(context.phase.invalid_reason,dtype=object)[use].tolist())
    phase=replace(context.phase,**fields)
    return replace(context,raw_features=frozen_array(context.raw_features[use]),base=frozen_array(context.base[use]),
        rows=frozen_array(context.rows[use]),phase=phase)


def _target(target,state):
    if (not isinstance(target,IQRecord) or target.role!='target' or cm._contract(target)!=state.model.input_contract
            or target.iq.dtype not in (np.dtype('complex64'),np.dtype('complex128'))):
        raise ValueError('Target input units/rate/reference/dtype contract mismatch')
    validate_iq(target.iq)


def _train(blocks,config,limits,seed):
    prepared={part:[] for part in ('train_residual','validation')}
    for part in prepared:
        for b,teacher in blocks[part]:
            canonical=encode_target(np.asarray(teacher,dtype=np.complex128),b.base,b.phase)
            use=b.phase.active_mask
            if np.any(use):
                prepared[part].append((b.features[use],canonical[use],b.phase.u0[use],b.rows[use]))
        if not prepared[part]:raise ValueError('NN partition has no nonzero active history rows')
    nn=cm._fit_nn(prepared,config,limits,seed)
    return replace(nn,audit=dict(nn.audit,phase_mode='on',anchor_teacher_used=False,
        origin_rows_excluded_from_NN_loss=True,phase_context_dtype='complex128',
        phase_training_rows={part:[b.rows[b.phase.active_mask].tolist() for b,_ in blocks[part]] for part in prepared},
        lowenergy_rows={part:int(sum(b.phase.lowenergy.sum() for b,_ in blocks[part])) for part in prepared}))


def fit(pairs,base,*,split,config=None):
    """Wrap an independently fitted native OFF state, or train fresh ON NNs.

    Fronts, knots and boundaries are reused, never refit here. Native state split
    must match exactly. Passing an ON state back as a base is explicitly refused.
    ReferencePairs/four-way split/native CarrierState or DVRModelsState return
    PhaseModelsState. config carries mode/tau (input-amplitude units)/zero rule;
    native config carries NN seed/history/epochs. No files or transport effects.
    Inspect manifest, model.fronts, model.dvr/boundaries and networks().
    """
    config=PhaseModelsConfig() if config is None else config
    if not isinstance(config,PhaseModelsConfig):raise ValueError('PhaseModelsConfig required')
    family=_family(base)
    if base.audit.get('phase_mode','off')!='off':raise ValueError('A native OFF base is required; no adaptive mode toggle')
    pairs=tuple(pairs)
    owners=_owners(pairs,split)
    if any(sorted(base.audit['split'][part])!=sorted(split[part]) for part in cm.PARTS):
        raise ValueError('Frozen base split differs from requested training split')
    if any(cm._contract(p.target)!=base.input_contract or
           (p.reference_drive.units,p.reference_drive.reference_plane)!=(base.output_units,base.output_reference_plane)
           for p in pairs):raise ValueError('Native/phase input or teacher unit contract mismatch')
    base.limits.validate()
    if config.phase_mode=='off':return PhaseModelsState(config,family,base,_manifest(base,config))
    groups={part:sorted((p for p in pairs if owners[p.target.record_id]==part),key=lambda p:p.target.record_id)
            for part in cm.PARTS}
    state=PhaseModelsState(config,family,base,_manifest(base,config))
    frozen=_fingerprints(base)
    # Do not analyze test data/teachers or refit front/knots/route boundaries.
    for part in cm.PARTS[:-1]:
        for p in groups[part]:check_limits(p.reference_drive.iq[p.reference_drive.valid_start:p.reference_drive.valid_stop],base.limits)
    names=('v',) if family=='carrier' else tuple(dm.RESIDUAL_FRONT)
    fitted={}
    for i,kind in enumerate(names):
        blocks={part:[] for part in ('train_residual','validation')}
        for part in blocks:
            for p in groups[part]:
                b=_wide(p.target,state,kind,p.reference_drive)
                check_limits(b.base,base.limits)
                blocks[part].append((b,p.reference_drive.iq[b.rows]))
        fitted[kind]=_train(blocks,base.config,base.limits,base.config.seed+i)
    if family=='carrier':
        direct={}
        for i,band in enumerate(base.config.bank.bands):
            blocks={part:[] for part in ('train_residual','validation')}
            for part in blocks:
                for p in groups[part]:
                    x=next(c for c in analyze(p.target,base.config.bank) if c.band_id==band.band_id)
                    t=next(c for c in analyze(p.reference_drive,base.config.bank) if c.band_id==band.band_id)
                    b=_channel_context(x,base.config,state,t)
                    blocks[part].append((b,t.record.iq[b.rows-int(t.sample_indices[0])]))
            direct[band.band_id]=_train(blocks,base.config,base.limits,base.config.seed+i+1)
        model=replace(base,residual=fitted['v'],direct=direct,audit=dict(base.audit,phase_mode='on',phase_normalize_integrated=True))
    else:
        experts=[]
        for index in range(len(base.experts)):
            blocks={part:[] for part in ('train_residual','validation')}
            for part in blocks:
                for p in groups[part]:
                    rows=dm._common_rows(p.target,base.config,p.reference_drive)
                    rows=rows[route(abs(p.target.iq[rows]),base.boundaries)==index]
                    if len(rows):
                        features=cm._matrix([p.target.iq],rows,base.config.history_taps)
                        b=_raw_context(p.target,features,np.zeros(len(rows),complex),rows,state,direct=True)
                        blocks[part].append((b,p.reference_drive.iq[rows]))
            experts.append(_train(blocks,base.config,base.limits,base.config.seed+10+index))
        model=replace(base,residuals=fitted,experts=tuple(experts),audit=dict(base.audit,phase_mode='on',phase_normalize_integrated=True))
    selection={name:n.audit for name,n in _nns(model)}
    model=replace(model,audit=dict(model.audit,selection=selection,
        phase_statistics='train_residual active rows ONLY; fronts/knots/route frozen',
        phase_test_used_for_selection=False))
    if frozen!=_fingerprints(model):raise RuntimeError('Frozen fronts changed')
    state=PhaseModelsState(config,family,model,_manifest(model,config))
    for part in ('train_residual','validation'):
        for p in groups[part]:
            for kind in (('v','ix') if family=='carrier' else ('iii','iv','vii','x')):
                apply(p.target,state,kind=kind)
    return state


@dataclass(frozen=True)
class PhaseOutput:
    iq: np.ndarray
    sample_indices: np.ndarray
    input_target_id: str
    units: str
    reference_plane: str
    safety: dict
    audit: dict
    apply_seconds: float


def _rows(target,state):
    if state.family=='dvr':return dm._common_rows(target,state.model.config)
    c=state.model.config
    start,stop=target.valid_start+c.common_guard,target.valid_stop-2*c.bank.radius
    if start>=stop:raise ValueError('Insufficient real shared filter/model support')
    return np.arange(start,stop)


def apply(target,state,*,kind,phase_mode=None,residual_enabled=True):
    """Teacher-free; assertion-only mode argument cannot toggle trained weights.

    complex target(N,) -> complex128 drive(valid_N,), original raw center rows
    and phase/route audit. kind v/ix/iii/iv/vii/x selects the trained path.
    단위/기준면/Hz는 state와 일치해야 하며 raw front에 잔차를 한 번만 더함.
    No state update, test-time fitting, sample padding, SG transfer or PA claim.
    """
    started=perf_counter()
    _validate(state,phase_mode);_target(target,state)
    allowed=('v','ix') if state.family=='carrier' else ('iii','iv','vii','x')
    if kind not in allowed:raise ValueError('Unsupported phase family/kind')
    if not isinstance(residual_enabled,bool):raise ValueError('Boolean residual switch required')
    if state.config.phase_mode=='off':
        if state.family=='carrier':
            return cm.apply(target,state.model,kind='gmp' if kind=='v' and not residual_enabled else kind)
        return dm.apply(target,state.model,kind=kind,residual_enabled=residual_enabled)
    rows=_rows(target,state)
    bank=state.model.config.bank if state.family=='carrier' else state.model.config.front.bank
    # Native analysis rejects zero-energy records. Here the explicit complete-zero
    # finite-state contract allows exact zero without inventing channel histories.
    if np.all(target.iq[target.valid_start:target.valid_stop]==0):
        if not state.config.zero_response_assumed:raise ValueError('Invalid ON origin: zero-response assumption required')
        iq=np.zeros(len(rows),complex);phase_audit={'complete_raw_origin':True,'NN_evaluated':False}
        original={}
    else:
        blocks=contexts(target,state,kind=kind)
        if kind in ('v','iii','iv','vii'):
            b=blocks[0]
            nn=state.model.residual if kind=='v' else state.model.residuals[kind]
            check_limits(b.base,state.model.limits)
            iq=b.base+(predict_context(nn,b) if residual_enabled else 0)
            actual=b.rows;original={}
        elif kind=='ix':
            channels=[]
            for c,b in zip(analyze(target,bank),blocks):
                predicted=predict_context(state.model.direct[c.band_id],b)
                r=replace(c.record,iq=predicted,valid_start=0,valid_stop=len(predicted),role='drive',
                    units=state.model.output_units,reference_plane=state.model.output_reference_plane)
                channels.append(replace(c,record=r,sample_indices=b.rows))
            out=synthesize(tuple(channels),bank)
            iq,actual,original=out.iq,out.sample_indices,out.audit
        else:
            b=blocks[0];actual=b.rows;iq=np.empty(len(b.rows),complex)
            owners=route(abs(target.iq[b.rows]),state.model.boundaries)
            # Canonical teacher training used this identical raw-envelope route.
            for index,expert in enumerate(state.model.experts):
                use=owners==index
                if np.any(use):
                    # No other expert's bias/output leaks into selected rows.
                    iq[use]=predict_context(expert,_subset(b,use))
            original={'hard_route_boundaries':list(state.model.boundaries),'hard_route_owners':owners.tolist()}
        positions=np.searchsorted(actual,rows)
        if np.any(positions>=len(actual)) or not np.array_equal(actual[positions],rows):
            raise ValueError('Incomplete original-index common mask')
        iq=iq[positions]
        phase_audit={str(i):dict(anchor_domain=b.anchor_domain,offsets=list(b.offsets),
            rows=[int(b.rows[0]),int(b.rows[-1])+1],phase=b.phase.audit()) for i,b in enumerate(blocks)}
    validate_iq(iq);safety=check_limits(iq,state.model.limits)
    audit=dict(original,kind=kind,phase_mode='on',teacher_used=False,phase_context=phase_audit,
        common_reference_interval=[int(rows[0]),int(rows[-1])+1],raw_support=[target.valid_start,target.valid_stop],
        bank_rule_id=bank.rule_id,phase_origin_sample=bank.phase_origin_sample,
        analysis_group_delay_samples=bank.radius,synthesis_group_delay_samples=bank.radius,
        filter_delay_compensated_in_raw_centers=True,padding=False,raw_rescale=False,
        phase_equivariance_guaranteed=False)
    return PhaseOutput(frozen_array(iq),frozen_array(rows),target.record_id,state.model.output_units,
        state.model.output_reference_plane,safety,audit,perf_counter()-started)


def save_state(state,path):
    _validate(state)
    path=Path(path)
    if path.suffix!='.npz' or path.name.endswith('.model.npz'):raise ValueError('Distinct phase .npz archive required')
    modelpath=path.with_suffix('.model.npz')
    paths=[path,modelpath]
    if state.family=='carrier':paths += [modelpath.with_name(modelpath.name+f'.gmp{i}.npz') for i in range(len(state.model.config.bank.bands))]
    if any(p.exists() for p in paths):raise FileExistsError('Refusing to overwrite an existing phase/native archive')
    path.parent.mkdir(parents=True,exist_ok=True)
    native=cm if state.family=='carrier' else dm
    native.save_state(state.model,modelpath)
    metadata=dict(schema='phase-models-archive-v1',contract=state.manifest,
        native_archive_sha256=hashlib.sha256(modelpath.read_bytes()).hexdigest())
    with path.open('wb') as stream:np.savez_compressed(stream,manifest=np.asarray(json.dumps(metadata,allow_nan=False)))
    return path


def load_state(path,*,expected_phase_mode=None):
    path=Path(path)
    with np.load(path,allow_pickle=False) as archive:
        m=json.loads(str(archive['manifest'].item()))
        if m.get('schema')!='phase-models-archive-v1' or archive.files!=['manifest']:
            raise ValueError('Native legacy archive has no phase mode; load natively then wrap OFF; no implicit migration')
    family=m['contract']['family']
    if family not in ('carrier','dvr'):raise ValueError('Unknown phase family')
    modelpath=path.with_suffix('.model.npz')
    if hashlib.sha256(modelpath.read_bytes()).hexdigest()!=m['native_archive_sha256']:
        raise ValueError('Native companion integrity mismatch')
    model=(cm if family=='carrier' else dm).load_state(modelpath)
    config=PhaseModelsConfig(**m['contract']['phase_config'])
    state=PhaseModelsState(config,family,model,m['contract'])
    _validate(state,expected_phase_mode)
    return state
