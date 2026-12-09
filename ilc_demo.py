"""Explicit linear toy assumptions only; not a PA update law or real teacher."""
import argparse
from dataclasses import replace
import json
from pathlib import Path
import numpy as np
from data_contract import IQRecord
from dpd_common import ExperimentConfig, DigitalLimits
from ilc import run_ilc, StopLatch


def toy_inputs(*, samples, sample_rate_hz, amplitude, seed):
    config = ExperimentConfig(samples, sample_rate_hz, samples, sample_rate_hz, seed)
    # Generated directly at the requested amplitude; never transforms an input file.
    x = amplitude * np.exp(2j * np.pi * 3 * np.arange(samples) / samples)
    target = IQRecord(record_id='toy-x-desired-output', role='target', iq=x,
        provenance='mock', waveform_id=f'toy-tone-{seed}', capture_group_id=f'toy-capture-{seed}',
        operating_point_id='toy-digital-only', sample_rate_hz=sample_rate_hz,
        units='digital_arbitrary', reference_plane='toy-common-plane', valid_start=0,
        valid_stop=samples, alignment_rule_id='identity-v1', alignment_basis='none',
        delay_samples=0, phase_rad=0, applied_gain=1, target_linear_gain=1,
        normalization_history=(), source_path='generated:complex-tone',
        source_format='in-memory-complex128', trigger_or_time=f'seed-{seed}')
    initial = replace(target, record_id='toy-initial-drive', role='drive',
                      iq=np.zeros(samples, dtype=complex), source_path='generated:zero-initial-drive')
    return config, target, initial


def linear_toy_callbacks(*, gain, step):
    """y=g*u, u_next=u+step*(x-y). Converges only if |1-step*g|<1."""
    if not np.isfinite(gain) or not np.isfinite(step) or abs(1 - step * gain) >= 1:
        raise ValueError('Toy demo requires explicitly contracting fixed step and linear gain')

    def measure(drive):
        return replace(drive, role='observed_pa_output', iq=gain * drive.iq,
                       record_id=drive.record_id + '-observation',
                       corresponding_drive_id=drive.record_id,
                       source_path=f'synthetic-linear-toy:gain={gain!r}')

    def update(target, drive, observed, iteration):
        return drive.iq + step * (target.iq - observed.iq)

    return measure, update


def run_demo(*, output_dir, samples=128, sample_rate_hz=1e6, amplitude=0.1,
             seed=2026, gain=0.8+0.2j, step=0.5, max_iterations=64,
             max_seconds=30.0, max_observations=64, observation_cost=1.0,
             max_observation_cost=64.0, tolerance_mse=1e-14,
             worsening_factor=1.01, peak_limit=0.5, rms_limit=0.3,
             selection='best_observed'):
    config, target, initial = toy_inputs(samples=samples, sample_rate_hz=sample_rate_hz,
                                        amplitude=amplitude, seed=seed)
    measure, update = linear_toy_callbacks(gain=gain, step=step)
    result = run_ilc(target=target, initial_drive=initial, measure=measure, update=update,
        config=config, limits=DigitalLimits(peak_limit, rms_limit), max_iterations=max_iterations,
        max_seconds=max_seconds, max_observations=max_observations, observation_cost=observation_cost,
        max_observation_cost=max_observation_cost, tolerance_mse=tolerance_mse,
        worsening_factor=worsening_factor, selection=selection, latch=StopLatch(),
        stop_requested=lambda: False, output_dir=output_dir,
        update_rule_id=f'TOY-ONLY:y=({gain!r})*u;u_next=u+({step!r})*(x-y)')
    if result.status == 'converged' and result.selected_drive is not None:
        # Actual selected observed drive, never desired output x as a teacher substitute.
        expected = target.iq / gain
        np.testing.assert_allclose(result.selected_drive.iq, expected, atol=2e-6, rtol=0)
        assert result.selected_drive.role == 'drive'
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--samples', type=int, default=128)
    args = parser.parse_args()
    result = run_demo(output_dir=args.output_dir, samples=args.samples)
    print(json.dumps(dict(status=result.status, reason=result.reason,
        trajectory_id=result.trajectory_id, mode='mock', measured=False,
        measurement_attempts=result.measurement_attempts, elapsed_seconds=result.elapsed_seconds,
        selected_drive_id=getattr(result.selected_drive, 'record_id', None),
        history_path=result.history_path), indent=2))
    if result.status != 'converged':
        raise SystemExit(1)


if __name__ == '__main__':
    main()
