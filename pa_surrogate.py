"""NumPy memory-polynomial PA FORWARD baseline and conservative model registry.

Maps actual applied complex u to observed complex y at declared measurement
planes. Not an inverse DPD, RF safety approval, OpenDPD adapter or neural model.
"""
from dataclasses import dataclass
import json
import math
from pathlib import Path
import shutil
import uuid
import numpy as np
from dpd_common import integer, validate_iq
from pa_surrogate_data import (canonical, identity, write_json, validate_split,
                                checked_file, leakage_keys)
from signal_catalog import digest


def memory_features(u, *, orders, memory):
    """Return causal MP columns [delay-major, ascending odd order] and valid rows.

    No circular wrap/padding is scored; first memory-1 predictions are invalid.
    """
    u = validate_iq(u)
    integer(memory,'memory')
    if not orders or tuple(sorted(set(orders))) != tuple(orders):
        raise ValueError('Unique sorted odd orders required')
    for order in orders:
        integer(order,'order')
        if order % 2 != 1 or order > 15:
            raise ValueError('Supported MP orders are odd integers 1..15')
    if memory > 128 or len(u) < memory:
        raise ValueError('Memory outside supported finite context')
    indices = np.arange(memory-1,len(u))
    with np.errstate(over='ignore',invalid='ignore'):
        columns = [u[indices-delay]*abs(u[indices-delay])**(order-1)
                   for delay in range(memory) for order in orders]
        features = np.column_stack(columns)
    if not np.isfinite(features).all():
        raise ValueError('Nonfinite MP features; declare appropriate common scale')
    return features,indices


@dataclass(frozen=True)
class ForwardModel:
    """Native non-pickle MP coefficients with explicit training-domain audit."""
    coefficients: np.ndarray
    feature_scales: np.ndarray
    orders: tuple
    memory: int
    audit: dict

    @property
    def version(self):
        return identity(_model_payload(self))

    def predict(self, u):
        """Predict y without observations; NaN marks unsupported memory boundary.

        Use memory-1: or explicit fixed valid indices for numerical metrics.
        No gain, delay, phase or normalization is fitted during prediction.
        """
        features,index = memory_features(u,orders=self.orders,memory=self.memory)
        result = np.full(len(u),np.nan+1j*np.nan,dtype=np.complex128)
        result[index] = (features/self.feature_scales) @ self.coefficients
        return result


def _model_payload(model):
    return dict(schema='pa-forward-mp-v1', orders=list(model.orders),memory=model.memory,
                coefficients_real=model.coefficients.real.tolist(),
                coefficients_imag=model.coefficients.imag.tolist(),
                feature_scales=model.feature_scales.tolist(),audit=model.audit)


def _domain(pair):
    m = pair['metadata']
    return dict(conditions=m['conditions'],sample_rate_hz=pair['sample_rate_hz'],
                input_units=m['input_units'],output_units=m['output_units'],
                input_plane=m['input_plane'],output_plane=m['output_plane'],
                provenance=m['provenance'], alignment=pair['alignment'])


