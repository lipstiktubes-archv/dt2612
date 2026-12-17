"""Pure finite FIR response contract extracted unchanged from alignment.

No delay estimator, gain removal, DPD target or equipment dependencies.
"""
import math
import numpy as np
from pa_common import positive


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
