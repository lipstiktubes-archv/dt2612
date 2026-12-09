"""Offline IQ metrics. No gain fitting, synchronization, RF calibration or I/O.

All arrays must already obey the recorded common alignment/calibration rule.
PSD is a two-sided periodogram in recorded amplitude units squared per Hz.
"""
from dataclasses import dataclass
import math
import numpy as np
from data_contract import IQRecord, output_eligibility
from dpd_common import integer


def _segment(record, interval):
    if not isinstance(record, IQRecord):
        raise ValueError('IQRecord required')
    if not isinstance(interval, tuple) or len(interval) != 2:
        raise ValueError('Explicit (start, stop) interval required')
    a, b = interval
    integer(a, 'start', 0)
    integer(b, 'stop')
    if not record.valid_start <= a < b <= record.valid_stop:
        raise ValueError('Interval is outside declared valid samples')
    if record.provenance == 'unevaluated':
        raise ValueError('Unevaluated source cannot be scored')
    return record.iq[a:b]


def _observed_pair(observed, drive, interval):
    if not isinstance(observed, IQRecord) or not isinstance(drive, IQRecord):
        raise ValueError('Observed and actual drive IQRecords required')
    eligibility = output_eligibility(observed, drive)
    if eligibility['status'] != 'eligible_not_scored':
        raise ValueError(eligibility['reason'])
    for key in ('sample_rate_hz', 'alignment_rule_id', 'alignment_basis'):
        if getattr(observed, key) != getattr(drive, key):
            raise ValueError(f'Common sample clock/alignment rule required: {key}; no implicit resampling or alignment')
    return _segment(observed, interval), _segment(drive, interval)


@dataclass(frozen=True)
class ComparisonSpec:
    target_record_id: str
    drive_record_id: str
    output_record_id: str
    valid_interval: tuple[int, int]


def nmse(target, observed, drive, *, comparison):
    """10log10(sum|observed-target|² / sum|target|²), no fitted gain/phase.

    Target IQ is the desired OUTPUT at the common reference plane, already scaled
    by the externally fixed rule. target_linear_gain metadata is never reapplied.
    Perfect equality gives -inf dB; zero target energy is unevaluated.
    """
    if not isinstance(comparison, ComparisonSpec) or not isinstance(target, IQRecord):
        raise ValueError('Explicit ComparisonSpec and target IQRecord required')
    if not isinstance(observed, IQRecord) or not isinstance(drive, IQRecord):
        raise ValueError('Observed and drive IQRecords required')
    if (comparison.target_record_id, comparison.drive_record_id, comparison.output_record_id) != (target.record_id, drive.record_id, observed.record_id):
        raise ValueError('Explicit target/drive/output correspondence mismatch')
    if len({target.record_id, drive.record_id, observed.record_id}) != 3 or target.role != 'target':
        raise ValueError('Distinct target, drive and output record IDs required')
    y, _ = _observed_pair(observed, drive, comparison.valid_interval)
    for key in ('waveform_id', 'capture_group_id', 'operating_point_id', 'provenance',
                'sample_rate_hz', 'units', 'reference_plane', 'alignment_rule_id',
                'alignment_basis', 'target_linear_gain'):
        if getattr(target, key) != getattr(observed, key):
            raise ValueError(f'Target/output {key} mismatch')
    x = _segment(target, comparison.valid_interval)
    try:
        with np.errstate(over='raise', invalid='raise', divide='raise'):
            reference_energy = float(np.sum(np.abs(x) ** 2))
            error_energy = float(np.sum(np.abs(y - x) ** 2))
    except FloatingPointError as exc:
        raise ValueError('NMSE numeric range exceeded; no signal scaling applied') from exc
    result = dict(status='evaluated', method='iq_energy_ratio', provenance=observed.provenance,
                  target_record_id=target.record_id, drive_record_id=drive.record_id,
                  output_record_id=observed.record_id, valid_interval=comparison.valid_interval,
                  sample_count=len(x), reference_energy=reference_energy, error_energy=error_energy,
                  nmse_db=None, reason=None, gain_fit=False)
    if reference_energy <= 0:
        result.update(status='unevaluated', reason='Zero target energy (or numeric underflow)')
    else:
        result['nmse_db'] = -math.inf if error_energy == 0 else 10 * (math.log10(error_energy) - math.log10(reference_energy))
    return result


