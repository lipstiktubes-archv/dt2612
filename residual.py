"""ii GMP -> trainable NN: frozen GMP plus one drive-domain residual addition.

Design assumption, not Model A's fixed-random joint LS network. Synthetic drive
teachers only; no PA outputs, ILC execution, equivariance guarantee or RF control.
"""
from dataclasses import asdict, dataclass, field
import hashlib
import json
import math
from pathlib import Path
from time import perf_counter
import numpy as np
from data_contract import IQRecord
from dpd_common import DigitalLimits, check_limits, integer, positive, validate_iq
from model_a import (ModelConfig, ModelState, ReferencePair, frozen_array,
                     fit as fit_gmp, basis as basis_gmp)
from model_a_storage import save_state as save_front, load_state as load_front


PARTITIONS = ('train_front', 'train_residual', 'validation', 'test')
PARAMETERS = ('w1', 'b1', 'w2', 'b2')


@dataclass(frozen=True)
class ResidualConfig:
    gmp: ModelConfig = field(default_factory=lambda: ModelConfig(hidden_nodes=(), feature_taps=1, output_taps=1))
    inputs: str = 'x_u0'
    history_taps: int = 2
    hidden_width: int = 8
    seed: int = 37
    optimizer: str = 'adam'
    epochs: int = 80
    learning_rate: float = .01
    patience: int = 12
    min_delta: float = 1e-8

    def __post_init__(self):
        if not isinstance(self.gmp,ModelConfig) or self.gmp.hidden_nodes:
            raise ValueError('ii requires a GMP-only front; Model A NN is not trainable here')
        if self.inputs not in ('x','x_u0') or self.optimizer != 'adam':
            raise ValueError('Explicit supported inputs and optimizer required')
        for name in ('history_taps','hidden_width','epochs','patience'):
            integer(getattr(self,name),name)
        integer(self.seed,'seed',0)
        positive(self.learning_rate,'learning_rate')
        if isinstance(self.min_delta,bool) or not math.isfinite(self.min_delta) or self.min_delta < 0:
            raise ValueError('min_delta must be finite and nonnegative')

    @property
    def memory_guard(self):
        front = self.gmp.memory_guard
        return max(self.history_taps-1,front + (self.history_taps-1 if self.inputs=='x_u0' else 0))

    @property
    def input_width(self):
        return self.history_taps*(4 if self.inputs=='x_u0' else 2)


def _finite_real(x,name):
    value = np.asarray(x)
    if np.iscomplexobj(value) or value.dtype.hasobject or not np.all(np.isfinite(value)):
        raise ValueError(f'Finite real {name} required')
    return np.asarray(value,dtype=np.float64)


def initialize(input_width, hidden_width, *, seed):
    for value in (input_width,hidden_width): integer(value,'network width')
    integer(seed,'seed',0)
    rng = np.random.default_rng(seed)
    return dict(w1=rng.normal(size=(input_width,hidden_width))/np.sqrt(input_width),
        b1=np.zeros(hidden_width),w2=np.zeros((hidden_width,2)),b2=np.zeros(2))


def _parameters(parameters, width):
    if set(parameters) != set(PARAMETERS): raise ValueError('Unexpected parameter set')
    p = {k:_finite_real(parameters[k],k) for k in PARAMETERS}
    if (p['w1'].ndim != 2 or p['w1'].shape[0] != width or p['w1'].shape[1] == 0
            or p['b1'].shape != (p['w1'].shape[1],) or p['w2'].shape != (p['w1'].shape[1],2)
            or p['b2'].shape != (2,)):
        raise ValueError('MLP shape mismatch')
    return p


def _forward(parameters, features):
    x = _finite_real(features,'features')
    if x.ndim != 2 or not x.shape[0]: raise ValueError('Nonempty feature matrix required')
    p = _parameters(parameters,x.shape[1])
    try:
        with np.errstate(over='raise',invalid='raise',divide='raise'):
            hidden = np.tanh(x@p['w1']+p['b1'])
            output = hidden@p['w2']+p['b2']
    except FloatingPointError as exc:
        raise ValueError('Nonfinite network arithmetic; no clipping') from exc
    return _finite_real(output,'output'),hidden


