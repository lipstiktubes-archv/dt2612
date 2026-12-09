"""Independent row-wise complex phase frame; not RF/time/CFO alignment.

History columns are current sample first, then causal past. Only the input
history selects the frame, never u0 or label. Raw IQRecord objects are not edited.
No model integration or amplitude normalization is performed here.
"""
from dataclasses import asdict, dataclass
import math

import numpy as np

from data_contract import IQRecord


@dataclass(frozen=True)
class PhaseNormalizeConfig:
    enabled: bool = False
    amplitude_units: str = 'digital_arbitrary'
    zero_threshold: float = 0.0
    zero_response_assumed: bool = False

    def __post_init__(self):
        if not isinstance(self.enabled, bool):
            raise ValueError('enabled must be boolean')
        if not isinstance(self.amplitude_units, str) or not self.amplitude_units.strip():
            raise ValueError('Explicit amplitude units required')
        if not isinstance(self.zero_response_assumed, bool):
            raise ValueError('zero_response_assumed must be boolean')
        for name in ('zero_threshold',):
            value = getattr(self, name)
            if isinstance(value, (bool, np.bool_)) or not isinstance(value, (int, float, np.integer, np.floating)):
                raise ValueError(f'{name} must be a finite real number')
            if not math.isfinite(value) or value < 0:
                raise ValueError(f'{name} must be finite and nonnegative')
            object.__setattr__(self, name, float(value))


    def audit(self):
        """JSON-serializable explicit config; threshold has amplitude_units units."""
        return asdict(self)


def _complex(value, name, rows=None, ndim=None, dtype=None):
    x = np.asarray(value)
    if (x.dtype not in (np.dtype('complex64'), np.dtype('complex128')) or x.ndim < 1 or
            (ndim is not None and x.ndim != ndim) or
            (dtype is not None and x.dtype != dtype) or
            (rows is not None and x.shape[0] != rows) or
            not np.all(np.isfinite(x))):
        raise ValueError(f'{name} must be finite complex with matching row dimension')
    return x


def _mask(value, size, name):
    x = np.asarray(value)
    if x.dtype != np.dtype(bool) or x.shape != (size,):
        raise ValueError(f'{name} must be a boolean vector of length {size}')
    return x.copy()


def _rotate(x, phase):
    try:
        with np.errstate(over='raise', invalid='raise'):
            result = (x.astype(np.complex128) * phase.astype(np.complex128).reshape(
                (phase.size,) + (1,) * (x.ndim-1))).astype(x.dtype)
    except FloatingPointError as exc:
        raise ValueError('Nonfinite phase-rotated result; no clipping') from exc
    if not np.all(np.isfinite(result)):
        raise ValueError('Nonfinite phase-rotated result; no clipping')
    return result


def _frozen(x):
    x = np.array(x, copy=True)
    x.flags.writeable = False
    return x


@dataclass(frozen=True)
class PhaseNormalized:
    history: np.ndarray
    u0: np.ndarray | None
    label: np.ndarray | None
    q: np.ndarray
    anchor_index: np.ndarray
    active_mask: np.ndarray
    valid_mask: np.ndarray
    config: PhaseNormalizeConfig
    related: np.ndarray | None
    state: np.ndarray | None
    anchor_mag: np.ndarray
    allzero: np.ndarray
    lowenergy: np.ndarray
    invalid_reason: tuple

    def audit(self):
        return dict(config=self.config.audit(), rows=int(self.q.size),
            history_shape=list(self.history.shape), dtype=str(self.history.dtype),
            flatten_order='C order: channel order supplied by caller, then increasing delay',
            active_rows=int(self.active_mask.sum()),
            valid_rows=int(self.valid_mask.sum()),
            anchor_index=self.anchor_index.tolist(), active_mask=self.active_mask.tolist(),
            valid_mask=self.valid_mask.tolist(),
            q_real=self.q.real.tolist(), q_imag=self.q.imag.tolist(),
            anchor_mag=[float(v) if np.isfinite(v) else None for v in self.anchor_mag],
            allzero=self.allzero.tolist(), lowenergy=self.lowenergy.tolist(),
            invalid_reason=list(self.invalid_reason),
            anchor_source='input_history_only',
            tie_policy='first exact maximum in fixed flatten order; no near-tie tolerance',
            lowenergy_policy='diagnostic_only; retain nonzero anchor phase',
            invalid_output_policy='raise; exclude from NN/loss/prediction use',
            allzero_output_policy='delta zero only with explicit zero-response assumption and zero context',
            off_policy='exact_identity_all_rows; validity diagnostics retained',
            model_integration='not_implemented')