def power_spectrum(record, *, valid_interval, nfft, window, center_hz, drive=None):
    """FFT periodogram |FFT(x*w)|²/(fs*sum(w²)); no detrend or one-sided factor.

    nfft >= valid length; zero padding is allowed, cropping is forbidden.
    Windows: rectangular or periodic Hann. Integral uses df=fs/nfft.
    center_hz is an explicit frequency-axis label, not a hardware tuning request.
    """
    x = _segment(record, valid_interval)
    if record.role == 'observed_pa_output':
        _observed_pair(record, drive, valid_interval)
    integer(nfft, 'nfft')
    if nfft < len(x) or window not in ('rectangular', 'hann_periodic'):
        raise ValueError('nfft must cover all valid samples; explicit supported window required')
    if isinstance(center_hz, bool) or not isinstance(center_hz, (int, float)) or not math.isfinite(center_hz):
        raise ValueError('Finite center frequency required')
    w = np.ones(len(x)) if window == 'rectangular' else np.hanning(len(x) + 1)[:-1]
    energy = float(np.sum(w ** 2))
    if energy == 0:
        raise ValueError('Zero-energy window')
    try:
        with np.errstate(over='raise', invalid='raise', divide='raise'):
            psd = np.fft.fftshift(np.abs(np.fft.fft(x * w, n=nfft)) ** 2 / (record.sample_rate_hz * energy))
    except FloatingPointError as exc:
        raise ValueError('PSD numeric range exceeded') from exc
    frequencies = np.fft.fftshift(np.fft.fftfreq(nfft, 1 / record.sample_rate_hz)) + center_hz
    df = record.sample_rate_hz / nfft
    if not np.all(np.isfinite(psd)) or not np.all(np.isfinite(frequencies)) or df <= 0:
        raise ValueError('Invalid FFT numerical result')
    return dict(status='evaluated', method='fft_periodogram_not_FSW', provenance=record.provenance,
                record_id=record.record_id, frequency_hz=frequencies, psd=psd,
                psd_units=f'({record.units})^2/Hz', sample_rate_hz=record.sample_rate_hz,
                valid_interval=valid_interval, sample_count=len(x), nfft=nfft, window=window,
                center_hz=center_hz, df_hz=df, integrated_power=float(np.sum(psd) * df),
                power_units=f'({record.units})^2', absolute_rf_power=False)


def _band(value, name, allow_none=False):
    if value is None and allow_none:
        return None
    if not isinstance(value, tuple) or len(value) != 2:
        raise ValueError(f'{name} must be an explicit (low_hz, high_hz) tuple')
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in value) or value[0] >= value[1]:
        raise ValueError(f'Invalid {name}')
    return value


