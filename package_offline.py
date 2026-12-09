"""Frozen delivery packaging/readback only; no fit, ILC, Notebook or transport.

Build once: python package_offline.py
Read an unpacked bundle: python package_offline.py --verify-unpacked
Original result bytes are never rewritten. Native comparison.load_run now uses
the declared delivery manifest; the verifier does not monkeypatch model paths.
"""
import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path, PurePosixPath
import platform
import stat
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parent
COMPARISON = 'artifacts/comparison/runs/a23bfc439e50434fb23cfd17890f2f0d'
WORKFLOW = 'artifacts/comparison/workflow-runs/bb27af22696e44069e8d686c176a0c8c'
MANIFEST = 'DELIVERY_MANIFEST.json'


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def safe_relative(name):
    path = PurePosixPath(name)
    if path.is_absolute() or not path.parts or '..' in path.parts or '\\' in name:
        raise ValueError(f'Unsafe archive name: {name}')
    if any(p.startswith('.') or p in ('__pycache__', 'notebook-runtime', 'credentials') for p in path.parts):
        raise ValueError(f'Excluded private/runtime path: {name}')
    if path.suffix in ('.pyc', '.pyo') or 'xorg' in name.lower():
        raise ValueError(f'Excluded compiled/personal input: {name}')
    return path


def safe_source(path):
    relative = path.relative_to(ROOT).as_posix()
    safe_relative(relative)
    cursor = ROOT
    for part in Path(relative).parts:
        cursor = cursor / part
        if cursor.is_symlink():
            raise ValueError(f'Symlink forbidden: {relative}')
    if not path.is_file() or not path.resolve().is_relative_to(ROOT):
        raise ValueError(f'Not an owned regular file: {relative}')
    return relative


def selected_files():
    if (ROOT/'PROJECT_LAYOUT.json').exists():
        from package_project import selected_files as organized_files
        return organized_files(ROOT)
    paths = list(ROOT.glob('*.py')) + list(ROOT.glob('*.md'))
    paths += [ROOT / 'pyproject.toml', ROOT / 'requirements.lock.txt', ROOT / 'comparison.ipynb']
    paths += list((ROOT / 'tests').rglob('*.py'))
    for directory in (COMPARISON, WORKFLOW):
        paths += [p for p in (ROOT / directory).rglob('*') if p.is_file() or p.is_symlink()]
    for name in ('mock_workflow.py', 'check_artifacts.py', 'comparison.final.executed.ipynb',
                 'latest-run.json', 'latest-final-workflow.json', 'validation.txt',
                 'validation-workflow.txt', 'validation-final.txt', 'validation-relocation.txt'):
        paths.append(ROOT / 'artifacts/comparison' / name)
    # Small historical Model A evidence, distinct from the integration's 1 seed.
    paths += [ROOT / 'artifacts/model_a_smoke.json']
    paths += [ROOT / f'artifacts/A-seed-{i}.npz' for i in range(5)]
    paths += [ROOT / 'artifacts/GMP-count-matched.npz', ROOT / 'artifacts/GMP-only.npz']
    return {safe_source(p): p for p in sorted(set(paths))}


def environment():
    names = ('numpy', 'matplotlib', 'scipy', 'pytest', 'nbformat', 'nbclient', 'ipykernel', 'jupyter-client')
    return dict(python=sys.version, platform=platform.platform(),
                packages={name: importlib.metadata.version(name) for name in names})


