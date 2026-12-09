"""Standalone callback ILC engine. Mock-only; no equipment transport or gain fitting.

x is desired OUTPUT. Selected observed drive u_ILC is a different record, never x.
Budgets count measurement attempts (including failures) and reserved per-attempt
cost. Wall-time is cooperative: callbacks must enforce their own I/O timeouts;
a running Python callback cannot be preempted here. Late observations are archived
but excluded from selection. Journaling is O(iterations) disk, O(samples) IQ RAM.
"""
from dataclasses import dataclass, replace, asdict, fields
import math
from pathlib import Path
import time
import uuid
import numpy as np
from data_contract import IQRecord, output_eligibility
from dpd_common import ExperimentConfig, DigitalLimits, check_limits, integer, positive, validate_iq
from metrics import ComparisonSpec, nmse
from ilc_storage import Journal, write_json
from ilc_observation import RawAcquisition, FrozenObservationAdapter
from instruments import SessionExperimentConfig
from protection import ProtectionGate


@dataclass
class StopLatch:
    """Caller-owned, in-process mock latch; NOT persistent hardware protection.

    Reuse the same object for reruns. New processes must explicitly recover state
    from the archived summary; this module never auto-resumes a stopped run.
    """
    tripped: bool = False
    reason: str | None = None

    def trip(self, reason):
        self.tripped, self.reason = True, str(reason)

    def manual_reset(self, *, acknowledgement):
        if acknowledgement != 'mock-only manual reset':
            raise ValueError('Explicit manual acknowledgement required; no automatic recovery')
        self.tripped, self.reason = False, None


@dataclass(frozen=True)
class ILCResult:
    trajectory_id: str
    status: str
    reason: str
    selected_drive: IQRecord | None
    last_observed_drive: IQRecord | None
    best_observed_drive: IQRecord | None
    unobserved_candidate: IQRecord | None
    history_path: str
    measurement_attempts: int
    completed_observations: int
    accepted_observations: int
    observation_cost_spent: float
    elapsed_seconds: float


def _contract(record, target, trajectory, role, *, partial=False):
    if not isinstance(record, IQRecord) or record.role != role:
        raise ValueError(f'Explicit {role} IQRecord required')
    if record.provenance != 'mock' and not (partial and record.provenance == 'measured'):
        raise ValueError('Explicit mock or gated raw measured callback records required')
    for key in ('waveform_id', 'capture_group_id', 'operating_point_id', 'sample_rate_hz', 'provenance',
                'units', 'reference_plane', 'alignment_rule_id', 'alignment_basis',
                'valid_start', 'valid_stop', 'target_linear_gain'):
        if partial and key in ('valid_start','valid_stop'):
            continue
        if getattr(record, key) != getattr(target, key):
            raise ValueError(f'Already aligned same-unit contract mismatch: {key}')
    if (record.iq.size != target.iq.size or record.delay_samples != 0 or record.phase_rad != 0
            or record.applied_gain != 1 or record.target_linear_gain != 1
            or record.normalization_history or record.alignment_rule_id != 'identity-v1'
            or record.alignment_basis != 'none' or (not partial and (record.valid_start != 0
            or record.valid_stop != record.iq.size))):
        raise ValueError('Only full-length identity-v1, no gain/phase/delay/normalization mock contract is executable')
    if record.ilc_trajectory_id not in (None, trajectory):
        raise ValueError('Foreign ILC trajectory is forbidden')


class _RunHalted(Exception):
    def __init__(self, status, reason):
        self.status, self.reason = status, reason


def _check_latch(latch):
    if latch.tripped:
        raise _RunHalted('latched', latch.reason)


def _poll_stop(latch, stop_requested, reason):
    # The stop callback itself may trip the latch, even while returning False.
    _check_latch(latch)
    requested = stop_requested()
    _check_latch(latch)
    if requested:
        latch.trip(reason)
        raise _RunHalted('stopped', reason)


def _reserved_drive_id(record_id, namespace):
    # Reserve generated numeric IDs, not callback IDs such as drive-0-observation.
    return record_id.startswith(namespace) and record_id[len(namespace):].isdigit()


