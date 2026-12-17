"""Small explicitly SYNTHETIC PA sources for offline API/Notebook verification."""
from pathlib import Path
import numpy as np
from pa_common import BinFormat, integer
from pa_waveform_io import Waveform, write_bin


def synthetic_sources(directory, *, seed, samples=512):
    """Create one independent synthetic u/y file pair plus editable declarations.

    Known causal nonlinear memory PA: y[n]=(1.8+.3j)u[n]-(.7-.2j)u[n]|u[n]|²
    +(.12+.08j)u[n-1]. Not measured data or an ILC record. Each seed is a
    genuinely independent generated input realization, not a relabelled frame.
    Caller still visibly calls register_pair/read/align/split/fit/evaluate.
    """
    integer(seed,'seed',0); integer(samples,'samples',64)
    directory = Path(directory); directory.mkdir(parents=True,exist_ok=True)
    rng = np.random.default_rng(seed)
    u = .15*(rng.normal(size=samples)+1j*rng.normal(size=samples))
    y = (1.8+.3j)*u-(.7-.2j)*u*abs(u)**2
    y[1:] += (.12+.08j)*u[:-1]
    input_path,output_path = directory/f'SYNTHETIC-u-{seed}.bin',directory/f'SYNTHETIC-y-{seed}.bin'
    fmt = BinFormat('float64','little','IQ')
    for path,z in ((input_path,u),(output_path,y)):
        write_bin(Waveform(z,1e6),path,fmt=fmt)
    schema = dict(dtype='float64',endian='little',interleave='IQ',header_bytes=0,
                  expected_samples=samples,sample_rate_hz=1e6)
    metadata = dict(pair_id=f'SYNTHETIC-{seed}',provenance='synthetic',waveform_id=f'SYNTHETIC-waveform-{seed}',
                    trajectory_id=f'SYNTHETIC-trajectory-{seed}',capture_group_id=f'SYNTHETIC-capture-{seed}',
                    frame_id='frame0',iteration=0,time_origin='synthetic sample 0',version='1',
                    conditions=dict(center_frequency_hz=1e9,bandwidth_hz=1e5,
                                    drive_setting='synthetic digital drive',output_setting='synthetic digital observation',
                                    temperature_c=25,instrument_chain='synthetic; no hardware'),
                    conditions_confirmed=True,input_units='digital',output_units='digital',
                    input_plane='synthetic DAC coordinates',output_plane='synthetic observation coordinates',
                    drive_id=f'SYNTHETIC-drive-{seed}',corresponding_drive_id=f'SYNTHETIC-drive-{seed}',
                    input_role='actual_pa_input',output_role='observed_pa_output')
    alignment = dict(delay_samples=0.,phase_rad=0.,common_scale=1.,basis='independent_calibration',
                     evidence='known synthetic generator identity clock; no physical calibration',bandwidth=None)
    return dict(input_path=input_path,output_path=output_path,input_schema=schema.copy(),
                output_schema=schema.copy(),metadata=metadata,alignment=alignment)
