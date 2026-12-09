"""Model A: causal GMP + fixed envelope-feature ELM, one joint complex LS/Ridge.

Design assumptions, NOT a reconstruction of nb_warp_hgmp or a complete DPD system.
"""
from dataclasses import dataclass
from time import perf_counter
import math
import numpy as np
from data_contract import IQRecord
from dpd_common import integer, positive, validate_iq


def frozen_array(x):
    a = np.array(x, copy=True)
    a.flags.writeable = False
    return a


@dataclass(frozen=True)
class ModelConfig:
    gmp_memory: int = 3
    gmp_powers: tuple[int, ...] = (0, 2, 4)
    cross_lags: tuple[int, ...] = (1,)
    feature_taps: int = 3
    envelope_power: int = 2
    bias_distribution: str = 'uniform_minus1_plus1'
    hidden_nodes: tuple[int, ...] = (8,)
    output_taps: int = 3
    activation: str = 'tanh'
    seed: int = 0
    ridge: float = 1e-6
    rcond: float = 1e-12
    duplicate_tolerance: float = 1e-12

    def __post_init__(self):
        for name in ('gmp_memory', 'feature_taps', 'output_taps'):
            integer(getattr(self, name), name)
        integer(self.seed, 'seed', 0)
        if self.envelope_power not in (1, 2) or isinstance(self.envelope_power, bool):
            raise ValueError('Envelope feature power must be explicitly 1 or 2')
        if self.bias_distribution not in ('uniform_minus1_plus1', 'normal'):
            raise ValueError('Explicit supported fixed bias distribution required')
        if not isinstance(self.gmp_powers, tuple) or not self.gmp_powers:
            raise ValueError('Explicit nonempty tuple of envelope powers required')
        for p in self.gmp_powers: integer(p, 'envelope power', 0)
        if not isinstance(self.cross_lags, tuple): raise ValueError('cross_lags must be a tuple')
        for lag in self.cross_lags: integer(lag, 'causal cross lag')
        if not isinstance(self.hidden_nodes, tuple) or len(self.hidden_nodes) > 2:
            raise ValueError('Zero (GMP-only), one or two hidden layers supported')
        for n in self.hidden_nodes: integer(n, 'hidden nodes')
        if self.activation not in ('tanh', 'relu', 'rbf_projection'):
            raise ValueError('Unsupported explicit activation')
        if isinstance(self.ridge, bool) or not math.isfinite(self.ridge) or self.ridge < 0:
            raise ValueError('ridge must be finite and nonnegative')
        positive(self.rcond, 'rcond')
        positive(self.duplicate_tolerance, 'duplicate_tolerance')
        if self.rcond >= 1 or self.duplicate_tolerance >= 1:
            raise ValueError('Numerical tolerances must be below one')

    @property
    def memory_guard(self):
        gmp = self.gmp_memory - 1 + (max(self.cross_lags, default=0) if any(self.gmp_powers) else 0)
        neural = max(self.feature_taps - 1, self.output_taps - 1) if self.hidden_nodes else 0
        return max(gmp, neural)


@dataclass(frozen=True)
class ReferencePair:
    target: IQRecord
    reference_drive: IQRecord
    teacher_kind: str

    def __post_init__(self):
        if not isinstance(self.target, IQRecord) or not isinstance(self.reference_drive, IQRecord):
            raise ValueError('IQRecords required')
        if self.target.role != 'target' or self.reference_drive.role != 'drive' or self.target.record_id == self.reference_drive.record_id:
            raise ValueError('Distinct target and reference drive required; no PA-output teacher substitution')
        for name in ('waveform_id', 'capture_group_id', 'operating_point_id', 'sample_rate_hz',
                     'provenance', 'ilc_trajectory_id', 'alignment_rule_id', 'alignment_basis'):
            if getattr(self.target, name) != getattr(self.reference_drive, name):
                raise ValueError(f'Target/reference context mismatch: {name}')
        if self.teacher_kind not in ('synthetic_teacher', 'recorded_ilc_drive', 'recorded_reference_drive'):
            raise ValueError('Explicit teacher origin required')
        expected = 'mock' if self.teacher_kind == 'synthetic_teacher' else 'measured'
        if self.reference_drive.provenance != expected:
            raise ValueError('Teacher kind/provenance mismatch')
        if self.teacher_kind == 'recorded_ilc_drive' and self.target.ilc_trajectory_id is None:
            raise ValueError('Recorded ILC requires whole-trajectory identity')
        if max(self.target.valid_start, self.reference_drive.valid_start) >= min(self.target.valid_stop, self.reference_drive.valid_stop):
            raise ValueError('No common valid interval')


