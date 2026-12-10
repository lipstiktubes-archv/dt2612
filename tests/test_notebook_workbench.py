"""Archived workbench regression; current entrypoints are scenario notebooks.

No training, kernel or equipment is launched by these retained historical checks.
"""
import json
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]


def cells():
    path = ROOT / 'docs/reports/comparison.workbench.previous.ipynb'
    return {c['id']: ''.join(c['source']) for c in json.loads(path.read_text())['cells'] if c['cell_type'] == 'code'}


def test_visible_steps_and_no_runner():
    code = cells()
    for key in ('environment', 'file-read', 'roles-preprocess', 'instrument-settings',
                'sg-transfer', 'sa-dump', 'frozen-calibration', 'fractional-align',
                'ilc-callbacks', 'ilc-execute', 'model-fit', 'model-apply',
                'corrected-sg-sa', 'metrics-save', 'real-session-opt-in'):
        assert key in code
    text = '\n'.join(code.values())
    for forbidden in ('comparison.run(', 'run_workflow(', 'run_followup(', 'fit_candidates('):
        assert forbidden not in text
    for api in ('waveform_io.read_bin(', 'waveform_io.read_wv(', 'waveform_io.read_mat(',
                'instruments.setup_sg(', 'sg.transmit(', 'sa.acquire(',
                'alignment.fit_calibration(', 'ilc.run_ilc(', 'phase_residual.fit(',
                'carrier_models.fit(', 'dvr_models.fit(', 'model_a.fit('):
        assert api in text


def test_guards_roles_order_and_unique_stages(tmp_path):
    namespace = {'Path': Path, 'np': np, 'uuid': __import__('uuid')}
    exec(cells()['step-guards'], namespace)
    with pytest.raises(RuntimeError, match='선행'):
        namespace['require_steps']('file-read')
    namespace['completed_steps']['file-read'] = True
    namespace['require_steps']('file-read')
    namespace['run_dir'] = tmp_path
    first = namespace['new_stage']('capture')
    (first / 'raw.bin').write_bytes(b'preserve')
    second = namespace['new_stage']('capture')
    assert first != second and (first / 'raw.bin').read_bytes() == b'preserve'
    from carrier_demo import synthetic_dataset
    pairs, _ = synthetic_dataset(samples=512, waveforms=8, data_seed=51)
    target, drive = pairs[0].target, pairs[0].reference_drive
    from dataclasses import replace
    observed = replace(drive, role='observed_pa_output', record_id='capture', corresponding_drive_id=drive.record_id)
    namespace['validate_roles'](target, drive, observed)
    with pytest.raises(ValueError):
        namespace['validate_roles'](target, target, observed)
    with pytest.raises(ValueError):
        namespace['validate_roles'](target, drive, replace(observed, corresponding_drive_id='old-drive'))


def test_real_cell_default_and_missing_approval_fail_closed():
    code = cells()['real-session-opt-in']
    ns = {'ENABLE_REAL_IO': False}
    exec(code, ns)  # disabled branch must not even require a live object
    ns = {'ENABLE_REAL_IO': True, 'REAL_OPERATOR_APPROVED': False}
    with pytest.raises(RuntimeError, match='승인'):
        exec(code, ns)
    ns = {'ENABLE_REAL_IO': True, 'REAL_OPERATOR_APPROVED': True}
    with pytest.raises(RuntimeError, match='누락'):
        exec(code, ns)


def test_independent_sg_sa_cells_rerun_preserves_real_512_sample_dumps(tmp_path):
    """Exercise only edited I/O cells twice, not another kernel/model/ILC run."""
    import uuid
    from dataclasses import replace, asdict
    import instruments, waveform_io, power_monitor, protection, comparison
    from dpd_common import BinFormat, DigitalLimits, ExperimentConfig
    from carrier_demo import synthetic_dataset
    pairs, _ = synthetic_dataset(samples=512, waveforms=8, data_seed=51)
    ns = dict(Path=Path, np=np, uuid=uuid, replace=replace, asdict=asdict,
              instruments=instruments, waveform_io=waveform_io,
              power_monitor=power_monitor, protection=protection,
              comparison=comparison, BinFormat=BinFormat, DigitalLimits=DigitalLimits,
              ExperimentConfig=ExperimentConfig, source_target=pairs[0].target,
              input_wave=waveform_io.Waveform(pairs[0].target.iq, 1e6),
              INPUT_KIND='saved_target', INPUT_PATH=tmp_path / 'immutable-input.bin',
              run_dir=tmp_path, fs=1e6, MODE='mock')
    # Plotting is outside this focused check: construct its documented output.
    target = replace(pairs[0].target, units='digital_envelope',
                     reference_plane='FICTIONAL-mock-playback',
                     normalization_history=(), ilc_trajectory_id=None)
    ns['experiment_target'] = target
    ns['baseline_drive'] = replace(target, record_id='new-drive', role='drive')
    code = cells()
    exec(code['step-guards'], ns)
    with pytest.raises(RuntimeError, match='선행'):
        exec(code['sa-dump'], ns)
    ns['completed_steps']['roles-preprocess'] = True
    exec(code['instrument-settings'], ns)
    exec(code['sg-transfer'], ns)
    exec(code['sa-dump'], ns)
    first_export = ns['tx_stage'] / 'drive.bin'
    first_dump = ns['sa_stage'] / 'sa-echo.bin'
    preserved = (first_export.read_bytes(), first_dump.read_bytes())
    exec(code['sg-transfer'], ns)
    exec(code['sa-dump'], ns)
    assert first_export != ns['tx_stage'] / 'drive.bin'
    assert first_dump != ns['sa_stage'] / 'sa-echo.bin'
    assert preserved == (first_export.read_bytes(), first_dump.read_bytes())
    assert ns['sg'].tx_count == 2
    assert ns['echo_readback'].iq.shape == (512,)
    np.testing.assert_array_equal(ns['echo_readback'].iq, target.iq)
    # Public writer still rejects accidental reuse even outside new_stage.
    with pytest.raises(FileExistsError):
        waveform_io.write_bin(ns['echo_readback'], first_dump, fmt=ns['export_fmt'])