def loss_grad(parameters, features, labels):
    """Mean per-row sum of squared real/imag errors (complex MSE)."""
    x, y = _finite_real(features,'features'),_finite_real(labels,'labels')
    output, hidden = _forward(parameters,x)
    if y.shape != output.shape: raise ValueError('Two-channel residual labels required')
    try:
        with np.errstate(over='raise',invalid='raise',divide='raise'):
            error = output-y
            loss = float(np.mean(np.sum(error**2,axis=1)))
            dy = 2*error/len(error)
            dz = (dy@parameters['w2'].T)*(1-hidden**2)
            gradients = dict(w1=x.T@dz,b1=dz.sum(axis=0),w2=hidden.T@dy,b2=dy.sum(axis=0))
    except FloatingPointError as exc:
        raise ValueError('Nonfinite loss/backprop; no clipping') from exc
    if not math.isfinite(loss): raise ValueError('Nonfinite loss')
    return loss,{k:_finite_real(v,'gradient') for k,v in gradients.items()}


def adam_step(parameters, gradients, first_moment, second_moment, *, step, learning_rate):
    """Full-batch Adam; beta1=.9, beta2=.999, epsilon=1e-8; no clipping."""
    integer(step,'Adam step')
    positive(learning_rate,'learning_rate')
    if set(parameters) != set(PARAMETERS) or set(gradients) != set(parameters):
        raise ValueError('Adam parameter/gradient keys mismatch')
    if (first_moment is None) != (second_moment is None): raise ValueError('Both Adam moments required')
    if first_moment is not None and (set(first_moment) != set(parameters) or set(second_moment) != set(parameters)):
        raise ValueError('Adam moment keys mismatch')
    out,m,v = {},{},{}
    try:
        with np.errstate(over='raise',invalid='raise',divide='raise'):
            for k in PARAMETERS:
                p,g = _finite_real(parameters[k],k),_finite_real(gradients[k],'gradient')
                mm = np.zeros_like(p) if first_moment is None else _finite_real(first_moment[k],'first moment')
                vv = np.zeros_like(p) if second_moment is None else _finite_real(second_moment[k],'second moment')
                if p.shape != g.shape or p.shape != mm.shape or p.shape != vv.shape or np.any(vv<0):
                    raise ValueError('Adam gradient/moment shape or variance invalid')
                m[k],v[k] = .9*mm+.1*g,.999*vv+.001*g*g
                out[k] = p-learning_rate*(m[k]/(1-.9**step))/(np.sqrt(v[k]/(1-.999**step))+1e-8)
    except FloatingPointError as exc:
        raise ValueError('Nonfinite Adam update; no clipping') from exc
    return ({k:_finite_real(a,'updated parameter') for k,a in out.items()},m,v)


def _owners(pairs,split):
    if not pairs or split.get('status') != 'partitioned_not_scored':
        raise ValueError('Frozen explicit four-way grouped split required')
    owners, groups = {},{}
    for part in PARTITIONS:
        if not split.get(part): raise ValueError('All four partitions must be nonempty')
        for record_id in split[part]:
            if record_id in owners: raise ValueError('Partition overlap')
            owners[record_id] = part
    records = [r for p in pairs for r in (p.target,p.reference_drive)]
    ids = [r.record_id for r in records]
    if len(set(ids)) != len(ids) or set(owners) != set(ids):
        raise ValueError('Unique IDs and exact split coverage required')
    first = pairs[0]
    for p in pairs:
        if p.teacher_kind != 'synthetic_teacher' or p.target.provenance != 'mock':
            raise ValueError('Only synthetic drive teacher supported; no ILC/PA substitution')
        if owners[p.target.record_id] != owners[p.reference_drive.record_id]:
            raise ValueError('Pair crosses partitions')
        if len(p.target.iq) != len(p.reference_drive.iq): raise ValueError('Pair lengths differ')
        for r in (p.target,p.reference_drive):
            validate_iq(r.iq)  # Defend against buffers mutated after IQRecord construction.
            for kind,key in (('waveform',r.waveform_id),('capture',r.capture_group_id),('trajectory',r.ilc_trajectory_id)):
                if key is None: continue
                if (kind,key) in groups and groups[kind,key] != owners[r.record_id]:
                    raise ValueError('Waveform/capture/ILC trajectory leakage across four partitions')
                groups[kind,key] = owners[r.record_id]
        for role, record, reference in (('input',p.target,first.target),('teacher',p.reference_drive,first.reference_drive)):
            for key in ('sample_rate_hz','units','reference_plane','alignment_rule_id','alignment_basis',
                        'provenance','target_linear_gain'):
                if getattr(record,key) != getattr(reference,key): raise ValueError(f'{role} contract mismatch: {key}')
    return owners


