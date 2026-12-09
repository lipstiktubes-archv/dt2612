"""Independent Matplotlib views of offline metrics; never calls show() or changes IQ."""
import numpy as np
from metrics import power_spectrum, am_data


def _axes(ax):
    if ax is None:
        import matplotlib.pyplot as plt
        _, ax = plt.subplots()
    return ax


def plot_power_spectrum(record, *, valid_interval, nfft, window, center_hz, drive=None, ax=None):
    data = power_spectrum(record, drive=drive, valid_interval=valid_interval,
                          nfft=nfft, window=window, center_hz=center_hz)
    ax = _axes(ax)
    # Zero bins are -inf (not a fabricated display noise floor).
    with np.errstate(divide='ignore'):
        db = 10 * np.log10(data['psd'])
    ax.plot(data['frequency_hz'], db)
    ax.set(xlabel='Frequency (Hz)', ylabel=f"PSD (dB re 1 {data['psd_units']})",
           title=f"Power Spectrum | {data['provenance']} | FFT estimate, not FSW")
    ax.grid(True)
    return ax, data


def plot_am_am(drive, observed, *, valid_interval, ax=None):
    # AM-AM includes zero-amplitude points; phase settings do not alter amplitudes.
    data = am_data(drive, observed, valid_interval=valid_interval, zero_threshold=0, phase_policy='principal')
    ax = _axes(ax)
    ax.scatter(data['input_amplitude'], data['output_amplitude'], s=8)
    ax.set(xlabel=f"Actual drive amplitude ({data['input_units']})",
           ylabel=f"Observed amplitude ({data['output_units']})",
           title=f"AM-AM | {data['provenance']} | no gain fit")
    ax.grid(True)
    return ax, data


def plot_am_pm(drive, observed, *, valid_interval, zero_threshold, phase_policy, ax=None):
    data = am_data(drive, observed, valid_interval=valid_interval,
                   zero_threshold=zero_threshold, phase_policy=phase_policy)
    ax = _axes(ax)
    mask = data['phase_valid']
    ax.scatter(data['input_amplitude'][mask], np.degrees(data['phase_difference_rad'][mask]), s=8)
    ax.set(xlabel=f"Actual drive amplitude ({data['input_units']})",
           ylabel='Output - drive phase (degrees, [-180, 180))',
           title=f"AM-PM | {data['provenance']} | excluded={data['excluded_phase_samples']}")
    ax.grid(True)
    return ax, data