def aclr(observed, drive, *, valid_interval, nfft, window, center_hz,
         observed_band_hz, main_band_hz, left_band_hz, right_band_hz):
    """Main/adjacent ratio in dB, independently per side, FFT bin-center integration.

    Each band is half-open [low, high). All frequencies use the same explicit axis.
    observed_band_hz declares verified capture coverage, not just ADC Nyquist span.
    None band metadata, missing coverage or no selected bins => unevaluated.
    """
    _observed_pair(observed, drive, valid_interval)
    ps = power_spectrum(observed, drive=drive, valid_interval=valid_interval,
                        nfft=nfft, window=window, center_hz=center_hz)
    coverage = _band(observed_band_hz, 'observed_band_hz', allow_none=True)
    bands = [_band(b, name, allow_none=True) for b, name in
             ((main_band_hz, 'main'), (left_band_hz, 'left'), (right_band_hz, 'right'))]
    main, left, right = bands
    if coverage is not None and (coverage[0] < center_hz - observed.sample_rate_hz / 2 or coverage[1] > center_hz + observed.sample_rate_hz / 2):
        raise ValueError('Declared coverage exceeds sampled Nyquist interval')
    if main and ((left and left[1] > main[0]) or (right and right[0] < main[1])):
        raise ValueError('Left/main/right bands must be ordered and nonoverlapping')

    def integrate(band):
        if coverage is None or band is None:
            return None, 'Missing integration band or observed-band metadata'
        if band[0] < coverage[0] or band[1] > coverage[1]:
            return None, 'Requested band is not fully observed'
        mask = (ps['frequency_hz'] >= band[0]) & (ps['frequency_hz'] < band[1])
        if not np.any(mask):
            return None, 'No FFT bin centers in integration band'
        return float(np.sum(ps['psd'][mask]) * ps['df_hz']), None

    main_power, main_reason = integrate(main)
    result = {k: ps[k] for k in ('method', 'provenance', 'sample_rate_hz', 'nfft', 'window', 'center_hz', 'df_hz', 'power_units', 'absolute_rf_power')}
    result.update(valid_interval=valid_interval, output_record_id=observed.record_id,
                  drive_record_id=drive.record_id, observed_band_hz=coverage,
                  integration='half-open bands, whole bins by bin center; rectangular band filter',
                  main_band_hz=main, main_power=main_power, main_reason=main_reason)
    for side, band in (('left', left), ('right', right)):
        adjacent_power, reason = integrate(band)
        reason = main_reason or reason
        if reason is None and (main_power <= 0 or adjacent_power <= 0):
            reason = 'Zero integrated power; ratio/noise floor not established'
        result[side] = dict(status='unevaluated' if reason else 'evaluated',
                            band_hz=band, adjacent_power=adjacent_power, reason=reason,
                            aclr_db=None if reason else 10 * (math.log10(main_power) - math.log10(adjacent_power)))
    return result


def am_data(drive, observed, *, valid_interval, zero_threshold, phase_policy):
    """Raw AM-AM and AM-PM, input=actual drive, output=corresponding observation.

    Phase difference is principal [-pi, pi), never unwrapped. Where either
    amplitude <= explicit threshold, phase is NaN and excluded by phase_valid.
    No sorting, averaging, gain fit or amplitude normalization is performed.
    """
    y, x = _observed_pair(observed, drive, valid_interval)
    if isinstance(zero_threshold, bool) or not isinstance(zero_threshold, (int, float)) or not math.isfinite(zero_threshold) or zero_threshold < 0:
        raise ValueError('Explicit finite nonnegative zero threshold required')
    if phase_policy != 'principal':
        raise ValueError('Only explicit principal phase [-pi, pi) is implemented')
    input_amplitude, output_amplitude = np.abs(x), np.abs(y)
    if not np.all(np.isfinite(input_amplitude)) or not np.all(np.isfinite(output_amplitude)):
        raise ValueError('AM numeric range exceeded')
    mask = (input_amplitude > zero_threshold) & (output_amplitude > zero_threshold)
    phase = np.full(len(x), np.nan)
    phase[mask] = (np.angle(y[mask]) - np.angle(x[mask]) + np.pi) % (2 * np.pi) - np.pi
    return dict(input_amplitude=input_amplitude, output_amplitude=output_amplitude,
                phase_difference_rad=phase, phase_valid=mask, excluded_phase_samples=int(np.sum(~mask)),
                phase_policy='principal [-pi, pi)', zero_threshold=zero_threshold,
                input_units=drive.units, output_units=observed.units, provenance=observed.provenance,
                method='raw_corresponding_iq_not_gain_fitted', valid_interval=valid_interval,
                drive_record_id=drive.record_id, output_record_id=observed.record_id)