def _dataset_split(pairs, split):
    if not pairs or split.get('status') != 'partitioned_not_scored':
        raise ValueError('Nonempty dataset and frozen group split required')
    records = [r for pair in pairs for r in (pair.target, pair.reference_drive)]
    ids = [r.record_id for r in records]
    if len(set(ids)) != len(ids): raise ValueError('Dataset record IDs must be unique')
    owners = {}
    for name in ('train', 'validation', 'test'):
        if not split.get(name): raise ValueError('All three partitions must be nonempty')
        for record_id in split[name]:
            if record_id in owners: raise ValueError('Partition overlap')
            owners[record_id] = name
    if set(owners) != set(ids): raise ValueError('Split must cover exactly this dataset')
    groups = {}
    for record in records:
        keys = [('waveform', record.waveform_id), ('capture', record.capture_group_id)]
        if record.ilc_trajectory_id is not None: keys.append(('trajectory', record.ilc_trajectory_id))
        for key in keys:
            if key in groups and groups[key] != owners[record.record_id]:
                raise ValueError('Waveform/capture/ILC trajectory leakage across partitions')
            groups[key] = owners[record.record_id]
    for pair in pairs:
        if owners[pair.target.record_id] != owners[pair.reference_drive.record_id]:
            raise ValueError('A target/reference pair crosses partitions')
    return owners


def _rows(record, config, reference=None):
    start = record.valid_start + config.memory_guard
    stop = record.valid_stop
    if reference is not None:
        start = max(start, reference.valid_start)
        stop = min(stop, reference.valid_stop)
    if start >= stop: raise ValueError('No samples after causal memory/valid-interval exclusion')
    return np.arange(start, stop)


def _envelope(x, rows, taps, power):
    return np.column_stack([np.abs(x[rows-k])**power for k in range(taps)])


def _hidden_parameters(config):
    rng = np.random.default_rng(config.seed)
    weights, biases = [], []
    width = config.feature_taps
    for nodes in config.hidden_nodes:
        weights.append(frozen_array(rng.normal(size=(width, nodes)) / np.sqrt(width)))
        biases.append(frozen_array(rng.uniform(-1, 1, size=nodes) if config.bias_distribution == 'uniform_minus1_plus1' else rng.normal(size=nodes)))
        width = nodes
    return tuple(weights), tuple(biases)


def _hidden_layers(x, rows, config, feature_rms, weights, biases):
    h = _envelope(x, rows, config.feature_taps, config.envelope_power) / feature_rms
    layers = []
    for w, b in zip(weights, biases, strict=True):
        z = h @ w + b
        h = np.tanh(z) if config.activation == 'tanh' else (np.maximum(z, 0) if config.activation == 'relu' else np.exp(-z*z))
        layers.append(h)
    return tuple(layers)


def _raw_basis(x, rows, config, feature_rms, weights, biases):
    columns, labels = [], []
    with np.errstate(over='raise', invalid='raise', divide='raise'):
        for m in range(config.gmp_memory):
            for p in config.gmp_powers:
                columns.append(x[rows-m] * np.abs(x[rows-m])**p)
                labels.append(('gmp_aligned', m, p))
            for lag in config.cross_lags:
                for p in config.gmp_powers:
                    if p:
                        columns.append(x[rows-m] * np.abs(x[rows-m-lag])**p)
                        labels.append(('gmp_lagging', m, lag, p))
        if config.hidden_nodes:
            h = _hidden_layers(x, rows, config, feature_rms, weights, biases)[-1]
            for tap in range(config.output_taps):
                for node in range(config.hidden_nodes[-1]):
                    columns.append(x[rows-tap] * h[:, node])
                    labels.append(('elm_envelope_times_iq', tap, node))
        matrix = np.column_stack(columns)
    if not np.all(np.isfinite(matrix)): raise ValueError('Nonfinite basis; no clipping or RF scaling')
    return matrix, tuple(labels)


