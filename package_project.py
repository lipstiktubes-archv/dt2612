"""Package the organized project and verify saved states, never run experiments."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parent
CURRENT = 'b0582edc0ead464c83b2d957fe0f3f46'
HISTORICAL = 'a23bfc439e50434fb23cfd17890f2f0d'
ARCHIVE = 'dpd-comparison-organized-r1.zip'


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def safe_file(root, name):
    from comparison import _relocation_node, _relocation_relative
    relative = _relocation_relative(name)
    forbidden = {'.git', '.venv', '.runtime', '__pycache__', '.pytest_cache', 'credentials', 'dist'}
    if any(p in forbidden or p.startswith('.env') for p in relative.parts):
        raise ValueError('Private/runtime file excluded')
    if relative.suffix.lower() in {'.pem', '.key', '.pyc', '.pyo'}:
        raise ValueError('Credential/compiled file excluded')
    path = _relocation_node(Path(root) / relative)
    if not path.is_file():
        raise ValueError('Owned regular file required: ' + name)
    return path


def layout(root=ROOT):
    value = json.loads(safe_file(root, 'PROJECT_LAYOUT.json').read_text())
    if value.get('schema') != 'dpd-project-layout-v1':
        raise ValueError('Unsupported layout manifest')
    return value


def saved_reference(token, root=ROOT):
    """Resolve one exact legacy file through the declared, hashed payload."""
    from comparison import _relocation_relative
    root = Path(root)
    manifest = json.loads(safe_file(root, 'DELIVERY_MANIFEST.json').read_text())
    path = Path(token)
    relative = path.relative_to(manifest['original_project_root']).as_posix() if path.is_absolute() else token
    _relocation_relative(relative)
    target = manifest['relocations'].get(relative, relative)
    if target not in manifest['files']:
        raise ValueError('Saved reference is not explicitly included')
    path = safe_file(root, target)
    info = manifest['files'][target]
    if digest(path) != info['sha256'] or path.stat().st_size != info['bytes']:
        raise ValueError('Saved reference hash/size mismatch')
    return path


def selected_files(root=ROOT):
    root = Path(root)
    plan = layout(root)
    names = {plan['relocations'].get(n, n) for n in plan['legacy_delivery_files']}
    names.update(p.name for pattern in ('*.py', '*.ipynb') for p in root.glob(pattern))
    names.update({'.gitignore', 'README.md', 'PROJECT_LAYOUT.json', 'pyproject.toml', 'requirements.lock.txt'})
    names.update(p.relative_to(root).as_posix() for p in (root / 'docs').rglob('*') if p.is_file())
    names.add('signals/CATALOG.json')
    from signal_catalog import load_catalog
    catalog = load_catalog(root)
    names.update(i['path'] for i in catalog['versions'].values())
    names.update(i['path'] for i in catalog['derived'])
    # The pre-existing synthetic echo is explicitly derived, not a source version.
    echo = root / 'signals/processed/mock-echo-v1/synthetic_mock_echo.bin'
    if echo.is_file(): names.add(echo.relative_to(root).as_posix())
    names.update(p.relative_to(root).as_posix() for p in (root / 'tests').glob('*.py'))
    names.update(p.relative_to(root).as_posix() for p in (root / 'results/history').glob('xorg*') if p.is_file())
    for run in (CURRENT, HISTORICAL):
        names.add(f'results/{run}/SOURCE_PROVENANCE.json')
    return {name: safe_file(root, name) for name in sorted(names)}


def refresh_manifest(root=ROOT):
    root = Path(root)
    plan = layout(root)
    files = selected_files(root)
    # Every old selected payload is preserved, except explicitly edited source
    # files and the current entry README. Historical result bytes must not drift.
    for old, info in plan['preserved_files'].items():
        if info['path'] in files and digest(files[info['path']]) != info['sha256']:
            raise ValueError('Historical moved payload changed: ' + old)
    legacy = plan['legacy_delivery_metadata']
    metadata = dict(schema='dpd-offline-delivery-v1',
        delivery_revision='organized-r1', original_project_root=plan['original_project_root'],
        comparison_directory=f'results/{CURRENT}',
        comparison_directories={f'results/{run}': f'artifacts/comparison/runs/{run}' for run in (CURRENT, HISTORICAL)},
        relocations={old: new for old, new in plan['relocations'].items() if new in files},
        files={n: dict(bytes=p.stat().st_size, sha256=digest(p)) for n, p in files.items()},
        legacy_archive_sha256=plan['legacy_archive_sha256'], evidence_scope=legacy['evidence_scope'],
        structure_revision_scope='file organization, guide, explicit hash relocation and source provenance only; no new performance evidence',
        original_result_bytes_preserved=True, additional_fit_ILC_TX_notebook_calls=0)
    target = root / 'DELIVERY_MANIFEST.json'
    target.write_text(json.dumps(metadata, indent=2) + '\n')
    assert json.loads(target.read_text()) == metadata
    return metadata


def verify_unpacked(root=ROOT):
    root = Path(root)
    manifest = json.loads(safe_file(root, 'DELIVERY_MANIFEST.json').read_text())
    for name, info in manifest['files'].items():
        path = safe_file(root, name)
        if path.stat().st_size != info['bytes'] or digest(path) != info['sha256']:
            raise ValueError('Payload hash mismatch: ' + name)
    original = Path(manifest['original_project_root'])
    def no_original_or_network(event, args):
        if event == 'socket.connect':
            raise RuntimeError('No network during saved-state readback')
        if event == 'open' and args and isinstance(args[0], (str, bytes, os.PathLike)):
            p = Path(os.fsdecode(args[0])).resolve()
            if p.is_relative_to(original) and not p.is_relative_to(root) and not p.is_relative_to(original / '.venv'):
                raise RuntimeError('Original project evidence access forbidden')
    sys.addaudithook(no_original_or_network)
    from signal_catalog import load_catalog
    catalog = load_catalog(root)
    import comparison as c
    import numpy as np
    from verify_fractional_delivery import verify_run
    def forbidden(*args, **kwargs):
        raise RuntimeError('Learning/ILC/experiment forbidden in readback')
    c.run = c.prepare_teachers = c.fit_candidates = forbidden
    verification = verify_run(root / 'results' / CURRENT)
    summary, settings, pairs, candidates = c.load_run(root / 'results' / CURRENT)
    apply_calls = 0
    for waveform in summary['comparisons']:
        target = next(p.target for p in pairs if p.target.record_id == waveform['target_id'])
        rows = np.asarray(waveform['sample_indices'])
        for name, candidate in candidates.items():
            prediction = candidate.apply(target)
            with np.load(root / 'results' / CURRENT / 'evaluation' / waveform['waveform_id'] / f'{name}-prediction.npz', allow_pickle=False) as data:
                positions = np.searchsorted(prediction.sample_indices, rows)
                np.testing.assert_array_equal(prediction.sample_indices[positions], rows)
                np.testing.assert_array_equal(prediction.iq[positions], data['drive'])
            apply_calls += 1
    old = c.load_run(root / 'results' / HISTORICAL)
    assert len(old[3]) == len(candidates) == 10 and apply_calls == 20
    assert verification['decoded_ilc_record_bins'] == 264
    return dict(status='verified_read_only', root=str(root), payload_files=len(manifest['files']),
        fractional=verification, historical_native_states=len(old[3]), saved_prediction_apply_calls=apply_calls,
        exact_saved_predictions=True, source_versions=list(catalog['versions']),
        no_network_or_original_evidence_access=True, additional_fit_ILC_TX_notebook_calls=0)


def build(output_directory='dist/organized-r1'):
    from comparison import _relocation_node, _relocation_relative
    relative = _relocation_relative(output_directory)
    if relative.parts[0] != 'dist' or len(relative.parts) < 2:
        raise ValueError('New owned dist child required')
    output = _relocation_node(ROOT / relative)
    if output.exists():
        raise FileExistsError('Refuse to replace an existing delivery')
    metadata = refresh_manifest()
    files = {n: safe_file(ROOT, n) for n in metadata['files']}
    files['DELIVERY_MANIFEST.json'] = ROOT / 'DELIVERY_MANIFEST.json'
    output.mkdir(parents=True)
    archive = output / ARCHIVE
    with zipfile.ZipFile(archive, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for name, path in files.items():
            info = zipfile.ZipInfo(name); info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, path.read_bytes())
    extracted = output / 'portable-readback'; extracted.mkdir()
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None and len(z.namelist()) == len(set(z.namelist()))
        for info in z.infolist():
            _relocation_relative(info.filename)
            assert stat.S_ISREG(info.external_attr >> 16)
        z.extractall(extracted)
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', MPLBACKEND='Agg', OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1')
    checked = subprocess.run([sys.executable, str(extracted / 'package_project.py'), '--verify-unpacked'],
        cwd=extracted, env=env, text=True, capture_output=True)
    (output / 'verification.stdout.txt').write_text(checked.stdout)
    (output / 'verification.stderr.txt').write_text(checked.stderr)
    if checked.returncode:
        raise RuntimeError('Portable verification failed: ' + checked.stderr)
    report = dict(archive=str(archive), sha256=digest(archive), bytes=archive.stat().st_size,
        archive_entries=len(files), portable=json.loads(checked.stdout),
        preserved_n6705c_zip_sha256=metadata['legacy_archive_sha256'])
    (output / (ARCHIVE + '.sha256')).write_text(report['sha256'] + '  ' + ARCHIVE + '\n')
    (output / 'package-report.json').write_text(json.dumps(report, indent=2) + '\n')
    old = ROOT / 'dist/n6705c-correction-r1/dpd-comparison-n6705c-correction-r1.zip'
    if old.exists(): assert digest(old) == metadata['legacy_archive_sha256']
    print(json.dumps(report, indent=2))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--verify-unpacked', action='store_true')
    group.add_argument('--refresh-manifest', action='store_true')
    parser.add_argument('--output-dir', default='dist/organized-r1')
    args = parser.parse_args()
    if args.verify_unpacked:
        print(json.dumps(verify_unpacked(), indent=2))
    elif args.refresh_manifest:
        print(json.dumps(dict(status='refreshed', payload_files=len(refresh_manifest()['files']))))
    else:
        build(args.output_dir)


if __name__ == '__main__':
    main()
