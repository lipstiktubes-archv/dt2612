"""Phase-normalized frozen-GMP -> trainable residual NN, independent wrapper.

Shares ii's exact GMP, gradient, Adam, split checks, validation selection and
limits. Never changes raw IQ or the GMP bypass. Synthetic drive teachers only.
"""
from dataclasses import asdict, dataclass, field, replace
import hashlib
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from data_contract import IQRecord
from dpd_common import DigitalLimits, check_limits, validate_iq
from model_a import ReferencePair, fit as fit_gmp, frozen_array
import residual as ii
from phase_normalize import (PhaseNormalizeConfig, PhaseNormalized, normalize_phase,
                             encode_target, restore_phase, pack_iq)


@dataclass(frozen=True)
class PhaseResidualConfig:
    residual: ii.ResidualConfig = field(default_factory=ii.ResidualConfig)
    phase_mode: str = 'off'
    tau: float = 0.0
    zero_response_assumed: bool = False

    def __post_init__(self):
        if not isinstance(self.residual, ii.ResidualConfig) or self.phase_mode not in ('off','on'):
            raise ValueError('ResidualConfig and explicit off/on phase_mode required')
        p = PhaseNormalizeConfig(enabled=self.phase_mode=='on', zero_threshold=self.tau,
                                 zero_response_assumed=self.zero_response_assumed)
        object.__setattr__(self,'tau',p.zero_threshold)


def _contract(config, front):
    return dict(version='phase-residual-v1',config=json.loads(json.dumps(asdict(config))),
        phase_mode=config.phase_mode, anchor='raw target complete dependency history maximum; exact tie first',
        anchor_channel_order=['target'], anchor_tap_delays=list(range(config.residual.memory_guard+1)),
        nn_feature_order='x taps then optional u0 taps; each I then Q; current to past',
        input_units=front.input_contract[1],input_reference_plane=front.input_contract[2],
        companion_units=front.output_units,companion_reference_plane=front.output_reference_plane,
        amplitude_normalization=False,tau_units=front.input_contract[1],tau_diagnostic_only=True,
        input_dtype='complex64 or complex128; native raw GMP arithmetic retained',
        phase_context_dtype='complex128',nn_dtype='float64',output_dtype='complex128',
        zero_response_assumed=config.zero_response_assumed,
        relevant_state='stateless finite causal GMP/MLP only; no external hidden state',
        restore='raw u0 + q * canonical delta exactly once',
        mode_binding='trained mode immutable; refit from scratch to change mode',
        teacher_kind='synthetic_teacher',claim='drive reference reproduction ONLY; not PA/ILC')


@dataclass(frozen=True)
class PhaseResidualState:
    config: PhaseResidualConfig
    nn: ii.ResidualState
    manifest: dict


def _validate(state, phase_mode=None):
    if not isinstance(state,PhaseResidualState):
        raise ValueError('Fitted PhaseResidualState required')
    if phase_mode is not None and phase_mode != state.config.phase_mode:
        raise ValueError('Requested phase mode differs from trained mode; refit required')
    if state.nn.config != state.config.residual or state.manifest != _contract(state.config,state.nn.front):
        raise ValueError('Trained phase contract changed; refit required')
    if state.nn.audit.get('phase_mode') != state.config.phase_mode:
        raise ValueError('NN checkpoint phase mode conflict')
    state.nn.limits.validate()


@dataclass(frozen=True)
class PhaseBasis:
    features: np.ndarray
    u0: np.ndarray
    sample_indices: np.ndarray
    context: PhaseNormalized