@dataclass(frozen=True)
class ResidualBasis:
    features: np.ndarray
    u0: np.ndarray
    sample_indices: np.ndarray
    front_matrix: np.ndarray


def _raw_basis(target,front,config,teacher=None):
    if not isinstance(target,IQRecord) or target.role != 'target': raise ValueError('Target IQRecord required')
    validate_iq(target.iq)
    try:
        b = basis_gmp(target,front)
    except FloatingPointError as exc:
        raise ValueError('Nonfinite reused GMP basis; no clipping') from exc
    start,stop = target.valid_start+config.memory_guard,target.valid_stop
    if teacher is not None:
        start,stop = max(start,teacher.valid_start),min(stop,teacher.valid_stop)
    if start >= stop: raise ValueError('No common rows after memory/valid exclusion')
    rows = np.arange(start,stop)
    index = rows-int(b.sample_indices[0])
    try:
        with np.errstate(over='raise',invalid='raise',divide='raise'):
            u0_all = b.matrix@front.coefficients
            streams = [target.iq[rows-k] for k in range(config.history_taps)]
            if config.inputs == 'x_u0':
                streams += [u0_all[index-k] for k in range(config.history_taps)]
            features = np.column_stack([component for stream in streams for component in (stream.real,stream.imag)])
    except FloatingPointError as exc:
        raise ValueError('Nonfinite GMP/features') from exc
    return ResidualBasis(frozen_array(_finite_real(features,'raw features')),
        frozen_array(validate_iq(u0_all[index])),frozen_array(rows),frozen_array(b.matrix[index]))


@dataclass(frozen=True)
class ResidualState:
    config: ResidualConfig
    front: ModelState
    feature_mean: np.ndarray
    feature_rms: np.ndarray
    residual_rms: float
    parameters: dict
    limits: DigitalLimits
    audit: dict
    fit_seconds: float


def basis(target,state):
    if not isinstance(state,ResidualState): raise ValueError('Fitted residual state required')
    if not isinstance(target,IQRecord) or target.target_linear_gain != state.audit['target_linear_gain']:
        raise ValueError('Target gain contract mismatch')
    b = _raw_basis(target,state.front,state.config)
    try:
        with np.errstate(over='raise',invalid='raise',divide='raise'):
            features = (b.features-state.feature_mean)/state.feature_rms
    except FloatingPointError as exc:
        raise ValueError('Nonfinite normalized features') from exc
    return ResidualBasis(frozen_array(_finite_real(features,'normalized features')),b.u0,b.sample_indices,b.front_matrix)