def _svd_info(matrix, rcond):
    singular = np.linalg.svd(matrix, compute_uv=False)
    threshold = float(singular[0] * rcond) if singular.size else 0.0
    rank = int(np.sum(singular > threshold))
    # Column identification, including the underdetermined case, matters here.
    condition = float(singular[0] / singular[-1]) if rank == matrix.shape[1] and singular[-1] > 0 else math.inf
    gram_condition = condition**2 if math.isfinite(condition) and condition < np.sqrt(np.finfo(float).max) else math.inf
    return dict(numerical_rank=rank, columns=matrix.shape[1], singular_values=singular.tolist(),
                rank_threshold=threshold, design_condition=condition, gram_condition=gram_condition)


def solve_joint(matrix, teacher, *, ridge, rcond=1e-12, duplicate_tolerance=1e-12):
    """One joint lstsq on [A/sqrt(N); sqrt(lambda)I]. No explicit inverse.

    RMS-scaled columns Z_j=Phi_j/s_j; objective ||Zc-d||²/N + lambda||c||².
    In physical/raw coefficients w_j=c_j/s_j the penalty is lambda||S w||².
    Zero/proportional duplicates are excluded, retaining first column ownership.
    """
    a = np.asarray(matrix, dtype=complex)
    d = validate_iq(teacher)
    if a.ndim != 2 or not a.shape[0] or not a.shape[1] or len(d) != a.shape[0] or not np.all(np.isfinite(a)):
        raise ValueError('Finite nonempty joint matrix and corresponding complex teacher required')
    if isinstance(ridge, bool) or not math.isfinite(ridge) or ridge < 0: raise ValueError('Invalid ridge')
    for value in (rcond, duplicate_tolerance):
        positive(value, 'numerical tolerance')
        if value >= 1: raise ValueError('Numerical tolerance must be below one')
    try:
        with np.errstate(over='raise', invalid='raise', divide='raise'):
            scales = np.sqrt(np.mean(np.abs(a)**2, axis=0))
            zero = np.flatnonzero(scales == 0)
            safe = np.where(scales > 0, scales, 1)
            normalized = a / safe
    except FloatingPointError as exc:
        raise ValueError('Joint basis numerical range exceeded') from exc
    active, duplicates = [], []
    for j in range(a.shape[1]):
        if scales[j] == 0: continue
        for k in active:
            phase = np.vdot(normalized[:, k], normalized[:, j]) / len(a)
            if np.linalg.norm(normalized[:, j] - phase*normalized[:, k]) / np.sqrt(len(a)) <= duplicate_tolerance:
                duplicates.append({'column': j, 'retained_column': k, 'normalized_ratio': complex(phase)})
                break
        else:
            active.append(j)
    if not active: raise ValueError('All basis columns have zero energy')
    z = normalized[:, active]
    scale_n = np.sqrt(len(a))
    aa, dd = z / scale_n, d / scale_n
    if ridge:
        aa = np.vstack((aa, np.sqrt(ridge)*np.eye(len(active))))
        dd = np.concatenate((dd, np.zeros(len(active), dtype=complex)))
    coeff, _, solver_rank, solver_singular = np.linalg.lstsq(aa, dd, rcond=rcond)
    if not np.all(np.isfinite(coeff)): raise ValueError('Nonfinite joint coefficient solution')
    raw_coeff = np.zeros(a.shape[1], dtype=complex)
    raw_coeff[active] = coeff / safe[active]
    diagnostics = dict(rows=len(a), raw=_svd_info(a,rcond), scaled_full=_svd_info(normalized,rcond),
        scaled_retained=_svd_info(z,rcond), solver_rank=int(solver_rank),
        solver_singular_values=solver_singular.tolist(), zero_columns=zero.tolist(),
        proportional_duplicates=duplicates, active_columns=active,
        ridge=ridge, rcond=rcond, duplicate_tolerance=duplicate_tolerance,
        objective='mean_squared_error + ridge*norm(scaled_coefficients)^2',
        joint_solver='numpy.linalg.lstsq on one augmented complex system',
        coefficient_identifiability='nonunique in original full basis' if _svd_info(a,rcond)['numerical_rank'] < a.shape[1] else 'full column rank')
    return frozen_array(raw_coeff), frozen_array(safe), tuple(active), diagnostics


