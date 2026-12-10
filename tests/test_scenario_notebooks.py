"""Focused scenario boundaries: no training or real equipment in these tests."""
import json
from pathlib import Path
import numpy as np
import pytest
import notebook_common as nc


def test_real_mode_fails_closed():
    with pytest.raises(RuntimeError, match='실장비'):
        nc.require_mock('real')


def test_result_never_overwrites(tmp_path):
    nc.write_new_json(tmp_path / 'result.json', {'one': 1})
    with pytest.raises(FileExistsError):
        nc.write_new_json(tmp_path / 'result.json', {'one': 2})
    assert json.loads((tmp_path / 'result.json').read_text()) == {'one': 1}


def test_native_model_companion_never_overwrites(tmp_path):
    # Existing ii / Model A native writers may overwrite: guard BEFORE calling.
    existing = tmp_path / 'model.nn.npz'
    existing.write_bytes(b'original companion')
    with pytest.raises(FileExistsError):
        nc.require_new_model(tmp_path / 'model.npz')
    assert existing.read_bytes() == b'original companion'


@pytest.mark.parametrize('key', ['sources', 'source_manifest_sha256', 'split', 'test_ids',
                                     'units', 'reference_plane', 'plan_sha256', 'mode', 'metric', 'plant'])
def test_comparison_rejects_each_contract_boundary(key):
    a = {'condition': {key: 'original'}, 'scenario': 'i'}
    b = {'condition': {key: 'changed'}, 'scenario': 'ii'}
    with pytest.raises(ValueError, match=key):
        nc.check_conditions([a, b])


def test_comparison_rejects_changed_conditions():
    a = {'condition': {'sample_rate_hz': 1e6}, 'scenario': 'i'}
    b = {'condition': {'sample_rate_hz': 2e6}, 'scenario': 'ii'}
    with pytest.raises(ValueError, match='sample_rate_hz'):
        nc.check_conditions([a, b])


def test_common_indices_are_real_intersection():
    results = [({'scenario': 'i', 'pa_status': 'evaluated'}, {'indices': np.arange(2, 8)}),
               ({'scenario': 'ii', 'pa_status': 'evaluated'}, {'indices': np.arange(4, 10)}),
               ({'scenario': 'x', 'pa_status': 'unsupported_band'}, {'indices': np.arange(1, 10)})]
    np.testing.assert_array_equal(nc.comparison_indices(results), np.arange(4, 8))


def test_nmse_definition_has_no_artificial_floor_or_zero_reference_score():
    value = nc.score_arrays(np.ones(4, dtype=complex), np.ones(4, dtype=complex))
    assert value['ratio'] == 0. and value['db'] == -np.inf
    with pytest.raises(ValueError, match='target energy'):
        nc.score_arrays(np.zeros(4, dtype=complex), np.ones(4, dtype=complex))


def test_all_notebooks_have_direct_calls():
    import nbformat
    root = Path(__file__).resolve().parents[1]
    for spec in __import__('comparison').REGISTRY:
        paths = list((root / 'notebooks').glob(f'scenario_{spec.model_id}_*.ipynb'))
        assert len(paths) == 1
        source = '\n'.join(c.source for c in nbformat.read(paths[0], 4).cells if c.cell_type == 'code')
        assert '.fit(' in source and '.apply(' in source
        assert 'MODEL_ID' not in source and 'fit_candidates(' not in source
        assert 'run_scenario(' not in source
        assert 'shared.require_new_model(state_path)' in source
        for cell in nbformat.read(paths[0], 4).cells:
            if cell.cell_type == 'code':
                compile(cell.source, str(paths[0]), 'exec')


def test_comparison_is_result_loading_not_model_or_ilc_runner():
    import nbformat
    root = Path(__file__).resolve().parents[1]
    source = '\n'.join(c.source for c in nbformat.read(root / 'comparison.ipynb', 4).cells if c.cell_type == 'code')
    assert 'shared.compare_results(RESULT_PATHS)' in source
    for forbidden in ('comparison.run(', '.fit(', 'ilc.run_ilc(', '.transmit(', 'MODEL_ID'):
        assert forbidden not in source