def fit(pairs,config,*,split,limits):
    started = perf_counter()
    pairs = tuple(pairs)
    if not isinstance(config,ResidualConfig) or not all(isinstance(p,ReferencePair) for p in pairs):
        raise ValueError('ReferencePair dataset and ResidualConfig required')
    if not isinstance(limits,DigitalLimits): raise ValueError('Explicit common digital limits required')
    limits.validate()
    owners = _owners(pairs,split)
    grouped = {part:sorted((p for p in pairs if owners[p.target.record_id]==part),key=lambda p:p.target.record_id) for part in PARTITIONS}
    # Model A's unchanged GMP-only path, with ONLY front IDs mapped to its train.
    front_split = dict(status='partitioned_not_scored',train=split['train_front'],
        validation=split['train_residual']+split['validation'],test=split['test'])
    try:
        front = fit_gmp(pairs,config.gmp,split=front_split)
    except FloatingPointError as exc:
        raise ValueError('Nonfinite reused GMP training; no clipping') from exc
    front_bytes = front.coefficients.tobytes()
    blocks = {part:[_raw_basis(p.target,front,config,p.reference_drive) for p in grouped[part]]
              for part in ('train_residual','validation')}
    train_x = np.vstack([b.features for b in blocks['train_residual']])
    try:
        with np.errstate(over='raise',invalid='raise',divide='raise'):
            mean = np.mean(train_x,axis=0)
            rms = np.sqrt(np.mean((train_x-mean)**2,axis=0))
            zero_features = np.flatnonzero(rms==0).tolist()
            rms = np.where(rms>0,rms,1)
            labels = {part:np.concatenate([p.reference_drive.iq[b.sample_indices]-b.u0
                for p,b in zip(grouped[part],blocks[part])]) for part in blocks}
            residual_rms = float(np.sqrt(np.mean(abs(labels['train_residual'])**2)))
            if residual_rms==0: residual_rms=1.0
            features = {part:(np.vstack([b.features for b in blocks[part]])-mean)/rms for part in blocks}
            targets = {part:np.column_stack((y.real,y.imag))/residual_rms for part,y in labels.items()}
    except FloatingPointError as exc:
        raise ValueError('Nonfinite fit-only normalization/labels') from exc
    for a in (mean,rms,*features.values(),*targets.values()): _finite_real(a,'training statistic')
    positive(residual_rms,'residual_rms')
    # Safety policy is shared for teacher, frozen front, and every NN candidate.
    for part in ('train_front','train_residual','validation'):
        for p in grouped[part]: check_limits(p.reference_drive.iq[p.reference_drive.valid_start:p.reference_drive.valid_stop],limits)
    def evaluate(parameters,part):
        loss,_ = loss_grad(parameters,features[part],targets[part])
        output,_ = _forward(parameters,features[part])
        offset = 0
        for b in blocks[part]:
            count = len(b.u0)
            check_limits(b.u0,limits)
            delta = residual_rms*(output[offset:offset+count,0]+1j*output[offset:offset+count,1])
            check_limits(b.u0+delta,limits)
            offset += count
        return loss
    parameters = initialize(config.input_width,config.hidden_width,seed=config.seed)
    initial = {k:v.copy() for k,v in parameters.items()}
    best = {k:v.copy() for k,v in parameters.items()}
    best_loss = evaluate(parameters,'validation')
    trace = [dict(epoch=0,train_loss=evaluate(parameters,'train_residual'),validation_loss=best_loss)]
    best_epoch,stale,m,v = 0,0,None,None
    for epoch in range(1,config.epochs+1):
        _,gradient = loss_grad(parameters,features['train_residual'],targets['train_residual'])
        parameters,m,v = adam_step(parameters,gradient,m,v,step=epoch,learning_rate=config.learning_rate)
        train_loss,val_loss = evaluate(parameters,'train_residual'),evaluate(parameters,'validation')
        trace.append(dict(epoch=epoch,train_loss=train_loss,validation_loss=val_loss))
        if val_loss < best_loss-config.min_delta:
            best_loss,best_epoch,stale = val_loss,epoch,0
            best = {k:a.copy() for k,a in parameters.items()}
        else:
            stale += 1
        if stale >= config.patience: break
    if front.coefficients.tobytes() != front_bytes: raise RuntimeError('Frozen GMP changed')
    row_audit = {part:{p.target.record_id:[int(b.sample_indices[0]),int(b.sample_indices[-1])+1]
        for p,b in zip(grouped[part],blocks[part])} for part in blocks}
    row_audit['train_front'] = {p.target.record_id:[max(p.target.valid_start+config.gmp.memory_guard,p.reference_drive.valid_start),
        min(p.target.valid_stop,p.reference_drive.valid_stop)] for p in grouped['train_front']}
    audit = dict(version='gmp-drive-residual-mlp-v1',teacher_kind='synthetic_teacher',
        target_linear_gain=pairs[0].target.target_linear_gain,
        teacher_claim='drive reference reproduction ONLY; not PA/ILC performance',
        split={part:list(split[part]) for part in PARTITIONS}, rows=row_audit,
        feature_order='x taps then optional u0 taps; each real then imag; current to past',
        feature_statistics_partition='train_residual',front_fit_partition='train_front',
        residual_target='t[n]-frozen_u0[n]',zero_features=zero_features,
        selection='earliest validation loss improvement > min_delta; epoch0 allowed; patience fixed',
        selected_epoch=best_epoch,epochs_executed=len(trace)-1,trace=trace,
        test_used_for_selection=False,gmp_frozen=True,
        front_coefficients_sha256=hashlib.sha256(front_bytes).hexdigest(),
        optimizer=dict(name='full-batch Adam',beta1=.9,beta2=.999,epsilon=1e-8,gradient_clipping=False),
        selected_parameters_changed={k:bool(np.any(best[k]!=initial[k])) for k in PARAMETERS},
        raw_rescaling=False,phase_equivariance_guaranteed=False)
    return ResidualState(config,front,frozen_array(mean),frozen_array(rms),residual_rms,
        {k:frozen_array(a) for k,a in best.items()},limits,audit,perf_counter()-started)


@dataclass(frozen=True)
class ResidualDrive:
    iq: np.ndarray
    u0: np.ndarray
    delta: np.ndarray
    sample_indices: np.ndarray
    input_target_id: str
    units: str
    reference_plane: str
    provenance: str
    safety: dict
    apply_seconds: float