def run_ilc(*, target, initial_drive, measure, update, config, limits,
            max_iterations, max_seconds, max_observations, observation_cost,
            max_observation_cost, tolerance_mse, worsening_factor,
            selection, latch, stop_requested, output_dir, update_rule_id,
            clock=time.monotonic, observation_adapter=None, protection_gate=None):
    """One observation per iteration; callback IQRecords are isolated snapshots.

    measure(drive) -> newly captured observed_pa_output IQRecord for that drive.
    update(target, drive, observed, iteration) -> next complex IQ array.
    selection is 'best_observed' (minimum absolute MSE, earliest tie) or
    'last_observed' (last contract-valid, in-budget observation, including worse).
    Worsening stops relative to previous MSE times worsening_factor (>=1).
    Safety, callback, numeric, contract, stop and time failures trip the latch.
    Iteration/count/cost exhaustion and convergence do not. Re-entry with a
    tripped latch records a blocked run and calls neither callback. No clipping.
    History streams to output_dir; selected_drive is None without valid capture.
    With observation_adapter, measure returns RawAcquisition(raw IQRecord,
    integer TX-clock origin). update receives the corrected common-valid x/u/y
    complex arrays in one unit/reference plane; return only next valid IQ.
    Engine scatters into original TX indices, preserving drive outside mask.
    config rates are Hz, tolerance_mse is squared recorded amplitude, time is
    seconds, observation_cost is caller currency. output_dir must be NEW.
    보호 gate는 pre_transmit/post_measurement/pre_update에서 검사하며 실패 시
    학습/다음 callback을 차단합니다. best_observed는 수렴 teacher와 동의어 아님.
    """
    journal = Journal(output_dir)
    # IQRecord's owned numpy buffer can be made writable again. Never rely on
    # its flag as an ownership boundary, including for caller-retained inputs.
    target = replace(target) if isinstance(target, IQRecord) else target
    initial_drive = replace(initial_drive) if isinstance(initial_drive, IQRecord) else initial_drive
    trajectory = 'ilc-' + uuid.uuid4().hex
    drive_namespace = f'{trajectory}-drive-'
    read_clock = clock
    last_time, started = 0.0, None

    def clock():
        nonlocal last_time, started
        # A supplied clock is also external code. Never call it after a trip;
        # diagnostics use the last sampled time instead of re-entering callbacks.
        if isinstance(latch, StopLatch) and latch.tripped:
            return last_time
        last_time = read_clock()
        # Commit the first returned sample before the latch gate can unwind
        # started = clock(). No returned sample means elapsed is unmeasured (0).
        if started is None:
            started = last_time
        if isinstance(latch, StopLatch):
            _check_latch(latch)
        return last_time

    attempts = completed = accepted = 0
    spent = 0.0
    best = last = candidate = None
    best_mse = math.inf
    previous_mse = None
    selected_ref = best_ref = last_ref = None
    status, reason = 'error', 'not started'
    current = None
    call_started = None
    last_candidate_raw = None
    score_interval = None
    alignment_audit = None

    def gate(stage, acquisition_id=None):
        _check_latch(latch)
        if observation_adapter is not None or protection_gate is not None:
            _poll_stop(latch, stop_requested, f'stop requested at {stage}')
        if protection_gate is not None:
            decision = protection_gate.check(stage=stage, drive_id=current.record_id,
                acquisition_id=acquisition_id)
            allowed, why = decision.allowed, str(decision.reason)
            journal.event(kind='protection_gate', stage=stage, allowed=bool(allowed), reason=why,
                          drive_id=current.record_id, acquisition_id=acquisition_id,
                          snapshot_json=getattr(decision,'snapshot_json',None))
            _check_latch(latch)
            if allowed is not True:
                latch.trip(why)
                raise _RunHalted('protection_blocked', why)
    journal.event(kind='start', trajectory_id=trajectory,
                  mode='mock' if getattr(target,'provenance',None)=='mock' else 'measured-callback',
                  measured=getattr(target,'provenance',None)=='measured',
                  target_record_id=getattr(target, 'record_id', None),
                  initial_drive_id=getattr(initial_drive, 'record_id', None),
                  update_rule_id=update_rule_id, selection=selection,
                  budgets=dict(iterations=max_iterations, seconds=max_seconds,
                               observations=max_observations, observation_cost=observation_cost,
                               max_observation_cost=max_observation_cost),
                  tolerance_mse=tolerance_mse, worsening_factor=worsening_factor,
                  config=asdict(config) if isinstance(config, (ExperimentConfig,SessionExperimentConfig)) else None,
                  limits=asdict(limits) if isinstance(limits, DigitalLimits) else None)
    try:
        started = clock()
        # Persist original inputs even when later gates fail.
        target_ref = journal.record(target, prefix='input')
        initial_ref = journal.record(initial_drive, prefix='input')
        journal.event(kind='inputs', target=target_ref, initial_drive=initial_ref)
        if not isinstance(latch, StopLatch):
            raise ValueError('Explicit StopLatch required')
        if latch.tripped:
            status, reason = 'latched', latch.reason
        else:
            if not isinstance(config, (ExperimentConfig,SessionExperimentConfig)):
                raise ValueError('Explicit ExperimentConfig required')
            if config.synthetic and target.provenance != 'mock':
                raise ValueError('Synthetic configuration cannot label measured callback IQ')
            if not config.synthetic and (observation_adapter is None or protection_gate is None
                                         or target.provenance != 'measured'):
                raise ValueError('Measured callbacks require explicit frozen adapter and protection gate')
            if not config.synthetic and type(protection_gate) is not ProtectionGate:
                raise ValueError('Measured callbacks require concrete armed public ProtectionGate')
            integer(max_iterations, 'max_iterations', 0)
            integer(max_observations, 'max_observations', 0)
            positive(max_seconds, 'max_seconds')
            positive(observation_cost, 'observation_cost')
            if not math.isfinite(max_observation_cost) or max_observation_cost < 0:
                raise ValueError('Nonnegative finite observation budget required')
            if not math.isfinite(tolerance_mse) or tolerance_mse < 0:
                raise ValueError('Nonnegative finite tolerance_mse required')
            if not math.isfinite(worsening_factor) or worsening_factor < 1:
                raise ValueError('worsening_factor must be finite >=1')
            if selection not in ('best_observed', 'last_observed'):
                raise ValueError('Explicit best_observed/last_observed selection required')
            if not isinstance(update_rule_id, str) or not update_rule_id.strip():
                raise ValueError('Explicit injected update_rule_id required')
            if not all(callable(v) for v in (measure, update, stop_requested, clock)):
                raise ValueError('Explicit callable interfaces required')
            if observation_adapter is not None and type(observation_adapter) is not FrozenObservationAdapter:
                raise ValueError('FrozenObservationAdapter required')
            if observation_adapter is not None:
                observation_adapter=FrozenObservationAdapter(replace(observation_adapter.plan),
                    expected_sha256=observation_adapter.plan_sha256)
            _contract(target, target, trajectory, 'target', partial=observation_adapter is not None)
            _contract(initial_drive, target, trajectory, 'drive', partial=observation_adapter is not None)
            if initial_drive.record_id == target.record_id:
                raise ValueError('x target and initial drive require distinct IDs')
            if any(_reserved_drive_id(r.record_id, drive_namespace) for r in (target, initial_drive)):
                raise ValueError('Input ID collides with reserved generated drive namespace')
            if (config.tx_samples != target.iq.size or (observation_adapter is None and config.acquisition_samples != target.iq.size)
                    or config.tx_sample_rate_hz != target.sample_rate_hz
                    or config.acquisition_sample_rate_hz != target.sample_rate_hz):
                raise ValueError('No implicit resampling/cropping; config must match full records')
            target = replace(target, ilc_trajectory_id=trajectory)
            current = replace(initial_drive, ilc_trajectory_id=trajectory,
                              record_id=f'{trajectory}-drive-0')
            candidate = current
            current_ref = journal.record(current)
            canonical_target_ref = journal.record(target)
            journal.event(kind='prepared_inputs', target=canonical_target_ref, initial_drive=current_ref)
            seen_ids = {target.record_id, initial_drive.record_id, current.record_id}
            for iteration in range(max_iterations + 1):
                # Validate every candidate before ANY next measurement call, even at budget end.
                check_limits(current.iq, limits)
                _poll_stop(latch, stop_requested, 'stop requested')
                if clock() - started >= max_seconds:
                    status, reason = 'time_budget', 'wall-time budget exhausted before callback'
                    latch.trip(reason)
                    break
                if iteration >= max_iterations:
                    status, reason = 'iteration_budget', 'maximum observation iterations reached'
                    break
                if attempts >= max_observations:
                    status, reason = 'observation_budget', 'measurement attempt budget exhausted'
                    break
                if spent + observation_cost > max_observation_cost:
                    status, reason = 'cost_budget', 'next observation cost exceeds remaining budget'
                    break
                gate('pre_transmit')
                attempts += 1
                spent += observation_cost
                call_started = clock()
                journal.event(kind='measurement_start', iteration=iteration, drive=current_ref,
                              drive_id=current.record_id, attempt=attempts, reserved_cost=observation_cost)
                drive_snapshot = replace(current)
                _check_latch(latch)
                observed = measure(drive_snapshot)
                completed += 1
                acquisition = None
                if observation_adapter is not None:
                    if not isinstance(observed, RawAcquisition):
                        raise ValueError('RawAcquisition required by observation adapter')
                    acquisition = RawAcquisition(observed.record, observed.time_origin_samples)
                    observed = acquisition.record
                observed = replace(observed)
                # Reserve the entire generated-drive namespace, not just past IDs.
                # Preserve conflicting IQ as forensic data without emitting a
                # second ordinary record metadata object bearing that ID.
                if observed.record_id in seen_ids or _reserved_drive_id(observed.record_id, drive_namespace):
                    rejected_ref = journal.candidate(observed.iq)
                    journal.event(kind='rejected_observation_id', iteration=iteration,
                                  observation_id=observed.record_id, forensic_iq=rejected_ref)
                    raise ValueError('Reused observation ID or reserved generated drive ID forbidden')
                seen_ids.add(observed.record_id)
                # Record returned IQ before checking correspondence; invalid sources remain forensic only.
                observed_ref = journal.record(observed)
                journal.event(kind='measurement_return', iteration=iteration, drive=current_ref,
                              observation=observed_ref, observation_id=observed.record_id,
                              seconds=clock() - call_started)
                _check_latch(latch)
                if not np.array_equal(drive_snapshot.iq, current.iq):
                    raise ValueError('Measurement callback mutated its drive snapshot; capture excluded')
                if any(getattr(drive_snapshot,f.name)!=getattr(current,f.name)
                       for f in fields(current) if f.name!='iq'):
                    raise ValueError('Measurement callback mutated drive snapshot metadata; capture excluded')
                if observation_adapter is None:
                    _contract(observed, target, trajectory, 'observed_pa_output')
                if observed.ilc_trajectory_id != trajectory:
                    raise ValueError('Observation must explicitly carry current trajectory ID')
                if output_eligibility(observed, current)['status'] != 'eligible_not_scored':
                    raise ValueError('Observation does not correspond to current drive')
                gate('post_measurement', observed.record_id)
                if clock() - started >= max_seconds:
                    status, reason = 'time_budget', 'callback returned after time budget; capture excluded'
                    latch.trip(reason)
                    break
                raw_observed_ref = observed_ref
                score_target, score_drive = target, current
                if observation_adapter is not None:
                    if observed.iq.size != config.acquisition_samples:
                        raise ValueError('Raw acquisition/config length mismatch')
                    corrected = observation_adapter.apply(target, current, acquisition,
                                                         required_interval=score_interval)
                    score_interval = corrected.interval
                    score_target, score_drive, observed = corrected.target, corrected.drive, corrected.observed
                    aligned_ids={r.record_id for r in (score_target,score_drive,observed)}
                    if seen_ids & aligned_ids:
                        raise ValueError('Aligned record ID collides with existing acquisition/drive/target')
                    seen_ids.update(aligned_ids)
                    alignment_audit = corrected.audit
                    observed_ref = journal.record(observed, prefix='aligned')
                    journal.event(kind='aligned_observation', target=journal.record(score_target, prefix='aligned'),
                                  drive=journal.record(score_drive, prefix='aligned'), observation=observed_ref,
                                  raw_observation=raw_observed_ref, alignment=alignment_audit)
                comparison = ComparisonSpec(score_target.record_id, score_drive.record_id, observed.record_id,
                                            (0, score_target.iq.size))
                metric = nmse(score_target, observed, score_drive, comparison=comparison)
                with np.errstate(over='raise', invalid='raise'):
                    mse = float(np.mean(np.abs(score_target.iq - observed.iq) ** 2))
                if not math.isfinite(mse):
                    raise ValueError('Nonfinite error metric')
                accepted += 1
                last, last_ref = current, current_ref
                candidate = None
                if best is None or mse < best_mse:
                    best, best_ref, best_mse = current, current_ref, mse
                journal.event(kind='accepted_observation', iteration=iteration, drive=current_ref,
                              observation=observed_ref, raw_observation=raw_observed_ref,
                              alignment=alignment_audit, mse=mse, metric=metric)
                _poll_stop(latch, stop_requested, 'stop requested after measurement')
                if mse <= tolerance_mse:
                    status, reason = 'converged', 'absolute MSE tolerance reached (mock only)'
                    break
                if previous_mse is not None and mse > previous_mse * worsening_factor:
                    status, reason = 'worsened', 'error increased beyond explicit worsening policy'
                    latch.trip(reason)
                    break
                previous_mse = mse
                # Avoid producing a never-measured update when count/cost budget is already used.
                if iteration + 1 >= max_iterations:
                    status, reason = 'iteration_budget', 'maximum observation iterations reached'
                    break
                if attempts >= max_observations:
                    status, reason = 'observation_budget', 'measurement attempt budget exhausted'
                    break
                if spent + observation_cost > max_observation_cost:
                    status, reason = 'cost_budget', 'next observation cost exceeds remaining budget'
                    break
                if clock() - started >= max_seconds:
                    status, reason = 'time_budget', 'wall-time exhausted before update'
                    latch.trip(reason)
                    break
                update_started = clock()
                _check_latch(latch)
                gate('pre_update', observed.record_id)
                raw_candidate = update(replace(score_target), replace(score_drive), replace(observed), iteration)
                raw_candidate = np.asarray(raw_candidate).copy()
                rejected_ref = journal.candidate(raw_candidate)
                last_candidate_raw = rejected_ref
                journal.event(kind='update_return', iteration=iteration, candidate_raw=rejected_ref,
                              seconds=clock() - update_started, update_rule_id=update_rule_id)
                _poll_stop(latch, stop_requested, 'stop requested after update')
                iq = validate_iq(raw_candidate)
                if observation_adapter is not None:
                    a,b = score_interval
                    if iq.size != b-a:
                        raise ValueError('Partial-support update must return exactly the common support')
                    full = current.iq.copy()
                    full[a:b] = iq
                    iq = full
                if iq.size != target.iq.size:
                    raise ValueError('Update length mismatch')
                next_id = f'{drive_namespace}{iteration+1}'
                if next_id in seen_ids:
                    raise ValueError('Generated drive ID collision')
                seen_ids.add(next_id)
                current = replace(current, iq=iq, record_id=next_id,
                                  source_path=f'injected-update:{update_rule_id}',
                                  source_format='in-memory-complex-IQ', trigger_or_time=f'iteration-{iteration+1}')
                candidate = current
                current_ref = journal.record(current)
            else:
                raise AssertionError('Unreachable budget loop')
    except _RunHalted as exc:
        status, reason = exc.status, exc.reason
        journal.event(kind='halted', status=status, reason=reason)
    except (Exception, KeyboardInterrupt) as exc:
        if isinstance(latch, StopLatch) and latch.tripped:
            status, reason = 'latched', latch.reason
        else:
            status = 'interrupted' if isinstance(exc, KeyboardInterrupt) else 'error'
            reason = f'{type(exc).__name__}: {exc}'
            if isinstance(latch, StopLatch):
                latch.trip(reason)
        journal.event(kind='failure', status=status, reason=reason,
                      drive_id=getattr(current, 'record_id', None), attempt=attempts,
                      seconds_since_last_measurement_start=None if call_started is None else clock() - call_started)
    try:
        elapsed = 0.0 if started is None else clock() - started
    except _RunHalted as exc:
        status, reason = exc.status, exc.reason
        elapsed = 0.0 if started is None else last_time - started
    selected = best if selection == 'best_observed' else last if selection == 'last_observed' else None
    selected_ref = best_ref if selection == 'best_observed' else last_ref if selection == 'last_observed' else None
    if isinstance(latch, StopLatch) and latch.tripped and protection_gate is not None:
        try:
            protection_gate.stop(reason)
        except Exception as exc:
            journal.event(kind='protection_stop_failure', reason=str(exc))
    summary = dict(trajectory_id=trajectory, status=status, reason=reason,
                   mode='mock' if getattr(target,'provenance',None)=='mock' else 'measured-callback',
                   measured=getattr(target,'provenance',None)=='measured',
                   selected_drive=selected_ref, selection=selection, best_observed_drive=best_ref,
                   last_observed_drive=last_ref,
                   unobserved_candidate_id=getattr(candidate, 'record_id', None),
                   last_update_raw=last_candidate_raw,
                   alignment=alignment_audit, convergence_interval=score_interval,
                   measurement_attempts=attempts, completed_observations=completed,
                   accepted_observations=accepted, observation_cost_spent=spent,
                   elapsed_seconds=elapsed, latch_tripped=getattr(latch, 'tripped', None),
                   latch_reason=getattr(latch, 'reason', None),
                   teacher_status='synthetic mock only; not a measured PA teacher')
    write_json(journal.path / 'summary.json', summary)
    journal.event(kind='final', **summary)
    return ILCResult(trajectory, status, reason, selected, last, best, candidate,
                     str(journal.path / 'events.jsonl'), attempts, completed, accepted, spent, elapsed)