def fit_forward(pairs, split, *, orders, memory, ridge):
    """Fit LS/Ridge u→y on fixed training rows ONLY; no output normalization.

    A single explicitly identical condition/rate/unit/plane/alignment domain is
    supported. Different domains require separate models, not silent pooling.
    Feature RMS scaling is train-only and cannot remove measured PA gain.
    """
    validate_split(split,pairs)
    if split['memory'] != memory:
        raise ValueError('Memory must equal frozen split context')
    if isinstance(ridge,bool) or not math.isfinite(ridge) or ridge < 0:
        raise ValueError('Finite nonnegative ridge required')
    domains = {_domain_hash(p) for p in pairs}
    if len(domains) != 1:
        raise ValueError('Incompatible conditions/rate/units/planes/provenance/alignment; separate models required')
    rows,outputs,train_ranges = [],[],{}
    for p in pairs:
        if p['version'] not in split['train']:
            continue
        start,stop = split['train'][p['version']]
        features,index = memory_features(p['u'],orders=orders,memory=memory)
        selected = (index>=start)&(index<stop)
        rows.append(features[selected]); outputs.append(p['y'][index[selected]])
        train_ranges[p['version']] = [start,stop]
    if not rows:
        raise ValueError('No training data')
    x,y = np.concatenate(rows),np.concatenate(outputs)
    if len(x) <= x.shape[1]:
        raise ValueError('Insufficient training samples for MP coefficients')
    scale = np.sqrt(np.mean(abs(x)**2,axis=0))
    if not np.isfinite(scale).all() or np.any(scale <= np.finfo(float).tiny):
        raise ValueError('Zero/nonfinite training feature scale')
    z = x/scale
    if ridge:
        fit_x = np.vstack((z,np.sqrt(ridge)*np.eye(z.shape[1])))
        fit_y = np.concatenate((y,np.zeros(z.shape[1],dtype=complex)))
    else:
        fit_x,fit_y = z,y
    coefficients,_,rank,singular = np.linalg.lstsq(fit_x,fit_y,rcond=None)
    if not np.isfinite(coefficients).all() or rank != z.shape[1]:
        raise ValueError('Nonfinite/rank deficient LS fit; revise train-only basis or ridge')
    domain = _domain(pairs[0])
    audit = dict(domain=domain, domain_hash=identity(domain),split_hash=split['split_hash'],
                 holdout_hash=identity(split['holdout']), train_ranges=train_ranges,
                 source_fingerprints=split['fingerprints'], ridge=float(ridge),
                 training_samples=len(y), feature_rank=int(rank),
                 design_condition_number=float(singular[0]/singular[-1]),
                 training_input_peak=float(max(np.max(abs(p['u'][a:b])) for p in pairs
                     if p['version'] in train_ranges for a,b in [train_ranges[p['version']]])),
                 conditions_confirmed=all(p['metadata']['conditions_confirmed'] for p in pairs),
                 calibration_claim='measurement-plane forward model; physical PA calibration not established',
                 feature_selection='explicit user-fixed orders/memory; no holdout tuning')
    return ForwardModel(coefficients,scale,tuple(orders),memory,audit)


def _domain_hash(pair):
    return identity(_domain(pair))


def _metrics(y,prediction):
    error = prediction-y
    power = float(np.mean(abs(y)**2))
    if power <= 0 or not math.isfinite(power) or not np.isfinite(prediction).all():
        raise ValueError('Invalid holdout output energy/prediction')
    mse = float(np.mean(abs(error)**2))
    gain = np.vdot(y,prediction)/np.vdot(y,y)
    return dict(samples=len(y),mse=mse,nmse_db=float(10*np.log10(max(mse/power,1e-300))),
                normalization='raw_observed_output_power', observed_power=power,
                peak_absolute_error=float(np.max(abs(error))),
                complex_gain_error_real=float(gain.real-1),complex_gain_error_imag=float(gain.imag),
                complex_gain_error_abs=float(abs(gain-1)), gain_applied=False)


def evaluate(model, pairs, split) -> dict:
    """Score only frozen holdout rows with NO holdout-based alignment/gain fit.

    By-pair and by-condition metrics are regression evidence; a training-only new
    pair has no independent new-data evaluation and is listed explicitly.
    """
    validate_split(split,pairs)
    if model.memory != split['memory'] or model.audit['holdout_hash'] != identity(split['holdout']):
        raise ValueError('Model/fixed holdout mismatch')
    by_pair,by_condition,buckets = {},{},{}
    for p in pairs:
        if _domain_hash(p) != model.audit['domain_hash']:
            raise ValueError('Evaluation conditions outside model domain')
        version = p['version']
        if version not in split['holdout']:
            continue
        if model.audit['source_fingerprints'].get(version) != split['fingerprints'][version]:
            raise ValueError('Frozen model-bound holdout fingerprint mismatch')
        a,b = split['holdout'][version]
        if version in model.audit['train_ranges']:
            ta,tb = model.audit['train_ranges'][version]
            if not (tb<=a or b<=ta):
                raise ValueError('Training/holdout overlap')
        prediction = model.predict(p['u'])[a:b]; y = p['y'][a:b]
        by_pair[version] = _metrics(y,prediction)
        condition = identity(p['metadata']['conditions'])
        buckets.setdefault(condition,[]).append((y,prediction))
    if not by_pair:
        raise ValueError('No fixed holdout available')
    for condition,items in buckets.items():
        by_condition[condition] = _metrics(np.concatenate([v[0] for v in items]),np.concatenate([v[1] for v in items]))
    return dict(model_version=model.version,split_hash=split['split_hash'],holdout_hash=identity(split['holdout']),
                evaluation_kind=split['evaluation_kind'],by_pair=by_pair,by_condition=by_condition,
                new_training_only_pairs=[p['version'] for p in pairs
                    if p['version'] not in split['holdout']],
                new_condition_independent_evaluation='not available unless represented in fixed holdout',
                physical_measurement_verified=all(p['metadata']['provenance']=='measured' for p in pairs))