def verify_unpacked():
    if (ROOT/'PROJECT_LAYOUT.json').exists():
        from package_project import verify_unpacked as organized_verify
        return organized_verify(ROOT)
    metadata = json.loads((ROOT / MANIFEST).read_text())
    entries = metadata['files']
    for name, info in entries.items():
        path = ROOT / str(safe_relative(name))
        assert safe_source(path) == name
        assert path.stat().st_size == info['bytes'] and digest(path) == info['sha256'], name
    original = Path(metadata['original_project_root'])
    resolved_refs = set()

    def local(reference):
        """Rebase only a declared included reference; never open original data."""
        path = Path(reference)
        relative = path.relative_to(original).as_posix() if path.is_absolute() else path.as_posix()
        safe_relative(relative)
        assert relative in entries, f'Reference missing from delivery manifest: {relative}'
        resolved_refs.add(relative)
        return ROOT / relative

    def no_original_evidence(event, args):
        if event == 'socket.connect':
            raise RuntimeError('Network forbidden during portable verification')
        if event == 'open' and args and isinstance(args[0], (str, bytes, os.PathLike)):
            path = Path(os.fsdecode(args[0])).resolve()
            if (path.is_relative_to(original) and not path.is_relative_to(ROOT)
                    and not path.is_relative_to(original / '.venv')):
                raise RuntimeError(f'Attempt to depend on original project data: {path}')

    sys.addaudithook(no_original_evidence)
    import numpy as np
    import comparison as c
    import model_a_storage as storage
    import alignment
    from ilc_storage import load_record
    from waveform_io import read_bin, read_wv, read_mat, MatSelection
    from dpd_common import BinFormat
    from artifacts.comparison import mock_workflow  # required runtime helper, import only

    for name in ('comparison', 'model_a', 'model_a_storage', 'phase_models', 'phase_residual',
                 'ilc', 'ilc_storage', 'alignment', 'waveform_io', 'instruments', 'power_monitor'):
        assert Path(sys.modules[name].__file__).resolve().is_relative_to(ROOT), name
    assert Path(mock_workflow.__file__).resolve().is_relative_to(ROOT)
    run = ROOT / metadata['comparison_directory']
    summary = storage._decode(json.loads((run / 'comparison.json').read_text()))
    assert summary['registry_model_count'] == summary['successful_model_count'] == 10
    ids = tuple(s.model_id for s in c.REGISTRY)
    assert ids == ('i', 'ii', 'iii', 'iv', 'v', 'vi', 'vii', 'viii', 'ix', 'x')
    assert summary['successful_model_ids'] == list(ids)
    native_summary, native_settings, native_pairs, native_candidates = c.load_run(run)
    assert native_summary == summary
    assert native_settings.phase_mode == 'off'
    states = {candidate.spec.family: candidate.state for candidate in native_candidates.values()}
    assert set(states) == {'A', 'carrier', 'dvr', 'ii'}
    # Bind every registry entry to a decoded real state, WITHOUT applying/refitting.
    assert all(spec.family in states for spec in c.REGISTRY)
    pairs = []
    attempts = 0
    for item in summary['dataset_index']:
        target = load_record(local((run / 'dataset' / item['records']['target']).relative_to(ROOT).as_posix()))
        teacher = load_record(local((run / 'dataset' / item['records']['teacher']).relative_to(ROOT).as_posix()))
        for record in (target, teacher):
            assert c.digest_iq(record.iq) == summary['raw_sha256'][record.record_id]
        pairs.append(c.ma.ReferencePair(target, teacher, item['adapter']['supported_teacher_kind']))
        history = local(item['ilc']['history'])
        ilc_summary = json.loads((history.parent / 'summary.json').read_text())
        assert ilc_summary['status'] == 'converged' and not ilc_summary['latch_tripped']
        selected = load_record(history.parent / ilc_summary['selected_drive'])
        np.testing.assert_array_equal(selected.iq, teacher.iq)
        events = [json.loads(line) for line in history.read_text().splitlines()]
        returned = [e for e in events if e['kind'] == 'measurement_return']
        assert len(returned) == ilc_summary['measurement_attempts']
        attempts += len(returned)
    c.ii._owners(tuple(pairs), summary['split'])
    assert len(pairs) == 8 and attempts == 88
    assert summary['observation_costs']['fresh_evaluation_calls'] == 22
    assert summary['observation_costs']['callbacks_total'] == 110
    evaluations = 0
    native_apply_calls = 0
    native_raw_before = {p.target.record_id: c.digest_iq(p.target.iq) for p in native_pairs}
    for value in summary['comparisons']:
        expected = np.asarray(value['original_masks']['ILC'])
        for model in ids:
            expected = np.intersect1d(expected, value['original_masks'][model])
        np.testing.assert_array_equal(expected, value['sample_indices'])
        for model in (*ids, 'ILC'):
            path = run / 'evaluation' / value['waveform_id'] / f'{model}-evaluation.npz'
            with np.load(path, allow_pickle=False) as data:
                np.testing.assert_array_equal(data['sample_indices'], expected)
                if model != 'ILC':
                    target = next(p.target for p in native_pairs if p.target.record_id == value['target_id'])
                    prediction = native_candidates[model].apply(target)
                    np.testing.assert_array_equal(prediction.sample_indices, value['original_masks'][model])
                    np.testing.assert_array_equal(prediction.iq[np.searchsorted(prediction.sample_indices, expected)], data['drive'])
                    native_apply_calls += 1
            evaluations += 1
    flowdir = ROOT / metadata['workflow_directory']
    flow = json.loads((flowdir / 'workflow.json').read_text())
    assert flow['workflow_source_sha256'] == metadata['evidence_source_versions']['workflow']
    assert summary['source_sha256'] == metadata['evidence_source_versions']['comparison']
    audit = flow['frame_audit']
    assert json.loads((flowdir / 'candidate-export-sidecar.json').read_text()) == audit
    assert digest(local(audit['source_model_archive'])) == audit['source_model_archive_sha256']
    with np.load(local(audit['source_path']), allow_pickle=False) as data:
        source_iq = data['drive'].copy()
        np.testing.assert_array_equal(data['sample_indices'], audit['source_sample_indices'])
    fmt = BinFormat('float64', 'big', 'QI')
    def binary(path):
        return read_bin(path, fmt=fmt, expected_samples=audit['new_frame_samples'], sample_rate_hz=1e6)
    candidate = binary(local(flow['export']['bin']['path']))
    echo = binary(local(flow['sa_dump']['path']))
    np.testing.assert_array_equal(source_iq, candidate.iq)
    np.testing.assert_array_equal(echo.iq, candidate.iq)
    np.testing.assert_array_equal(binary(local(audit['SG_input']['path'])).iq, candidate.iq)
    mat = read_mat(local(flow['export']['mat']['path']), selection=MatSelection(
        shape='column', complex_variable='drive_iq', sample_rate_variable='sample_rate_hz'))
    np.testing.assert_array_equal(mat.iq, candidate.iq)
    wv = read_wv(local(flow['export']['wv']['path']))
    maximum = max(np.max(abs(wv.iq.real-candidate.iq.real)), np.max(abs(wv.iq.imag-candidate.iq.imag)))
    assert maximum <= flow['export']['wv']['quantization']['component_error_bound']
    assert flow['tx']['tx_count'] == 1 and flow['real_transports'] == 'disabled'
    assert all(case['tx_count'] == 0 for case in flow['negative_cases'])
    for case in flow['negative_cases']:
        assert not case['control_trace'] or (len(case['control_trace']) == 1 and
            case['control_trace'][0]['channel'] == 'CH3' and case['control_trace'][0]['action'] == 'OFF')
    fixed = alignment.load_manifest(local(flow['fractional']['manifest_path']))
    assert fixed.basis == 'calibration' and abs(fixed.lag_samples-.25) < 2e-5
    assert not flow['fractional']['test_error_refit'] and not flow['fractional']['integrated_ILC_fractional_supported']
    assert not flow['fractional']['audit']['common_valid_mask']['padding']
    for key in ('export-records', 'fractional-records'):
        for path in (flowdir / key).glob('*.json'):
            record = load_record(path)
            assert np.all(np.isfinite(record.iq))
    for i in range(5):
        storage.load_state(ROOT / f'artifacts/A-seed-{i}.npz')
    notebook = json.loads((ROOT / 'artifacts/comparison/comparison.final.executed.ipynb').read_text())
    code = [cell for cell in notebook['cells'] if cell['cell_type'] == 'code']
    assert len(code) == 4 and all(cell['execution_count'] is not None for cell in code)
    assert not any(out['output_type'] == 'error' for cell in code for out in cell['outputs'])
    # Assert data pointers can be mapped to delivered data without opening old host.
    local(json.loads((ROOT / 'artifacts/comparison/latest-run.json').read_text())['output'] + '/comparison.json')
    local(json.loads((ROOT / 'artifacts/comparison/latest-final-workflow.json').read_text())['output'] + '/workflow.json')
    assert native_raw_before == {p.target.record_id: c.digest_iq(p.target.iq) for p in native_pairs}
    assert native_apply_calls == 20
    return dict(status='verified_read_only', root=str(ROOT), environment=environment(),
        manifest_payload_entries=len(entries), registry_count=len(ids), decoded_families=len(states),
        independent_waveforms=len(pairs), original_ilc_attempts=attempts,
        archived_fresh_PA_evaluations=evaluations, additional_fit_ILC_TX_notebook_calls=0,
        relocated_in_memory_references=len(resolved_refs), original_data_open_forbidden=True,
        executed_notebook_code_cells=len(code), native_candidate_apply_calls=native_apply_calls,
        native_common_predictions_exact=True, raw_unchanged=True, native_saved_resume_portable=True,
        portability_limit='Manifest-authorized model archives only; source/audit references preserved, no external fallback',
        hardware_transports='disabled', fractional_ILC_integrated=False)