@dataclass(frozen=True)
class ModelState:
    config: ModelConfig
    feature_rms: np.ndarray
    weights: tuple
    biases: tuple
    column_rms: np.ndarray
    active_columns: tuple
    coefficients: np.ndarray  # raw basis coefficients, original reference-drive units
    labels: tuple
    training_record_ids: tuple
    input_contract: tuple
    output_units: str
    output_reference_plane: str
    teacher_kind: str
    diagnostics: dict
    fit_seconds: float


def _input_contract(record):
    return (record.sample_rate_hz, record.units, record.reference_plane,
            record.alignment_rule_id, record.alignment_basis, record.provenance)


def fit(pairs, config, *, split):
    """ReferencePair dataset -> frozen ModelState, train-only joint complex Ridge.

    target/teacher are complex IQ(N,) with explicit Hz/units/reference planes.
    config controls causal GMP memory/powers and fixed envelope ELM seed/taps.
    기저 RMS/hidden 파라미터/계수는 train만 사용; test 기반 조정은 없습니다.
    Output coefficients retain teacher-drive units, not PA-error/RF units.
    Inspect state.labels, feature_rms, coefficients and diagnostics; no file I/O.
    """
    started = perf_counter()
    pairs = tuple(pairs)
    if not all(isinstance(p, ReferencePair) for p in pairs) or not isinstance(config, ModelConfig):
        raise ValueError('ReferencePair dataset and ModelConfig required')
    owners = _dataset_split(pairs, split)
    train = sorted((p for p in pairs if owners[p.target.record_id] == 'train'), key=lambda p:p.target.record_id)
    first = train[0]
    if any(_input_contract(p.target) != _input_contract(first.target) or p.teacher_kind != first.teacher_kind
           or (p.reference_drive.units, p.reference_drive.reference_plane) != (first.reference_drive.units, first.reference_drive.reference_plane) for p in train):
        raise ValueError('Training records require consistent input/output units, rules and teacher kind')
    rows = [_rows(p.target, config, p.reference_drive) for p in train]
    if config.hidden_nodes:
        features = np.vstack([_envelope(p.target.iq,r,config.feature_taps,config.envelope_power) for p,r in zip(train,rows)])
        with np.errstate(over='raise', invalid='raise'):
            feature_rms = np.sqrt(np.mean(features**2,axis=0))
    else:
        feature_rms = np.ones(config.feature_taps)  # No unused negative envelope taps in GMP-only mode.
    zero_features = np.flatnonzero(feature_rms == 0).tolist()
    # Canonical persisted state: widen the native training statistic, not the IQ.
    feature_rms = frozen_array(np.asarray(np.where(feature_rms > 0, feature_rms, 1), dtype=np.float64))
    weights, biases = _hidden_parameters(config)
    blocks = [_raw_basis(p.target.iq,r,config,feature_rms,weights,biases) for p,r in zip(train,rows)]
    matrix = np.vstack([b[0] for b in blocks])
    teacher = np.concatenate([p.reference_drive.iq[r] for p,r in zip(train,rows)])
    coeff, column_rms, active, diagnostics = solve_joint(matrix,teacher,ridge=config.ridge,
        rcond=config.rcond,duplicate_tolerance=config.duplicate_tolerance)
    diagnostics.update(zero_envelope_features=zero_features,
        gmp_columns=sum(label[0].startswith('gmp') for label in blocks[0][1]),
        neural_columns=sum(label[0].startswith('elm') for label in blocks[0][1]),
        training_only_normalization=True, teacher_kind=first.teacher_kind)
    return ModelState(config, feature_rms, weights,biases,column_rms,active,coeff,blocks[0][1],
        tuple(r.record_id for p in train for r in (p.target,p.reference_drive)),
        _input_contract(first.target),first.reference_drive.units,first.reference_drive.reference_plane,
        first.teacher_kind,diagnostics,perf_counter()-started)