def save_model(model, directory):
    """Save immutable native finite JSON (no pickle); return exact model path."""
    path = Path(directory)/model.version/'model.json'
    payload = _model_payload(model)
    write_json(path,dict(payload,version=model.version))
    reloaded = load_model(path)
    if reloaded.version != model.version:
        raise ValueError('Native model readback mismatch')
    return path


def load_model(path):
    """Load verified native JSON coefficients; untrusted pickle is never used."""
    path = Path(path)
    if path.is_symlink() or path.stat().st_size > 16*1024*1024:
        raise ValueError('Unsafe/oversize model file')
    payload = json.loads(path.read_text())
    version = payload.pop('version')
    if identity(payload) != version or payload['schema'] != 'pa-forward-mp-v1':
        raise ValueError('Native model hash/schema mismatch')
    c = np.array(payload['coefficients_real'])+1j*np.array(payload['coefficients_imag'])
    s = np.array(payload['feature_scales'])
    orders,memory = tuple(payload['orders']),payload['memory']
    memory_features(np.ones(max(2,memory),dtype=complex),orders=orders,memory=memory)
    if c.shape != (len(orders)*memory,) or s.shape != c.shape or not np.isfinite(c).all() or not np.isfinite(s).all() or np.any(s<=0):
        raise ValueError('Invalid native coefficient/scale shape or values')
    model = ForwardModel(c,s,orders,memory,payload['audit'])
    if model.version != version:
        raise ValueError('Reconstructed native model hash mismatch')
    return model


def promotion_decision(candidate, current, pairs, split, policy):
    """Evaluate explicit absolute/per-pair regression limits; never promise improvement.

    The decision is bound to candidate/current versions and a fixed holdout. New
    conditions cannot qualify without their own independent held-out evidence.
    Synthetic promotion requires an explicit allow_synthetic policy and remains
    synthetic; no decision authorizes SG/PA operation.
    """
    required = {'max_nmse_db','max_regression_db','require_independent','normalization','allow_synthetic'}
    if set(policy) != required or policy['normalization'] != 'raw_observed_output_power':
        raise ValueError('Explicit supported promotion policy required')
    if any(isinstance(policy[k],bool) or not math.isfinite(policy[k]) for k in ('max_nmse_db','max_regression_db')) or policy['max_regression_db']<0:
        raise ValueError('Finite explicit regression policy required')
    if any(not isinstance(policy[k],bool) for k in ('require_independent','allow_synthetic')):
        raise ValueError('Explicit boolean policy gates required')
    report = evaluate(candidate,pairs,split)
    previous = evaluate(current,pairs,split) if current is not None else None
    reasons = []
    if not candidate.audit['conditions_confirmed']:
        reasons.append('Measurement conditions unconfirmed')
    if policy['require_independent'] and split['evaluation_kind'] != 'independent_group_holdout':
        reasons.append('Independent waveform generalization evaluation unavailable')
    if not policy['allow_synthetic'] and not report['physical_measurement_verified']:
        reasons.append('Synthetic data not permitted by this policy')
    for version,score in report['by_pair'].items():
        if score['nmse_db'] > policy['max_nmse_db']:
            reasons.append(f'Absolute NMSE failed: {version}')
        if previous is not None and score['nmse_db']-previous['by_pair'][version]['nmse_db'] > policy['max_regression_db']:
            reasons.append(f'Historical holdout regression: {version}')
    expected_conditions = {identity(p['metadata']['conditions']) for p in pairs}
    if expected_conditions - set(report['by_condition']):
        reasons.append('New condition lacks fixed independent evaluation')
    value = dict(schema='pa-promotion-decision-v1',passed=not reasons,reasons=reasons,policy=policy,
                 candidate_version=candidate.version,current_version=current.version if current else None,
                 candidate_report=report,current_report=previous,
                 safety='Offline surrogate gate only; not equipment/RF/SG authorization')
    return dict(value,decision_hash=identity(value))