def build(output_directory):
    if (ROOT/'PROJECT_LAYOUT.json').exists():
        from package_project import build as organized_build
        return organized_build('dist/organized-r1' if output_directory=='dist/native-portable' else output_directory)
    dist = ROOT / output_directory
    if not dist.absolute().is_relative_to(ROOT / 'dist'):raise ValueError('Owned dist output required')
    dist.mkdir(parents=True,exist_ok=True)
    archive = dist / 'dpd-comparison-offline.zip'
    for name in ('dpd-comparison-offline.zip', 'dpd-comparison-offline.zip.sha256', 'package-report.json', 'portable-readback.json'):
        if (dist / name).exists():
            raise FileExistsError(f'No delivery overwrite: {dist / name}')
    files = selected_files()
    legacy = ROOT / 'dist/dpd-comparison-offline.zip'
    expected_legacy = (ROOT / 'dist/dpd-comparison-offline.zip.sha256').read_text().split()[0]
    assert digest(legacy) == expected_legacy
    unchanged = 0
    with zipfile.ZipFile(legacy) as prior:
        for name, path in files.items():
            if name.startswith((COMPARISON+'/', WORKFLOW+'/')):
                assert prior.read(name) == path.read_bytes(), f'Original evidence changed: {name}'
                unchanged += 1
    original_summary = json.loads((ROOT / COMPARISON / 'comparison.json').read_text())
    original_workflow = json.loads((ROOT / WORKFLOW / 'workflow.json').read_text())
    metadata = dict(schema='dpd-offline-delivery-v1', original_project_root=str(ROOT),
        comparison_directory=COMPARISON, workflow_directory=WORKFLOW, environment=environment(),
        files={name: dict(bytes=path.stat().st_size, sha256=digest(path)) for name, path in files.items()},
        exclusions=['venv/runtime/kernel/connection/credential/env/pycache', 'personal xorg inputs/analysis',
                    'all earlier failed or superseded runs', 'historical full SHA manifests referencing omitted files',
                    'old standalone Notebook outputs except small Model A evidence'],
        native_saved_resume_portable=True, previous_archive_sha256=expected_legacy,
        unchanged_original_evidence_files=unchanged,
        evidence_source_versions=dict(comparison=original_summary['source_sha256'],workflow=original_workflow['workflow_source_sha256']))
    encoded = (json.dumps(metadata, indent=2, allow_nan=False) + '\n').encode()
    with zipfile.ZipFile(archive, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as output:
        for name, path in files.items():
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            output.writestr(info, path.read_bytes())
        info = zipfile.ZipInfo(MANIFEST)
        info.create_system = 3
        info.external_attr = (stat.S_IFREG | 0o644) << 16
        info.compress_type = zipfile.ZIP_DEFLATED
        output.writestr(info, encoded)
    # Persistent delivery verification artifact in approved dist ownership,
    # outside the bot home; not a system-temp/scratch probe.
    extracted = dist / 'portable-readback'
    extracted.mkdir(exist_ok=False)
    with zipfile.ZipFile(archive) as source:
        assert source.testzip() is None
        infos = source.infolist()
        assert len({i.filename for i in infos}) == len(infos) == len(files) + 1
        for info in infos:
            safe_relative(info.filename)
            assert stat.S_ISREG(info.external_attr >> 16), info.filename
            target = extracted / info.filename
            assert target.resolve().is_relative_to(extracted.resolve())
        back = json.loads(source.read(MANIFEST))
        assert back == metadata
        for name, detail in metadata['files'].items():
            assert hashlib.sha256(source.read(name)).hexdigest() == detail['sha256']
        source.extractall(extracted)
        uncompressed = sum(i.file_size for i in infos)
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', MPLBACKEND='Agg')
    checked = subprocess.run([sys.executable, str(extracted / 'package_offline.py'), '--verify-unpacked'],
        cwd=extracted, env=env, text=True, capture_output=True, check=True)
    readback = json.loads(checked.stdout)
    with (dist / 'portable-readback.json').open('x') as stream:
        json.dump(readback, stream, indent=2, allow_nan=False)
    sha = digest(archive)
    with (dist / 'dpd-comparison-offline.zip.sha256').open('x') as stream:
        stream.write(f'{sha}  dpd-comparison-offline.zip\n')
    report = dict(archive=str(archive), sha256=sha, archive_entries=len(infos),
        previous_archive_sha256=expected_legacy, unchanged_original_evidence_files=unchanged,
        manifest_payload_entries=len(files), compressed_bytes=archive.stat().st_size,
        uncompressed_bytes=uncompressed, testzip='OK', traversal_symlink_checks='OK',
        manifest_readback='all included payload SHA256 verified', portable=readback)
    with (dist / 'package-report.json').open('x') as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify-unpacked', action='store_true')
    parser.add_argument('--output-dir', default='dist/native-portable')
    arguments = parser.parse_args()
    if arguments.verify_unpacked:
        print(json.dumps(verify_unpacked(), indent=2, allow_nan=False))
    else:
        build(arguments.output_dir)
