"""Offline fixed delay/constant-complex-gain reference-plane conversion.

Convention: observed[n + lag] = forward_gain * reference[n]. Positive lag
means observed is late. Fit uses only a declared calibration/train pilot; apply
never estimates anything. Outputs are cropped to real common samples, not rolled
or padded. This is NOT a transmit scaling operation or a PA teacher generator.
"""
from dataclasses import asdict, dataclass, replace
import json
from pathlib import Path
import math
import numpy as np
from data_contract import IQRecord, output_eligibility
from dpd_common import integer, positive, validate_iq


class AmbiguousAlignment(ValueError):
    """No unique alignment within the declared pilot/lag experiment."""


def _signed_integer(value, name):
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, (int, np.integer)):
        raise ValueError(f'{name} must be an integer')
    return int(value)


def _interval(value, name):
    if not isinstance(value, tuple) or len(value) != 2:
        raise ValueError(f'Explicit {name} tuple required')
    a, b = (_signed_integer(v, name) for v in value)
    if a >= b:
        raise ValueError(f'Empty/reversed {name}')
    return a, b


def _raw(record):
    if not isinstance(record, IQRecord):
        raise ValueError('IQRecord required')
    validate_iq(record.iq)  # Owned numpy buffers can have been mutated since construction.
    if (record.alignment_basis != 'none' or record.delay_samples != 0
            or record.phase_rad != 0 or record.applied_gain != 1):
        raise ValueError('Only raw identity time/phase/gain records accepted; no double correction')
    if record.provenance != 'mock':
        raise ValueError('This implementation is executable for synthetic mock records only')


def _pair(reference, observed):
    for record in (reference, observed):
        _raw(record)
    if reference.role != 'target' or observed.role != 'observed_pa_output':
        raise ValueError('Reference target and observed_pa_output required')
    if reference.record_id == observed.record_id:
        raise ValueError('Distinct raw IDs required')
    for key in ('sample_rate_hz', 'target_linear_gain', 'provenance', 'waveform_id',
                'capture_group_id', 'operating_point_id', 'ilc_trajectory_id'):
        if getattr(reference, key) != getattr(observed, key):
            raise ValueError(f'Raw pair mismatch: {key}')
    if reference.iq.size != observed.iq.size:
        raise ValueError('Equal raw lengths required; no implicit resampling')