def _raw_basis(target, front, config, teacher=None):
    if not isinstance(target,IQRecord) or target.iq.dtype not in (np.dtype('complex64'),np.dtype('complex128')):
        raise ValueError('complex64/128 target IQRecord required')
    # Actual ii path supplies complete causal support and exact existing OFF features.
    raw = ii._raw_basis(target,front,config.residual,teacher)
    rows = raw.sample_indices
    guard = config.residual.memory_guard
    history = np.asarray(target.iq[rows[:,None]-np.arange(guard+1)],dtype=np.complex128)
    h = config.residual.history_taps
    x = np.asarray(target.iq[rows[:,None]-np.arange(h)],dtype=np.complex128)
    # Reconstruct the complex NN streams from ii's explicit I/Q feature layout.
    streams = raw.features[:,0::2]+1j*raw.features[:,1::2]
    u0_history = streams[:,h:] if config.residual.inputs=='x_u0' else np.empty((len(rows),0),complex)
    related = np.column_stack((x,u0_history)).astype(np.complex128)
    phase_config = PhaseNormalizeConfig(enabled=config.phase_mode=='on',amplitude_units=target.units,
        zero_threshold=config.tau,zero_response_assumed=config.zero_response_assumed)
    context = normalize_phase(history,config=phase_config,u0=np.asarray(raw.u0,dtype=np.complex128),related=related)
    if config.phase_mode=='on' and not np.all(context.valid_mask):
        raise ValueError(f'Invalid ON phase context: {context.invalid_reason}')
    if config.phase_mode=='off':
        features = raw.features  # Bit-exact original ii order and dtype.
    else:
        features = pack_iq(context.related).reshape(len(rows),config.residual.input_width)
    return PhaseBasis(frozen_array(ii._finite_real(features,'phase features')),raw.u0,rows,context)


def basis(target,state,*,phase_mode=None):
    """Target(N,) -> PhaseBasis(features, raw u0, original rows, phase context).

    float64 NN features follow frozen causal history; complex u0 is unchanged.
    phase_mode asserts the trained mode, never toggles a fitted checkpoint.
    원 단위/기준면/Hz·유효구간을 검사하며 teacher/PA 관측은 받지 않습니다.
    """
    _validate(state,phase_mode)
    if not isinstance(target,IQRecord) or target.target_linear_gain != state.nn.audit['target_linear_gain']:
        raise ValueError('Target gain contract mismatch')
    b = _raw_basis(target,state.nn.front,state.config)
    try:
        with np.errstate(over='raise',invalid='raise',divide='raise'):
            features = (b.features-state.nn.feature_mean)/state.nn.feature_rms
    except FloatingPointError as exc:
        raise ValueError('Nonfinite frozen feature normalization') from exc
    return PhaseBasis(frozen_array(ii._finite_real(features,'normalized features')),b.u0,b.sample_indices,b.context)


def _canonical(parameters, features, active):
    output = np.zeros((len(features),2))
    if np.any(active):
        output[active] = ii._forward(parameters,features[active])[0]
    return output


def _delta(output, scale, context):
    try:
        with np.errstate(over='raise',invalid='raise'):
            canonical = scale*(output[:,0]+1j*output[:,1])
    except FloatingPointError as exc:
        raise ValueError('Nonfinite canonical delta') from exc
    return restore_phase(np.asarray(canonical,dtype=np.complex128),context)