def normalize_phase(history, *, config, u0=None, label=None, related=None, state=None,
                    valid_mask=None):
    """Rotate every tap and companion by the SAME conj(q) for each row.

    history is complex64/128 [B,L] or [B,C,L], in fixed C flatten order.
    Every complex companion must have the same dtype and row count. state means
    ONLY explicitly supplied weight-one equivariant complex state, not generic
    RNN hidden. zero_threshold is a diagnostic amplitude threshold, never gating.
    Zero history with nonzero u0/related/state is invalid. Allzero delta gating
    additionally requires zero_response_assumed=True and complete valid support.
    Missing state must NOT be omitted if relevant; this function cannot discover
    hidden dependencies. Invalid rows must be excluded before NN use; decode
    rejects them rather than running an arbitrary q=1 NN. label never selects q.
    """
    if not isinstance(config, PhaseNormalizeConfig):
        raise ValueError('PhaseNormalizeConfig required')
    x = _complex(history, 'history')
    if x.ndim not in (2, 3) or any(v == 0 for v in x.shape[1:]):
        raise ValueError('History must have nonempty [L] or [C,L] axes')
    rows = x.shape[0]
    companions = [None if v is None else _complex(v, name, rows=rows, dtype=x.dtype)
                  for v, name in ((u0, 'u0'), (label, 'label'), (related, 'related'), (state, 'state'))]
    valid = np.ones(rows, bool) if valid_mask is None else _mask(valid_mask, rows, 'valid_mask')
    q = np.ones(rows, dtype=x.dtype)
    anchor = np.full(rows, -1, dtype=np.int64)
    # Scaling below is internal to selection only, not IQ amplitude normalization.
    z = np.asarray(x, dtype=np.complex128).reshape(rows, math.prod(x.shape[1:]))
    scale = np.maximum(abs(z.real), abs(z.imag)).max(axis=1)
    scaled = np.zeros_like(z)
    nonzero = scale > 0
    scaled.real[nonzero] = z.real[nonzero] / scale[nonzero, None]
    scaled.imag[nonzero] = z.imag[nonzero] / scale[nonzero, None]
    magnitude = np.abs(scaled)
    maximum = magnitude.max(axis=1)
    chosen = np.argmax(magnitude, axis=1)
    with np.errstate(over='ignore', under='ignore'):
        mag = scale * maximum
    reasons = np.full(rows, '', dtype=object)
    reasons[~valid] = 'invalid_history_or_dependency_support'
    reasons[valid & ~np.isfinite(mag)] = 'anchor_magnitude_not_representable'
    valid &= np.isfinite(mag)
    allzero = valid & ~nonzero
    lowenergy = valid & (mag <= config.zero_threshold)
    if config.enabled:
        context_nonzero = np.zeros(rows, bool)
        for i in (0, 2, 3):  # u0, related and state; NEVER label/teacher
            value = companions[i]
            if value is not None:
                context_nonzero |= np.any(value != 0, axis=tuple(range(1, value.ndim)))
        conflict = allzero & context_nonzero
        reasons[conflict] = 'zero_history_with_nonzero_related_context'
        valid[conflict] = False
        unassumed = allzero & valid & (not config.zero_response_assumed)
        reasons[unassumed] = 'zero_response_not_assumed'
        valid[unassumed] = False
        active = valid & nonzero
        anchor[active] = chosen[active]
        a = scaled[np.flatnonzero(active), chosen[active]]
        q[active] = a / np.abs(a)
        values = []
        for value in [x] + companions:
            if value is None:
                values.append(None)
            else:
                output = value.copy()
                output[active] = _rotate(value[active], q[active].conj())
                values.append(output)
    else:
        active = valid.copy()
        values = [x.copy()] + [None if v is None else v.copy() for v in companions]
    lowenergy &= valid
    mag[~valid] = np.nan
    return PhaseNormalized(*[None if v is None else _frozen(v) for v in values[:3]],
        _frozen(q), _frozen(anchor), _frozen(active), _frozen(valid), config,
        *[None if v is None else _frozen(v) for v in values[3:]],
        _frozen(mag), _frozen(allzero), _frozen(lowenergy), tuple(reasons.tolist()))