def apply(target,state,*,residual_enabled=True):
    """Inference accepts target+state ONLY, and adds one delta (no feedback)."""
    started = perf_counter()
    if not isinstance(residual_enabled,bool): raise ValueError('Explicit boolean residual switch required')
    b = basis(target,state)
    output = _forward(state.parameters,b.features)[0] if residual_enabled else np.zeros((len(b.u0),2))
    try:
        with np.errstate(over='raise',invalid='raise',divide='raise'):
            delta = state.residual_rms*(output[:,0]+1j*output[:,1])
            iq = validate_iq(b.u0+delta)
    except FloatingPointError as exc:
        raise ValueError('Nonfinite residual drive') from exc
    safety = check_limits(iq,state.limits)
    return ResidualDrive(frozen_array(iq),b.u0,frozen_array(delta),b.sample_indices,target.record_id,
        state.front.output_units,state.front.output_reference_plane,target.provenance,safety,perf_counter()-started)


def save_state(state,path):
    """Non-pickle NPZ + GMP-only .front.npz companion; both actual arrays stored."""
    if not isinstance(state,ResidualState): raise ValueError('ResidualState required')
    path = Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    front_path = path.with_suffix('.front.npz')
    if path == front_path: raise ValueError('Residual archive cannot use reserved .front.npz suffix')
    save_front(state.front,front_path)
    arrays = dict(feature_mean=state.feature_mean,feature_rms=state.feature_rms,**state.parameters)
    metadata = dict(version=1,config=asdict(state.config),limits=asdict(state.limits),audit=state.audit,
        residual_rms=state.residual_rms,fit_seconds=state.fit_seconds,
        front_sha256=hashlib.sha256(front_path.read_bytes()).hexdigest(),
        array_sha256={k:_digest(a) for k,a in arrays.items()})
    with path.open('wb') as stream:
        np.savez_compressed(stream,manifest=np.asarray(json.dumps(metadata,allow_nan=False)),**arrays)
    return path


def _digest(a):
    return hashlib.sha256(json.dumps([a.dtype.str,list(a.shape)]).encode()+a.tobytes()).hexdigest()


def load_state(path):
    path = Path(path)
    with np.load(path,allow_pickle=False) as archive:
        metadata = json.loads(str(archive['manifest'].item()))
        if metadata['version'] != 1: raise ValueError('Unsupported residual archive')
        if set(archive.files) != {'manifest','feature_mean','feature_rms',*PARAMETERS}:
            raise ValueError('Unexpected residual archive array set')
        arrays = {k:frozen_array(archive[k]) for k in archive.files if k!='manifest'}
    if set(metadata['array_sha256']) != set(arrays): raise ValueError('Archive integrity keys mismatch')
    for k,a in arrays.items():
        if a.dtype != np.dtype('float64') or _digest(a) != metadata['array_sha256'][k]:
            raise ValueError('Array dtype/integrity mismatch')
        _finite_real(a,'saved state')
    raw_config = metadata['config']
    for key in ('gmp_powers','cross_lags','hidden_nodes'): raw_config['gmp'][key] = tuple(raw_config['gmp'][key])
    raw_config['gmp'] = ModelConfig(**raw_config['gmp'])
    config = ResidualConfig(**raw_config)
    front_path = path.with_suffix('.front.npz')
    if hashlib.sha256(front_path.read_bytes()).hexdigest() != metadata['front_sha256']:
        raise ValueError('Front archive integrity mismatch')
    front = load_front(front_path)
    if front.config != config.gmp: raise ValueError('Front configuration mismatch')
    if arrays['feature_mean'].shape != (config.input_width,) or arrays['feature_rms'].shape != (config.input_width,) or np.any(arrays['feature_rms']<=0):
        raise ValueError('Invalid normalization shape/range')
    parameters = {k:arrays[k] for k in PARAMETERS}
    _parameters(parameters,config.input_width)
    if parameters['w1'].shape[1] != config.hidden_width: raise ValueError('Saved hidden width mismatch')
    positive(metadata['residual_rms'],'residual_rms')
    limits = DigitalLimits(**metadata['limits'])
    limits.validate()
    if not math.isfinite(metadata['fit_seconds']) or metadata['fit_seconds']<0: raise ValueError('Invalid saved timing')
    return ResidualState(config,front,arrays['feature_mean'],arrays['feature_rms'],metadata['residual_rms'],
        parameters,limits,metadata['audit'],metadata['fit_seconds'])