def fit(pairs,config,*,split,limits):
    """New independent fit; no continuation/update that can switch trained mode.

    ReferencePair tuple + four-way grouped split + digital limits -> frozen
    PhaseResidualState. GMP uses train_front; NN learns teacher drive minus
    frozen GMP on train_residual, selecting checkpoints on validation only.
    target/teacher IQ are complex(N,) at declared Hz/planes; output is drive,
    not PA output. seed/history/width/epochs live in config.residual; inspect
    state.nn.audit and state.manifest. No disk/instrument I/O or test fitting.
    """
    started = perf_counter()
    pairs = tuple(pairs)
    if not isinstance(config,PhaseResidualConfig) or not all(isinstance(p,ReferencePair) for p in pairs):
        raise ValueError('ReferencePair dataset and PhaseResidualConfig required')
    if not isinstance(limits,DigitalLimits):
        raise ValueError('Explicit common DigitalLimits required')
    limits.validate()
    owners = ii._owners(pairs,split)
    if any(p.target.iq.dtype not in (np.dtype('complex64'),np.dtype('complex128')) for p in pairs):
        raise ValueError('complex64/128 raw IQ required')
    if config.phase_mode=='off':
        nn = ii.fit(pairs,config.residual,split=split,limits=limits)
        nn = replace(nn,audit=dict(nn.audit,phase_mode='off'))
        return PhaseResidualState(config,nn,_contract(config,nn.front))
    cfg = config.residual
    grouped = {part:sorted((p for p in pairs if owners[p.target.record_id]==part),
        key=lambda p:p.target.record_id) for part in ii.PARTITIONS}
    front_split = dict(status='partitioned_not_scored',train=split['train_front'],
        validation=split['train_residual']+split['validation'],test=split['test'])
    try:
        front = fit_gmp(pairs,cfg.gmp,split=front_split)
    except FloatingPointError as exc:
        raise ValueError('Nonfinite GMP fit') from exc
    front_bytes = front.coefficients.tobytes()
    blocks = {part:[_raw_basis(p.target,front,config,p.reference_drive) for p in grouped[part]]
              for part in ('train_residual','validation')}
    active = {part:np.concatenate([b.context.active_mask for b in blocks[part]]) for part in blocks}
    if any(not np.any(mask) for mask in active.values()):
        raise ValueError('Each NN fit/validation partition requires nonzero active history rows')
    train_x = np.vstack([b.features for b in blocks['train_residual']])[active['train_residual']]
    try:
        with np.errstate(over='raise',invalid='raise',divide='raise'):
            mean = np.mean(train_x,axis=0)
            rms = np.sqrt(np.mean((train_x-mean)**2,axis=0))
            zero_features = np.flatnonzero(rms==0).tolist()
            rms = np.where(rms>0,rms,1)
            labels = {part:np.concatenate([encode_target(
                np.asarray(p.reference_drive.iq[b.sample_indices],dtype=np.complex128),
                np.asarray(b.u0,dtype=np.complex128),b.context)
                for p,b in zip(grouped[part],blocks[part])]) for part in blocks}
            residual_rms = float(np.sqrt(np.mean(abs(labels['train_residual'][active['train_residual']])**2)))
            if residual_rms==0: residual_rms=1.
            features = {part:(np.vstack([b.features for b in blocks[part]])-mean)/rms for part in blocks}
            targets = {part:pack_iq(y)/residual_rms for part,y in labels.items()}
    except FloatingPointError as exc:
        raise ValueError('Nonfinite train-residual-only statistics/labels') from exc
    for a in (mean,rms,*features.values(),*targets.values()):
        ii._finite_real(a,'fit statistic')
    for part in ('train_front','train_residual','validation'):
        for p in grouped[part]:
            check_limits(p.reference_drive.iq[p.reference_drive.valid_start:p.reference_drive.valid_stop],limits)
    def evaluate(parameters,part):
        mask = active[part]
        loss = ii.loss_grad(parameters,features[part][mask],targets[part][mask])[0]
        output = _canonical(parameters,features[part],mask)
        offset = 0
        for b in blocks[part]:
            count = len(b.u0)
            check_limits(b.u0,limits)
            delta = _delta(output[offset:offset+count],residual_rms,b.context)
            check_limits(b.u0+delta,limits)
            offset += count
        return loss
    parameters = ii.initialize(cfg.input_width,cfg.hidden_width,seed=cfg.seed)
    initial = {k:v.copy() for k,v in parameters.items()}
    best = {k:v.copy() for k,v in parameters.items()}
    best_loss = evaluate(parameters,'validation')
    trace = [dict(epoch=0,train_loss=evaluate(parameters,'train_residual'),validation_loss=best_loss)]
    best_epoch,stale,m,v = 0,0,None,None
    for epoch in range(1,cfg.epochs+1):
        mask = active['train_residual']
        gradient = ii.loss_grad(parameters,features['train_residual'][mask],targets['train_residual'][mask])[1]
        parameters,m,v = ii.adam_step(parameters,gradient,m,v,step=epoch,learning_rate=cfg.learning_rate)
        train_loss,val_loss = evaluate(parameters,'train_residual'),evaluate(parameters,'validation')
        trace.append(dict(epoch=epoch,train_loss=train_loss,validation_loss=val_loss))
        if val_loss < best_loss-cfg.min_delta:
            best_loss,best_epoch,stale = val_loss,epoch,0
            best = {k:a.copy() for k,a in parameters.items()}
        else:
            stale += 1
        if stale >= cfg.patience:
            break
    if front.coefficients.tobytes()!=front_bytes:
        raise RuntimeError('Frozen GMP changed')
    rows = {part:{p.target.record_id:[int(b.sample_indices[0]),int(b.sample_indices[-1])+1]
        for p,b in zip(grouped[part],blocks[part])} for part in blocks}
    audit = dict(version='phase-residual-mlp-v1',phase_mode='on',teacher_kind='synthetic_teacher',
        target_linear_gain=pairs[0].target.target_linear_gain,
        split={part:list(split[part]) for part in ii.PARTITIONS},rows=rows,
        feature_statistics_partition='train_residual active rows ONLY',front_fit_partition='train_front',
        zero_features=zero_features,selected_epoch=best_epoch,epochs_executed=len(trace)-1,trace=trace,
        selection='earliest validation loss improvement > min_delta; epoch0 allowed; fixed patience',
        test_used_for_selection=False,gmp_frozen=True,raw_rescaling=False,
        phase_equivariance_guaranteed=False,
        front_coefficients_sha256=hashlib.sha256(front_bytes).hexdigest(),
        phase_rows={part:[dict(target_id=p.target.record_id,context=b.context.audit())
            for p,b in zip(grouped[part],blocks[part])] for part in blocks},
        selected_parameters_changed={k:bool(np.any(best[k]!=initial[k])) for k in ii.PARAMETERS},
        optimizer=dict(name='shared ii full-batch Adam',beta1=.9,beta2=.999,epsilon=1e-8,gradient_clipping=False))
    nn = ii.ResidualState(cfg,front,frozen_array(mean),frozen_array(rms),residual_rms,
        {k:frozen_array(a) for k,a in best.items()},limits,audit,perf_counter()-started)
    return PhaseResidualState(config,nn,_contract(config,front))


