"""Proposed comparison data contracts, not approved model mathematics or metrics."""
from dataclasses import dataclass
import math
import numpy as np
from dpd_common import validate_iq, positive, integer


@dataclass(frozen=True)
class IQRecord:
    record_id: str
    role: str  # target, drive, observed_pa_output
    iq: np.ndarray
    provenance: str  # mock, measured, unevaluated
    waveform_id: str
    capture_group_id: str
    operating_point_id: str
    sample_rate_hz: float
    units: str
    reference_plane: str
    valid_start: int
    valid_stop: int  # exclusive
    alignment_rule_id: str
    alignment_basis: str  # calibration, train, common_pilot, none
    delay_samples: float
    phase_rad: float
    applied_gain: float
    target_linear_gain: float
    normalization_history: tuple[str, ...]
    source_path: str
    source_format: str
    trigger_or_time: str
    corresponding_drive_id: str | None = None
    ilc_trajectory_id: str | None = None

    def __post_init__(self):
        for name in ('record_id', 'waveform_id', 'capture_group_id', 'operating_point_id',
                     'units', 'reference_plane', 'alignment_rule_id', 'source_path',
                     'source_format', 'trigger_or_time'):
            if not isinstance(getattr(self, name), str) or not getattr(self, name).strip():
                raise ValueError(f'{name} must be explicit and nonempty')
        if self.role not in ('target', 'drive', 'observed_pa_output'):
            raise ValueError('Unknown IQ role')
        if self.provenance not in ('mock', 'measured', 'unevaluated'):
            raise ValueError('Unknown provenance')
        if self.alignment_basis not in ('calibration', 'train', 'common_pilot', 'none'):
            raise ValueError('Test-error/model-specific alignment or normalization is forbidden')
        if not isinstance(self.normalization_history, tuple) or not all(isinstance(v, str) for v in self.normalization_history):
            raise ValueError('Explicit immutable normalization history required')
        positive(self.sample_rate_hz, 'sample_rate_hz')
        positive(self.applied_gain, 'applied_gain')
        positive(self.target_linear_gain, 'target_linear_gain')
        for value in (self.delay_samples, self.phase_rad):
            if not math.isfinite(value):
                raise ValueError('Alignment offsets must be finite')
        x = validate_iq(self.iq).copy()
        integer(self.valid_start, 'valid_start', 0)
        integer(self.valid_stop, 'valid_stop')
        if not self.valid_start < self.valid_stop <= x.size:
            raise ValueError('Invalid explicit valid interval')
        if self.role == 'observed_pa_output' and not self.corresponding_drive_id:
            raise ValueError('Observed PA output must identify the actual corresponding drive')
        if self.ilc_trajectory_id is not None and (not isinstance(self.ilc_trajectory_id, str) or not self.ilc_trajectory_id.strip()):
            raise ValueError('ilc_trajectory_id must be None or a nonempty string')
        x.flags.writeable = False
        object.__setattr__(self, 'iq', x)


def grouped_split(records, *, seed, train=0.6, validation=0.2):
    """Split connected waveform/repeated-capture groups, never individual windows.

    Shared waveform OR capture-group IDs cause union, including transitive links.
    Fractions are by independent groups, not samples. No OP-holdout claim is made.
    """
    integer(seed, 'seed', 0)
    positive(train, 'train')
    positive(validation, 'validation')
    if train + validation >= 1:
        raise ValueError('Need a positive test fraction')
    records = list(records)
    if not all(isinstance(r, IQRecord) for r in records):
        raise ValueError('IQRecord values required')
    if len({r.record_id for r in records}) != len(records):
        raise ValueError('Duplicate record IDs')
    parent = list(range(len(records)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    seen = {}
    for i, record in enumerate(records):
        keys = [('waveform', record.waveform_id), ('capture', record.capture_group_id)]
        if record.ilc_trajectory_id is not None:
            keys.append(('trajectory', record.ilc_trajectory_id))
        for key in keys:
            if key in seen:
                parent[find(i)] = find(seen[key])
            else:
                seen[key] = i
    groups = {}
    for i, record in enumerate(records):
        groups.setdefault(find(i), []).append(record.record_id)
    # Canonical ordering makes the split invariant to input record ordering.
    groups = sorted((sorted(g) for g in groups.values()), key=lambda g: tuple(g))
    result = {'status': 'unevaluated', 'reason': None, 'seed': seed,
              'independent_groups': len(groups), 'train': [], 'validation': [], 'test': []}
    if len(groups) < 3:
        result['reason'] = 'Insufficient independent waveform/capture groups for three-way generalization evaluation'
        return result
    order = np.random.default_rng(seed).permutation(len(groups))
    a = min(max(1, int(len(groups) * train)), len(groups) - 2)
    b = min(max(1, int(len(groups) * validation)), len(groups) - a - 1)
    for name, indices in zip(('train', 'validation', 'test'), (order[:a], order[a:a+b], order[a+b:])):
        result[name] = [record_id for i in indices for record_id in groups[i]]
    result['status'] = 'partitioned_not_scored'
    return result


def output_eligibility(output, candidate_drive):
    """Provenance gate only; does not calculate NMSE/ACLR or assert PA performance."""
    if output.role != 'observed_pa_output' or candidate_drive.role != 'drive':
        raise ValueError('Expected observed output and actual drive records')
    same_context = all(getattr(output, k) == getattr(candidate_drive, k) for k in
                       ('waveform_id', 'capture_group_id', 'operating_point_id'))
    if output.corresponding_drive_id != candidate_drive.record_id or not same_context:
        return {'status': 'unevaluated', 'reason': 'Output was not observed for this candidate drive'}
    if output.provenance == 'unevaluated' or output.provenance != candidate_drive.provenance:
        return {'status': 'unevaluated', 'reason': 'Missing or inconsistent source provenance'}
    return {'status': 'eligible_not_scored', 'provenance': output.provenance}
