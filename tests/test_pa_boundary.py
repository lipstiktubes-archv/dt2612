"""Targeted contracts for the data-only dependency extraction."""
import importlib
from pathlib import Path
import sys

import numpy as np
import pytest

from pa_common import BinFormat
from pa_waveform_io import Waveform, IOLimits, read_bin, read_wv, write_bin, write_wv
from pa_interpolation import interpolation_response


def test_clean_module_origins_and_no_dpd_imports():
    root = Path(__file__).resolve().parents[1]
    for name in ('pa_surrogate', 'pa_surrogate_data', 'pa_surrogate_fixture',
                 'pa_common', 'pa_waveform_io', 'pa_interpolation', 'data_contract'):
        module = importlib.import_module(name)
        assert Path(module.__file__).resolve().parent == root
    assert not {'dpd_common', 'waveform_io', 'alignment', 'signal_catalog',
                'comparison', 'instruments', 'rf_sessions', 'power_monitor'} & sys.modules.keys()



@pytest.mark.parametrize('dtype', ['float32', 'float64'])
@pytest.mark.parametrize('endian', ['little', 'big'])
@pytest.mark.parametrize('order', ['IQ', 'QI', 'planar_IQ', 'planar_QI'])
def test_explicit_bin_formats_and_exclusive_output(tmp_path, dtype, endian, order):
    fmt = BinFormat(dtype, endian, order)
    x = np.array([.125+.25j, -.5+.375j, .0625-.25j], dtype=complex)
    path = tmp_path / 'fixture.bin'
    write_bin(Waveform(x, 2e6), path, fmt=fmt)
    record = read_bin(path, fmt=fmt, expected_samples=len(x), sample_rate_hz=2e6)
    np.testing.assert_array_equal(record.iq, x)
    assert not record.iq.flags.writeable
    with pytest.raises(FileExistsError):
        write_bin(Waveform(x, 2e6), path, fmt=fmt)
    with pytest.raises(ValueError, match='overwrite'):
        write_bin(record, path, fmt=fmt)
    with pytest.raises(ValueError, match='length'):
        read_bin(path, fmt=fmt, expected_samples=len(x)+1, sample_rate_hz=2e6)
    with pytest.raises(ValueError, match='limit'):
        read_bin(path, fmt=fmt, expected_samples=len(x), sample_rate_hz=2e6,
                 limits=IOLimits(max_file_bytes=1))


def test_wv_rejects_unknown_trailing_truncated_and_no_clipping(tmp_path):
    x = np.array([.125+.25j, -.5+.375j], dtype=complex)
    path = tmp_path / 'fixture.wv'
    write_wv(Waveform(x, 2e6), path, level_offs=(8.13, 0.), rounding='nearest_ties_even')
    original = path.read_bytes()
    record = read_wv(path)
    np.testing.assert_array_equal(record.iq, x)
    assert record.metadata['level_offs_applied'] is False
    assert record.metadata['rf_gain_inferred'] is False
    for raw, message in ((original + b'junk', 'Trailing'),
                         (original[:-2], 'Truncated'),
                         (b'{UNKNOWN:1}' + original, 'Unsupported WV tag')):
        bad = tmp_path / ('bad-' + str(len(raw)) + '.wv')
        bad.write_bytes(raw)
        with pytest.raises(ValueError, match=message):
            read_wv(bad)
    with pytest.raises(ValueError, match='SHA256 mismatch'):
        read_wv(path, expected_sha256='0'*64)
    with pytest.raises(ValueError, match='no clipping'):
        write_wv(Waveform(np.array([1.+0j]), 2e6), tmp_path/'clip.wv',
                 level_offs=(0., 0.), rounding='nearest_ties_even')
    assert path.read_bytes() == original


def test_fractional_response_contract():
    response = interpolation_response(.25, bandwidth=.2)
    assert response['frequency_grid_points'] == 4097
    assert response['max_amplitude_error'] < 1e-3
    assert response['max_phase_error_rad'] < 1e-3
    with pytest.raises(ValueError, match='bandwidth'):
        interpolation_response(.25, bandwidth=.31)
    with pytest.raises(ValueError, match='fractional'):
        interpolation_response(.51, bandwidth=.2)