def restore_phase(prediction, normalized):
    """Restore a canonical complex prediction to its original frame.

    Returns delta ONLY, not u0+delta. Invalid ON contexts raise; valid allzero
    contexts gate delta to zero under the explicit zero-response assumption.
    """
    if not isinstance(normalized, PhaseNormalized):
        raise ValueError('PhaseNormalized required')
    y = _complex(prediction, 'prediction', rows=normalized.q.size, dtype=normalized.history.dtype)
    if not normalized.config.enabled:
        return y.copy()
    if not np.all(normalized.valid_mask):
        raise ValueError('Invalid ON context; exclude invalid rows before NN/prediction use')
    result = y.copy()
    result[normalized.active_mask] = _rotate(y[normalized.active_mask], normalized.q[normalized.active_mask])
    result[normalized.allzero] = 0
    return result


def encode_target(target, u0_raw, normalized):
    """Form target-u0 in the raw frame, then rotate once; never modifies anchor."""
    target = _complex(target, 'target', rows=normalized.q.size, dtype=normalized.history.dtype)
    u0 = _complex(u0_raw, 'u0_raw', rows=normalized.q.size, dtype=target.dtype)
    if target.shape != u0.shape:
        raise ValueError('target and u0_raw must have identical shape')
    if normalized.u0 is None:
        raise ValueError('u0_raw must be declared in normalize_phase context')
    expected = u0.copy()
    if normalized.config.enabled:
        expected[normalized.active_mask] = _rotate(u0[normalized.active_mask],
            normalized.q[normalized.active_mask].conj())
    if not np.array_equal(expected, normalized.u0):
        raise ValueError('u0_raw differs from declared context')
    try:
        with np.errstate(over='raise', invalid='raise'):
            residual = target-u0
    except FloatingPointError as exc:
        raise ValueError('Nonfinite raw residual') from exc
    if not normalized.config.enabled:
        return residual
    if not np.all(normalized.valid_mask):
        raise ValueError('Invalid ON context; target cannot be encoded')
    return _rotate(residual, normalized.q.conj())


def pack_iq(value):
    """Boundary-only complex64->float32 or complex128->float64 [...,2]=(I,Q)."""
    x = _complex(value, 'IQ')
    return np.stack((x.real, x.imag), axis=-1)


def unpack_iq(value):
    x = np.asarray(value)
    if x.dtype not in (np.dtype('float32'), np.dtype('float64')) or x.ndim < 2 or x.shape[-1] != 2 or not np.all(np.isfinite(x)):
        raise ValueError('Finite float32/64 [...,2] IQ pairs required')
    result = np.empty(x.shape[:-1], dtype='complex64' if x.dtype == np.dtype('float32') else 'complex128')
    result.real, result.imag = x[..., 0], x[..., 1]
    return result


@dataclass(frozen=True)
class HistoryBatch:
    history: np.ndarray
    sample_indices: np.ndarray


def record_history(record, *, taps, sample_mask=None):
    """Read IQRecord into causal windows, requiring all taps inside valid support.

    sample_mask is optional full-record support (including split/filter guards).
    A hole excludes all windows touching it; no zero padding or circular history.
    This helper does not infer extra GMP/filter memory or split leakage guards.
    """
    if not isinstance(record, IQRecord):
        raise ValueError('IQRecord required')
    if isinstance(taps, (bool, np.bool_)) or not isinstance(taps, (int, np.integer)) or taps < 1:
        raise ValueError('taps must be a positive integer')
    support = np.ones(record.iq.size, bool) if sample_mask is None else _mask(
        sample_mask, record.iq.size, 'sample_mask')
    rows = np.arange(record.valid_start+taps-1, record.valid_stop, dtype=np.int64)
    indices = rows[:, None]-np.arange(taps)
    keep = np.all(support[indices], axis=1)
    return HistoryBatch(_frozen(record.iq[indices[keep]]), _frozen(rows[keep]))
