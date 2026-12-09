"""Deterministic analytical SYNTHETIC fixture, not a trained or measured PA model."""
import numpy as np
from data_contract import IQRecord
from metrics import ComparisonSpec, nmse, aclr
from plots import plot_power_spectrum, plot_am_am, plot_am_pm


def run_synthetic_metrics_demo(config, metadata, settings, output_dir):
    n = config.tx_samples
    if config.acquisition_samples != n or config.acquisition_sample_rate_hz != config.tx_sample_rate_hz:
        raise ValueError('Analytical fixture requires matching rate and length')
    indices = np.arange(n)
    x = sum(amplitude * np.exp(2j * np.pi * tone_bin * indices / n)
            for tone_bin, amplitude in zip(settings['tone_bins'], settings['tone_amplitudes'], strict=True))
    # This is explicit fixture synthesis, NOT gain fitting or scaling acquired data.
    y = settings['amplitude_gain'] * np.exp(1j * settings['phase_shift_rad']) * x
    record_metadata = dict(metadata, waveform_id='synthetic-metrics-fixture',
                           capture_group_id='synthetic-metrics-group',
                           provenance='mock', source_format='analytical complex128 fixture')
    target = IQRecord(record_id='metrics-target', role='target', iq=x,
                      source_path='synthetic://analytical-target', **record_metadata)
    drive = IQRecord(record_id='metrics-drive', role='drive', iq=x,
                     source_path='synthetic://analytical-drive', **record_metadata)
    observed = IQRecord(record_id='metrics-output', role='observed_pa_output', iq=y,
                        corresponding_drive_id=drive.record_id,
                        source_path='synthetic://analytical-output-not-PA-measurement', **record_metadata)
    interval = settings['valid_interval']
    comparison = ComparisonSpec(target.record_id, drive.record_id, observed.record_id, interval)
    nmse_result = nmse(target, observed, drive, comparison=comparison)
    expected_nmse = 10 * np.log10(abs(settings['amplitude_gain'] * np.exp(1j * settings['phase_shift_rad']) - 1) ** 2)
    np.testing.assert_allclose(nmse_result['nmse_db'], expected_nmse)
    spectrum_args = {key: settings[key] for key in ('nfft', 'window', 'center_hz')}
    aclr_args = {key: settings[key] for key in ('observed_band_hz', 'main_band_hz', 'left_band_hz', 'right_band_hz')}
    aclr_result = aclr(observed, drive, valid_interval=interval, **spectrum_args, **aclr_args)
    spectrum_ax, spectrum = plot_power_spectrum(observed, drive=drive, valid_interval=interval, **spectrum_args)
    amplitude_ax, amplitude = plot_am_am(drive, observed, valid_interval=interval)
    phase_ax, phase = plot_am_pm(drive, observed, valid_interval=interval,
                                zero_threshold=settings['zero_threshold'], phase_policy=settings['phase_policy'])
    figures = [spectrum_ax.figure, amplitude_ax.figure, phase_ax.figure]
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, figure in zip(('power_spectrum', 'am_am', 'am_pm'), figures):
        path = output_dir / f'synthetic_{name}.png'
        figure.savefig(path)
        paths.append(str(path.resolve()))
    partial = aclr(observed, drive, valid_interval=interval, **spectrum_args,
                   **(aclr_args | {'observed_band_hz': settings['partial_observed_band_hz']}))
    summary = dict(source='ANALYTICAL SYNTHETIC FIXTURE / MOCK / NOT PA MEASUREMENT',
                   nmse=nmse_result, expected_nmse_db=float(expected_nmse), aclr=aclr_result,
                   missing_band_example=partial, integrated_digital_power=spectrum['integrated_power'],
                   psd_units=spectrum['psd_units'], am_gain_fixture=settings['amplitude_gain'],
                   am_phase_fixture_rad=settings['phase_shift_rad'],
                   phase_valid_count=int(np.sum(phase['phase_valid'])),
                   phase_excluded_count=phase['excluded_phase_samples'], plot_paths=paths,
                   generalization='unevaluated: one synthetic waveform; metrics are fixture diagnostics only')
    return summary, figures