@dataclass(frozen=True)
class AlignmentManifest:
    manifest_id: str
    basis: str
    reference_id: str
    observation_id: str
    reference_source: str
    observation_source: str
    sample_rate_hz: float
    samples: int
    pilot: tuple[int, int]
    allowed_lags: tuple[int, int]  # inclusive
    lag_samples: float
    forward_gain_real: float
    forward_gain_imag: float
    reference_units: str
    reference_plane: str
    observation_units: str
    observation_plane: str
    target_linear_gain: float
    min_samples: int
    min_abs_gain: float
    min_correlation: float
    ambiguity_tolerance: float
    lag_scores: tuple[tuple[int, float], ...]
    version: str = 'fixed-integer-complex-v1'
    fractional_bandwidth: float | None = None  # two-sided |f| bound, cycles/sample
    integer_lag_samples: int | None = None
    fractional_lag_samples: float = 0.0  # lag = integer + fraction; [-0.5, 0.5)
    interpolation_method: str = 'none'
    interpolation_taps: int = 1
    kaiser_beta: float = 8.6
    delay_tolerance_samples: float = 1e-7
    max_amplitude_error: float = 5e-5
    max_phase_error_rad: float = 5e-5
    max_out_of_band_energy: float = 1e-3
    response_amplitude_error: float = 0.0
    response_phase_error_rad: float = 0.0
    refined_correlation: float = 1.0
    estimator: str = 'integer-normalized-correlation'
    fractional_grid_step_samples: float = 0.125
    boundary_margin_samples: float = 1e-4
    common_mask_policy: str = 'intersection-reference-drive-real-observation-support'
    response_grid_points: int = 4097

    def __post_init__(self):
        fractional = self.version == 'fixed-fractional-complex-v2'
        if self.version not in ('fixed-integer-complex-v1', 'fixed-fractional-complex-v2') or self.basis not in ('calibration', 'train'):
            raise ValueError('Fixed calibration/train manifest required')
        for name in ('manifest_id', 'reference_id', 'observation_id', 'reference_source',
                     'observation_source', 'reference_units', 'reference_plane',
                     'observation_units', 'observation_plane'):
            if not isinstance(getattr(self, name), str) or not getattr(self, name).strip():
                raise ValueError(f'Explicit {name} required')
        positive(self.sample_rate_hz, 'sample_rate_hz')
        positive(self.target_linear_gain, 'target_linear_gain')
        integer(self.samples, 'samples')
        integer(self.min_samples, 'min_samples', 4)
        positive(self.min_abs_gain, 'min_abs_gain')
        positive(self.ambiguity_tolerance, 'ambiguity_tolerance')
        if not 0 < self.min_correlation <= 1 or self.ambiguity_tolerance >= 1:
            raise ValueError('Correlation threshold/tolerance out of range')
        a, b = _interval(self.pilot, 'pilot')
        if a < 0 or b > self.samples or b - a < self.min_samples:
            raise ValueError('Pilot is outside raw context or too short')
        if not isinstance(self.allowed_lags, tuple) or len(self.allowed_lags) != 2:
            raise ValueError('Inclusive allowed_lags tuple required')
        lo, hi = (_signed_integer(v, 'lag') for v in self.allowed_lags)
        if fractional:
            lag = self.lag_samples
            if not math.isfinite(lag):
                raise ValueError('Nonfinite delay')
            center = _signed_integer(self.integer_lag_samples, 'integer_lag_samples')
            if (not -0.5 <= self.fractional_lag_samples < 0.5
                    or abs(lag-center-self.fractional_lag_samples) > 1e-12):
                raise ValueError('Invalid integer/fraction decomposition')
            _bandwidth(self.fractional_bandwidth)
            if (self.interpolation_method != 'kaiser-windowed-sinc' or self.interpolation_taps != 65
                    or self.kaiser_beta != 8.6 or self.response_grid_points != 4097
                    or self.estimator != 'integer-and-eighth-grid-all-local-minima-golden-section'
                    or self.fractional_grid_step_samples != 0.125 or self.boundary_margin_samples != 1e-4):
                raise ValueError('Unsupported interpolation configuration')
            for name in ('delay_tolerance_samples', 'max_amplitude_error', 'max_phase_error_rad',
                         'max_out_of_band_energy'):
                positive(getattr(self, name), name)
            if (self.delay_tolerance_samples != 1e-7 or self.max_amplitude_error != 5e-5
                    or self.max_phase_error_rad != 5e-5 or self.max_out_of_band_energy != 1e-3):
                raise ValueError('Unsupported tolerance configuration')
            response = interpolation_response(self.fractional_lag_samples, bandwidth=self.fractional_bandwidth)
            for stored, measured, limit in ((self.response_amplitude_error, response['max_amplitude_error'], self.max_amplitude_error),
                                            (self.response_phase_error_rad, response['max_phase_error_rad'], self.max_phase_error_rad)):
                if not math.isfinite(stored) or stored < 0 or stored > limit or abs(stored-measured) > 1e-12:
                    raise ValueError('Invalid interpolation response audit')
            if (not lo < lag < hi or not math.isfinite(self.refined_correlation)
                    or not self.min_correlation <= self.refined_correlation <= 1
                    or a + lo - 32 < 0 or b + hi + 32 > self.samples):
                raise ValueError('Fractional delay boundary/context/quality failure')
        else:
            lag = _signed_integer(self.lag_samples, 'lag_samples')
            if (self.fractional_bandwidth is not None or self.interpolation_method != 'none'
                    or self.interpolation_taps != 1 or self.fractional_lag_samples != 0
                    or self.integer_lag_samples is not None):
                raise ValueError('Integer v1 cannot contain fractional configuration')
        if lo > hi or not lo <= lag <= hi or a + lo < 0 or b + hi > self.samples:
            raise ValueError('Lag/pilot outside allowed raw context')
        if self.common_mask_policy != 'intersection-reference-drive-real-observation-support':
            raise ValueError('Unsupported common valid mask policy')
        if not math.isfinite(abs(self.forward_gain)) or abs(self.forward_gain) < self.min_abs_gain:
            raise ValueError('Nonfinite or near-zero complex gain')
        if len(self.lag_scores) != hi - lo + 1:
            raise ValueError('Manifest must retain every allowed lag score')
        for expected, (actual, score) in zip(range(lo, hi + 1), self.lag_scores):
            if actual != expected or not math.isfinite(score) or not 0 <= score <= 1:
                raise ValueError('Invalid lag scores')

    @property
    def forward_gain(self):
        return complex(self.forward_gain_real, self.forward_gain_imag)

    @property
    def correction(self):
        return 1 / self.forward_gain

    @property
    def rule_id(self):
        return f'{self.version}:{self.manifest_id}'