@pytest.fixture
def saved_result_copy(tmp_path):
    # Optional actual-smoke regression: copy only, never modify accepted evidence.
    import shutil
    root = Path(__file__).resolve().parents[1]
    paths = list((root / 'results/scenarios/i').glob('*/result.json'))
    if not paths:
        pytest.skip('Execute scenario i once to produce real smoke evidence')
    source = max(paths, key=lambda p: p.stat().st_mtime_ns)
    shutil.copytree(source.parent, tmp_path / 'copied-run')
    return tmp_path / 'copied-run/result.json'


def test_actual_result_rejects_payload_corruption(saved_result_copy):
    report, arrays = nc.load_result(saved_result_copy)
    assert len(arrays['indices']) > 0 and report['measured'] is False
    payload = saved_result_copy.parent / report['arrays']
    payload.write_bytes(payload.read_bytes() + b'corruption')
    with pytest.raises(ValueError, match='payload hash'):
        nc.load_result(saved_result_copy)


def test_actual_result_rejects_foreign_drive_observation(saved_result_copy):
    metadata = saved_result_copy.parent / 'fresh-pa-raw/record-000000.json'
    raw = json.loads(metadata.read_text())
    raw['corresponding_drive_id'] = 'another-drive'
    metadata.write_text(json.dumps(raw))
    with pytest.raises(ValueError, match='correspondence'):
        nc.load_result(saved_result_copy)


def test_actual_same_drive_saved_observation_native_metric_and_save_boundary(saved_result_copy):
    """Replay correction/metrics ONLY for the exact saved drive, no fit/new PA."""
    from dataclasses import replace
    import shutil
    from ilc_observation import RawAcquisition
    from ilc_storage import load_record
    import waveform_io
    root = Path(__file__).resolve().parents[1]
    summary, settings, pairs = nc.read_dataset(root / nc.DEFAULT_DATASET)
    report, arrays = nc.load_result(saved_result_copy)
    source = next(p.target for p in pairs if p.target.record_id == report['condition']['test_ids'][0])
    target = replace(source, record_id=report['target_id'], ilc_trajectory_id=None)
    values = waveform_io.read_bin(saved_result_copy.parent / 'sg/drive.bin', fmt=nc.FORMAT,
                                 expected_samples=len(source.iq), sample_rate_hz=source.sample_rate_hz).iq
    drive = replace(target, record_id=report['drive_id'], role='drive', iq=values)
    raw = load_record(saved_result_copy.parent / 'fresh-pa-raw/record-000000.json')
    assert raw.corresponding_drive_id == drive.record_id
    adapter = nc.frozen_adapter(root / nc.DEFAULT_DATASET / 'frozen-path-plan.json')
    corrected = adapter.apply(target, drive, RawAcquisition(raw, report['condition']['plant']['capture_origin']))
    output = saved_result_copy.parent / 'metric-save-boundary'
    output.mkdir()
    shutil.copytree(saved_result_copy.parent / 'fresh-pa-raw', output / 'fresh-pa-raw')
    kwargs = dict(fit_seconds=report['fit_seconds'], apply_seconds=report['apply_seconds'],
                  cost=report['feedback'], status=report['pa_status'])
    path = nc.save_result(output, report['scenario'], report['condition'], target, drive,
                          arrays['indices'], corrected, **kwargs)
    reread, copied_arrays = nc.load_result(path)
    assert reread['original_mask_metric']['db'] == pytest.approx(report['original_mask_metric']['db'])
    np.testing.assert_array_equal(copied_arrays['observed'], arrays['observed'])
    with pytest.raises(FileExistsError):
        nc.save_result(output, report['scenario'], report['condition'], target, drive,
                       arrays['indices'], corrected, **kwargs)