def _read_current_event(registry):
    """Append-only numbered current-pointer history, preserving every old pointer."""
    registry = Path(registry)
    history = registry/'current-history'
    if not history.exists():
        return None
    events = sorted(history.glob('*.json'))
    if not events:
        return None
    # Verify full pointer chain; gaps/missing/tampered history are failures.
    previous = None
    for index,path in enumerate(events):
        if path.name != f'{index:08d}.json' or path.is_symlink():
            raise ValueError('Invalid immutable current history sequence')
        event = json.loads(path.read_text())
        spec = {k:v for k,v in event.items() if k != 'event_hash'}
        if identity(spec) != event['event_hash'] or event['previous_event_hash'] != (previous['event_hash'] if previous else None):
            raise ValueError('Current pointer history hash mismatch')
        checked_file(registry,event['model_path'],event['model_sha256'])
        decision_path = checked_file(registry,event['decision_path'],event['decision_sha256'])
        decision = json.loads(decision_path.read_text())
        decision_spec = {k:v for k,v in decision.items() if k != 'decision_hash'}
        if (identity(decision_spec) != decision['decision_hash'] or decision['passed'] is not True
                or decision['candidate_version'] != event['model_version']
                or decision['current_version'] != (previous['model_version'] if previous else None)):
            raise ValueError('Current pointer decision binding mismatch')
        previous = event
    return previous


def load_current(registry):
    """Read exact current pointer and its verified preserved native model."""
    event = _read_current_event(registry)
    if event is None:
        return None
    model = load_model(Path(registry)/event['model_path'])
    if model.version != event['model_version']:
        raise ValueError('Current pointer model version mismatch')
    return model


def promote(registry, model_path, decision, *, expected_current):
    """Publish a passed bound candidate through an exclusive append-only pointer.

    expected_current provides a compare-and-swap gate; single writer is enforced
    with an exclusive lock. Rejection never changes old current or model bytes.
    """
    spec = {k:v for k,v in decision.items() if k != 'decision_hash'}
    if identity(spec) != decision.get('decision_hash') or decision.get('passed') is not True or decision['reasons']:
        raise ValueError('Promotion rejected or invalid decision hash')
    model = load_model(model_path)
    if model.version != decision['candidate_version'] or decision['current_version'] != expected_current:
        raise ValueError('Decision/candidate/current binding mismatch')
    registry = Path(registry); registry.mkdir(parents=True,exist_ok=True)
    lock = registry/'writer.lock'
    lock_handle = lock.open('x')
    try:
        previous = _read_current_event(registry)
        actual = previous['model_version'] if previous else None
        if actual != expected_current:
            raise ValueError('Current model changed; reevaluate against actual current')
        target = registry/'models'/model.version/'model.json'
        target.parent.mkdir(parents=True,exist_ok=True)
        if target.exists():
            if load_model(target).version != model.version:
                raise ValueError('Existing model artifact mismatch')
        else:
            with Path(model_path).open('rb') as src,target.open('xb') as dst:
                shutil.copyfileobj(src,dst)
        load_model(target)
        decision_path = registry/'decisions'/f'{decision["decision_hash"]}-{uuid.uuid4().hex}.json'
        write_json(decision_path,decision)
        index = len(list((registry/'current-history').glob('*.json')))
        event = dict(model_version=model.version,model_path=target.relative_to(registry).as_posix(),
                     model_sha256=digest(target),decision_path=decision_path.relative_to(registry).as_posix(),
                     decision_sha256=digest(decision_path),
                     previous_event_hash=previous['event_hash'] if previous else None)
        write_json(registry/'current-history'/f'{index:08d}.json',dict(event,event_hash=identity(event)))
        result = load_current(registry)
        if result is None or result.version != model.version:
            raise ValueError('Current model readback failed')
        return result.version
    finally:
        # Windows cannot unlink a still-open file. Close before removing lock.
        lock_handle.close()
        lock.unlink()