def _energy(x):
    value = float(np.vdot(x, x).real)
    if not math.isfinite(value) or value <= 0:
        raise ValueError('Zero energy or nonfinite numeric range')
    return value


def _correlation(x, y):
    with np.errstate(over='raise', invalid='raise', divide='raise'):
        value = float(abs(np.vdot(x / math.sqrt(_energy(x)), y / math.sqrt(_energy(y)))))
    if not math.isfinite(value):
        raise ValueError('Nonfinite correlation')
    return min(1.0, value)


def fit_calibration(reference, observed, *, manifest_id, basis, pilot, allowed_lags,
                    min_samples, min_abs_gain, min_correlation, ambiguity_tolerance,
                    fractional_bandwidth=None):
    """Fit ONLY the explicit [start, stop) reference pilot, inclusive allowed lags.

    basis is the caller's explicit partition declaration (calibration or train),
    never inferred from IQ. Validation/test are rejected, not optimized. Every
    lag uses the same reference pilot length; all shifted windows must be valid.
    Low peak correlation rejects an unsupported lag/constant-gain assumption;
    it cannot prove the true delay is in range for arbitrary noisy signals.

    fractional_bandwidth=None preserves integer v1. Explicit 0 < bandwidth <= .30
    (cycles/sample, |f| bound) enables v2: 65-tap Kaiser sinc, 32 real context
    samples each side, all-basin 1/8 grid plus 1e-7 golden refinement. Endpoints
    within 1e-4 samples are rejected. The Hann energy bandwidth gate is not a
    mathematical certificate of bandlimiting; callers must declare honest bands.
    입력은 같은 Hz clock의 raw complex IQRecord(N,) 두 개이며 pilot/lag는
    원 표본 index/샘플 단위입니다. 반환 AlignmentManifest는 delay·complex gain·
    단위·기준면·FIR 응답을 동결합니다. PA-bypass 측정경로 교정이라면 PA gain을
    pilot에 섞지 마세요. 파일/장비 부작용은 없고 저장은 save_manifest로 분리합니다.
    """
    if basis not in ('calibration', 'train'):
        raise ValueError('Fitting validation/test or candidate-specific targets is forbidden')
    _pair(reference, observed)
    a, b = _interval(pilot, 'pilot')
    integer(min_samples, 'min_samples', 4)
    positive(min_abs_gain, 'min_abs_gain')
    positive(ambiguity_tolerance, 'ambiguity_tolerance')
    if not 0 < min_correlation <= 1 or ambiguity_tolerance >= 1:
        raise ValueError('Correlation threshold/tolerance out of range')
    if not isinstance(allowed_lags, tuple) or len(allowed_lags) != 2:
        raise ValueError('Inclusive allowed_lags tuple required')
    lo, hi = (_signed_integer(v, 'lag') for v in allowed_lags)
    if (lo > hi or b - a < min_samples or a < reference.valid_start
            or b > reference.valid_stop or a + lo < observed.valid_start
            or b + hi > observed.valid_stop):
        raise ValueError('Pilot/allowed lag outside valid context or too short')
    x = reference.iq[a:b]
    _energy(x)
    # Reject tone/exponential and repeated pilot contexts even if the allowed
    # range happens to contain only one of their indistinguishable peaks.
    for shift in range(1, (b - a) // 2 + 1):
        if len(x) - shift >= min_samples and _correlation(x[:-shift], x[shift:]) >= 1 - ambiguity_tolerance:
            raise AmbiguousAlignment('Ambiguous constant/tone/repeated pilot')
    if fractional_bandwidth is not None:
        return _fit_fractional(reference, observed, manifest_id=manifest_id, basis=basis,
            pilot=(a, b), allowed_lags=(lo, hi), min_samples=min_samples,
            min_abs_gain=min_abs_gain, min_correlation=min_correlation,
            ambiguity_tolerance=ambiguity_tolerance, bandwidth=fractional_bandwidth)
    scores = tuple((lag, _correlation(x, observed.iq[a+lag:b+lag])) for lag in range(lo, hi+1))
    peak = max(score for _, score in scores)
    winners = [lag for lag, score in scores if peak - score <= ambiguity_tolerance]
    if len(winners) != 1:
        raise AmbiguousAlignment('Ambiguous correlation peak tie')
    if peak < min_correlation:
        raise ValueError('No supported alignment inside allowed lag range')
    lag = winners[0]
    with np.errstate(over='raise', invalid='raise', divide='raise'):
        gain = complex(np.vdot(x, observed.iq[a+lag:b+lag]) / _energy(x))
    return AlignmentManifest(manifest_id, basis, reference.record_id, observed.record_id,
        reference.source_path, observed.source_path, reference.sample_rate_hz, reference.iq.size,
        (a, b), (lo, hi), lag, gain.real, gain.imag, reference.units, reference.reference_plane,
        observed.units, observed.reference_plane, reference.target_linear_gain,
        min_samples, min_abs_gain, min_correlation, ambiguity_tolerance, scores)


def _bandwidth(value):
    positive(value, 'fractional_bandwidth')
    if value > 0.30:
        raise ValueError('Unsupported bandwidth: require |f| <= 0.30 cycles/sample')


def _kernel(fraction):
    offsets = np.arange(-32, 33)
    weights = np.sinc(fraction-offsets)*np.kaiser(65, 8.6)
    return weights/weights.sum()  # exact DC; finite, real, noncausal FIR


def interpolation_response(fraction, *, bandwidth):
    """Measured FIR response on 4097 frequencies, not a full-band guarantee.

    Interpolation sum h[k] y[n+integer+k] ideally advances by fraction.
    Remove exp(+j*2*pi*f*fraction) to report residual amplitude/phase error.
    """
    _bandwidth(bandwidth)
    if not math.isfinite(fraction) or not -0.5 <= fraction <= 0.5:
        raise ValueError('Unsupported fractional component')
    f = np.linspace(-bandwidth, bandwidth, 4097)
    h = _kernel(fraction)
    response = np.exp(2j*np.pi*np.outer(f, np.arange(-32,33))) @ h
    error = response*np.exp(-2j*np.pi*f*fraction)
    return dict(max_amplitude_error=float(np.max(np.abs(np.abs(error)-1))),
                max_phase_error_rad=float(np.max(np.abs(np.angle(error)))),
                frequency_grid_points=4097, bandwidth_cycles_per_sample=bandwidth)


def _check_band(x, bandwidth):
    # Finite-record Hann spectral quality gate, not a proof of strict bandlimiting.
    # No FFT is used to shift or synthesize samples; no zero-filled IQ is scored.
    if len(x) < 64:
        raise ValueError('Fractional bandwidth check requires at least 64 real samples')
    power = abs(np.fft.fft(x*np.hanning(len(x))))**2
    frequencies = np.fft.fftfreq(len(x))
    total = float(power.sum())
    if not math.isfinite(total) or total <= 0:
        raise ValueError('Invalid band energy')
    outside = float(power[abs(frequencies) > bandwidth].sum()/total)
    if outside > 1e-3:
        raise ValueError('Unsupported signal bandwidth (Hann out-of-band energy)')
    return outside


def _interpolate(iq, start, stop, lag):
    center = int(math.floor(lag+0.5))
    fraction = lag-center
    left, right = start+center-32, stop+center+32
    if left < 0 or right > len(iq):
        raise ValueError('Interpolation requires real finite-support context')
    windows = np.lib.stride_tricks.sliding_window_view(iq[left:right], 65)
    return np.einsum('ij,j->i', windows, _kernel(fraction))


def _fit_fractional(reference, observed, *, manifest_id, basis, pilot, allowed_lags,
                    min_samples, min_abs_gain, min_correlation, ambiguity_tolerance, bandwidth):
    _bandwidth(bandwidth)
    a, b = pilot
    lo, hi = allowed_lags
    if lo >= hi or a+lo-32 < observed.valid_start or b+hi+32 > observed.valid_stop:
        raise ValueError('Insufficient fractional search/filter context')
    x = reference.iq[a:b]
    _check_band(x, bandwidth)
    _check_band(observed.iq[a+lo-32:b+hi+32], bandwidth)
    energy = _energy(x)
    def evaluate(delay):
        y = _interpolate(observed.iq, a, b, delay)
        gain = complex(np.vdot(x,y)/energy)
        # Residual objective avoids 1-correlation cancellation near perfect fit.
        loss = float(np.vdot(y-gain*x,y-gain*x).real/_energy(y))
        return loss, gain
    scores = tuple((lag, _correlation(x, observed.iq[a+lag:b+lag])) for lag in range(lo,hi+1))
    # Coarse integer scores retained, then 1/8-sample coverage of EVERY basin.
    # Do not silently choose just one integer peak in a narrow-band pilot.
    grid = np.linspace(lo, hi, (hi-lo)*8+1)
    losses = [evaluate(float(t))[0] for t in grid]
    candidates = [(float(grid[0]), losses[0]), (float(grid[-1]), losses[-1])]
    for i in range(1,len(grid)-1):
        if losses[i] > losses[i-1] or losses[i] > losses[i+1]:
            continue
        left, right = float(grid[i-1]), float(grid[i+1])
        # Deterministic golden-section minimization, absolute delay bracket 1e-7.
        ratio = (math.sqrt(5)-1)/2
        c, d = right-ratio*(right-left), left+ratio*(right-left)
        fc, fd = evaluate(c)[0], evaluate(d)[0]
        while right-left > 1e-7:
            if fc < fd:
                right, d, fd = d, c, fc
                c = right-ratio*(right-left)
                fc = evaluate(c)[0]
            else:
                left, c, fc = c, d, fd
                d = left+ratio*(right-left)
                fd = evaluate(d)[0]
        delay = (left+right)/2
        candidates.append((delay, evaluate(delay)[0]))
    candidates.sort(key=lambda row: row[1])
    lag, loss = candidates[0]
    correlation = math.sqrt(max(0.0,1-loss))
    if lag-lo <= 1e-4 or hi-lag <= 1e-4:
        raise ValueError('Delay search boundary reached')
    if correlation < min_correlation:
        raise ValueError('Low fractional correlation inside allowed range')
    for alternative, alternative_loss in candidates[1:]:
        if abs(alternative-lag) > 0.25 and correlation-math.sqrt(max(0,1-alternative_loss)) <= ambiguity_tolerance:
            raise AmbiguousAlignment('Ambiguous fractional correlation peak tie')
    gain = evaluate(lag)[1]
    center = int(math.floor(lag+0.5))
    response = interpolation_response(lag-center, bandwidth=bandwidth)
    return AlignmentManifest(manifest_id, basis, reference.record_id, observed.record_id,
        reference.source_path, observed.source_path, reference.sample_rate_hz, reference.iq.size,
        pilot, allowed_lags, lag, gain.real, gain.imag, reference.units, reference.reference_plane,
        observed.units, observed.reference_plane, reference.target_linear_gain,
        min_samples, min_abs_gain, min_correlation, ambiguity_tolerance, scores,
        version='fixed-fractional-complex-v2', fractional_bandwidth=bandwidth,
        integer_lag_samples=center, fractional_lag_samples=lag-center,
        interpolation_method='kaiser-windowed-sinc', interpolation_taps=65,
        estimator='integer-and-eighth-grid-all-local-minima-golden-section',
        response_amplitude_error=response['max_amplitude_error'],
        response_phase_error_rad=response['max_phase_error_rad'], refined_correlation=correlation)


def save_manifest(manifest, path):
    Path(path).write_text(json.dumps(asdict(manifest), indent=2, allow_nan=False) + '\n')


def load_manifest(path):
    fields = json.loads(Path(path).read_text())
    for key in ('pilot', 'allowed_lags'):
        fields[key] = tuple(fields[key])
    fields['lag_scores'] = tuple(tuple(row) for row in fields['lag_scores'])
    return AlignmentManifest(**fields)


@dataclass(frozen=True)
class AlignedPair:
    target: IQRecord
    observed: IQRecord
    drive: IQRecord
    audit: dict


def apply(manifest, reference, observed, drive, *, output_id_prefix):
    """Apply a frozen manifest without looking at any target error/statistic.

    Raw reference/drive use the reference time grid; only observation is shifted
    and divided by forward_gain. All three are cropped to their shared REAL
    interval. IQRecord.delay_samples records removed observation lag;
    phase_rad/applied_gain record the applied correction, not the forward gain.
    """
    if not isinstance(manifest, AlignmentManifest):
        raise ValueError('Frozen AlignmentManifest required')
    _pair(reference, observed)
    _raw(drive)
    if output_eligibility(observed, drive)['status'] != 'eligible_not_scored':
        raise ValueError('Observation must identify the actual raw drive')
    if len({r.record_id for r in (reference, observed, drive)}) != 3:
        raise ValueError('Distinct raw reference/observation/drive IDs required')
    if (reference.iq.size != manifest.samples or drive.iq.size != manifest.samples
            or reference.sample_rate_hz != manifest.sample_rate_hz
            or drive.sample_rate_hz != manifest.sample_rate_hz):
        raise ValueError('Manifest rate/length mismatch')
    for record, units, plane in ((reference, manifest.reference_units, manifest.reference_plane),
                                (drive, manifest.reference_units, manifest.reference_plane),
                                (observed, manifest.observation_units, manifest.observation_plane)):
        if (record.units != units or record.reference_plane != plane
                or record.target_linear_gain != manifest.target_linear_gain
                or record.provenance != reference.provenance
                or record.ilc_trajectory_id != reference.ilc_trajectory_id):
            raise ValueError('Manifest units/reference-plane/gain/provenance mismatch')
    if not isinstance(output_id_prefix, str) or not output_id_prefix.strip():
        raise ValueError('Explicit output_id_prefix required')
    ids = [f'{output_id_prefix}-{role}' for role in ('target', 'observation', 'drive')]
    if set(ids) & {r.record_id for r in (reference, observed, drive)}:
        raise ValueError('Aligned IDs must differ from raw IDs')
    lag = manifest.lag_samples
    fractional = manifest.version == 'fixed-fractional-complex-v2'
    center = manifest.integer_lag_samples if fractional else lag
    radius = 32 if fractional else 0
    a = max(reference.valid_start, drive.valid_start, observed.valid_start - center + radius)
    b = min(reference.valid_stop, drive.valid_stop, observed.valid_stop - center - radius)
    if b - a < manifest.min_samples:
        raise ValueError('Common valid context too short')
    correction = manifest.correction
    with np.errstate(over='raise', invalid='raise', divide='raise'):
        if fractional:
            out_of_band = _check_band(observed.iq[a+center-radius:b+center+radius], manifest.fractional_bandwidth)
            iq = validate_iq(_interpolate(observed.iq, a, b, lag)*correction)
        else:
            iq = validate_iq(observed.iq[a+lag:b+lag] * correction)
    support_start, support_stop = a+center-radius, b+center+radius
    audit = dict(manifest=asdict(manifest), operation='offline reference-plane conversion; NOT RF TX scaling',
        index_convention='raw_observation_index = raw_reference_index + lag_samples',
        output_index_to_raw_reference_offset=a, reference_interval=[a, b],
        observation_interval=[support_start, support_stop], output_valid_interval=[0, b-a],
        excluded_reference=[[0, a], [b, reference.iq.size]],
        excluded_observation=[[0, support_start], [support_stop, observed.iq.size]],
        forward_gain=[manifest.forward_gain_real, manifest.forward_gain_imag],
        applied_complex_correction=[correction.real, correction.imag],
        applied_amplitude_gain=abs(correction), applied_phase_rad=float(np.angle(correction)),
        sources={r.role: dict(record_id=r.record_id, path=r.source_path, format=r.source_format,
            units=r.units, reference_plane=r.reference_plane, valid_interval=[r.valid_start, r.valid_stop],
            normalization_history=r.normalization_history) for r in (reference, observed, drive)})
    audit['common_valid_mask'] = dict(representation='contiguous-half-open', reference_interval=[a,b],
        output_interval=[0,b-a], all_three_records=True, padding=False, periodic_extension=False)
    if fractional:
        audit.update(index_convention='y(n+lag)=g*x(n); lag=integer+fraction; integer=floor(lag+0.5)',
            interpolation=dict(method=manifest.interpolation_method, taps=manifest.interpolation_taps,
                kaiser_beta=manifest.kaiser_beta, coefficients=_kernel(manifest.fractional_lag_samples).tolist(),
                sample_offsets=list(range(-32,33)), integer_lag=center,
                fraction=manifest.fractional_lag_samples, real_context_radius_each_side=32,
                noncausal_offline=True, extra_streaming_latency_samples=32,
                response=interpolation_response(manifest.fractional_lag_samples, bandwidth=manifest.fractional_bandwidth)),
            bandwidth_gate=dict(method='finite-record Hann FFT energy; quality gate not bandlimit proof',
                observation_out_of_band_fraction=out_of_band, maximum=manifest.max_out_of_band_energy),
            observation_center_interval=[a+center,b+center],
            ideal_observation_coordinates=[a+lag,b+lag])
    common = dict(valid_start=0, valid_stop=b-a, alignment_rule_id=manifest.rule_id,
                  alignment_basis=manifest.basis)
    history = json.dumps(dict(alignment=manifest.rule_id, reference_interval=[a, b],
        observation_interval=[support_start, support_stop], operation=audit['operation']), sort_keys=True)
    target = replace(reference, iq=reference.iq[a:b], record_id=ids[0],
                     normalization_history=reference.normalization_history + (history,), **common)
    aligned_drive = replace(drive, iq=drive.iq[a:b], record_id=ids[2],
                            normalization_history=drive.normalization_history + (history,), **common)
    output = replace(observed, iq=iq, record_id=ids[1], corresponding_drive_id=aligned_drive.record_id,
        units=manifest.reference_units, reference_plane=manifest.reference_plane,
        delay_samples=lag, phase_rad=float(np.angle(correction)), applied_gain=abs(correction),
        normalization_history=observed.normalization_history + (history,), **common)
    return AlignedPair(target, output, aligned_drive, audit)