def apply(target,state,*,phase_mode=None,residual_enabled=True):
    """Teacher-free apply; phase_mode only asserts the already trained mode.

    Target IQRecord -> complex128 drive(valid_N,) and original sample_indices.
    raw GMP + restored residual exactly once; state carries output units/plane.
    입력 dtype/Hz/기준면/mode를 검사하며 target/state/파일/장비는 수정 안 함.
    """
    started = perf_counter()
    _validate(state,phase_mode)
    if not isinstance(residual_enabled,bool):
        raise ValueError('Boolean residual_enabled required')
    if not isinstance(target,IQRecord) or target.iq.dtype not in (np.dtype('complex64'),np.dtype('complex128')):
        raise ValueError('complex64/128 target IQRecord required')
    if state.config.phase_mode=='off':
        return ii.apply(target,state.nn,residual_enabled=residual_enabled)
    b = basis(target,state)
    output = _canonical(state.nn.parameters,b.features,b.context.active_mask) if residual_enabled else np.zeros((len(b.u0),2))
    delta = _delta(output,state.nn.residual_rms,b.context)
    try:
        with np.errstate(over='raise',invalid='raise'):
            iq = validate_iq(b.u0+delta)
    except FloatingPointError as exc:
        raise ValueError('Nonfinite phase residual drive') from exc
    check_limits(b.u0,state.nn.limits)
    safety = check_limits(iq,state.nn.limits)
    return ii.ResidualDrive(frozen_array(iq),b.u0,frozen_array(delta),b.sample_indices,target.record_id,
        state.nn.front.output_units,state.nn.front.output_reference_plane,target.provenance,safety,perf_counter()-started)


def save_state(state,path):
    """Non-pickle phase manifest + actual ii NN archive + actual GMP companion."""
    _validate(state)
    path = Path(path)
    if path.suffix != '.npz' or path.name.endswith(('.nn.npz','.front.npz')):
        raise ValueError('Use a distinct .npz phase archive name')
    path.parent.mkdir(parents=True,exist_ok=True)
    nn_path = path.with_suffix('.nn.npz')
    ii.save_state(state.nn,nn_path)
    metadata = dict(version=1,contract=state.manifest,
        nn_sha256=hashlib.sha256(nn_path.read_bytes()).hexdigest())
    with path.open('wb') as stream:
        np.savez_compressed(stream,manifest=np.asarray(json.dumps(metadata,allow_nan=False)))
    return path


def load_state(path,*,expected_phase_mode=None):
    path = Path(path)
    with np.load(path,allow_pickle=False) as archive:
        if archive.files != ['manifest']:
            raise ValueError('Unexpected phase archive arrays')
        metadata = json.loads(str(archive['manifest'].item()))
    if metadata['version']!=1:
        raise ValueError('Unsupported phase archive')
    nn_path = path.with_suffix('.nn.npz')
    if hashlib.sha256(nn_path.read_bytes()).hexdigest()!=metadata['nn_sha256']:
        raise ValueError('NN companion integrity mismatch')
    nn = ii.load_state(nn_path)
    raw = metadata['contract']['config'].copy()
    raw.pop('residual')  # authoritative checked ii config is stored with its arrays
    config = PhaseResidualConfig(residual=nn.config,**raw)
    state = PhaseResidualState(config,nn,metadata['contract'])
    _validate(state,expected_phase_mode)
    return state