@dataclass(frozen=True)
class BasisResult:
    matrix: np.ndarray
    sample_indices: np.ndarray
    labels: tuple


def basis(target, state):
    """Target IQRecord + frozen state -> complex matrix(rows, columns) and raw indices.

    기저 순서/단위/Hz/기준면을 state와 검사하고 history 밖은 제외합니다.
    No refit/normalization update, padding or circular history; target is unchanged.
    """
    if not isinstance(target, IQRecord) or target.role != 'target' or not isinstance(state, ModelState):
        raise ValueError('Target IQRecord and fitted ModelState required')
    if _input_contract(target) != state.input_contract:
        raise ValueError('Input units/rate/reference/alignment/provenance differ from fitted contract')
    rows = _rows(target,state.config)
    matrix, labels = _raw_basis(target.iq,rows,state.config,state.feature_rms,state.weights,state.biases)
    if labels != state.labels: raise ValueError('Basis order differs from fitted state')
    return BasisResult(frozen_array(matrix),frozen_array(rows),labels)


@dataclass(frozen=True)
class AppliedDrive:
    iq: np.ndarray
    sample_indices: np.ndarray
    input_target_id: str
    units: str
    reference_plane: str
    provenance: str
    apply_seconds: float
    papr_db: float | None


def apply(target, state):
    """Teacher-free basis @ coefficients -> AppliedDrive(valid_N,) with original indices.

    출력 단위/기준면은 state.output_units/output_reference_plane입니다.
    No PA capture, clipping, implicit SG transfer or persistent state update.
    """
    started = perf_counter()
    b = basis(target,state)
    y = b.matrix @ state.coefficients
    validate_iq(y)
    power = np.abs(y)**2
    mean = float(np.mean(power))
    papr = None if mean == 0 else 10*math.log10(float(np.max(power))/mean)
    return AppliedDrive(frozen_array(y),b.sample_indices,target.record_id,state.output_units,
        state.output_reference_plane,target.provenance,perf_counter()-started,papr)


def reference_nmse(prediction, pair):
    """Drive-reference reproduction ONLY; never PA-output NMSE or ACLR."""
    if not isinstance(prediction, AppliedDrive) or not isinstance(pair, ReferencePair):
        raise ValueError('AppliedDrive and corresponding ReferencePair required')
    r = pair.reference_drive
    if prediction.input_target_id != pair.target.record_id or prediction.provenance != r.provenance or (prediction.units,prediction.reference_plane) != (r.units,r.reference_plane):
        raise ValueError('Reference reproduction correspondence/unit/source mismatch')
    indices = prediction.sample_indices
    if indices[0] < r.valid_start or indices[-1] >= r.valid_stop:
        raise ValueError('Prediction exceeds reference valid interval; no silent cropping')
    teacher = r.iq[indices]
    energy = float(np.sum(np.abs(teacher)**2))
    error = float(np.sum(np.abs(prediction.iq-teacher)**2))
    return dict(metric='drive_reference_reproduction_not_PA_output', provenance=r.provenance,
        teacher_kind=pair.teacher_kind, reference_drive_id=r.record_id,
        target_record_id=pair.target.record_id, sample_count=len(indices),
        valid_interval=(int(indices[0]),int(indices[-1])+1),
        status='unevaluated' if energy == 0 else 'evaluated',
        nmse_db=None if energy == 0 else (-math.inf if error == 0 else 10*math.log10(error/energy)),
        papr_db=prediction.papr_db, apply_seconds=prediction.apply_seconds)
