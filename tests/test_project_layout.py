"""Organization contracts only: copies/saved states, no learning or equipment."""
import hashlib
import json
from pathlib import Path
import shutil
from types import SimpleNamespace
import pytest
import comparison as c
import package_project as package
import signal_catalog as signals

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def catalog_root(tmp_path):
    root = tmp_path / 'project'
    (root / 'signals').mkdir(parents=True)
    (root / 'signals/CATALOG.json').write_text(json.dumps(dict(schema='dpd-signal-catalog-v1', versions={}, derived=[])))
    return root


def test_original_versions_preserve_old_bytes_and_external_source(catalog_root, tmp_path):
    source = tmp_path / 'input.wv'
    source.write_bytes(b'fixture-version-one')
    first = signals.register(source, root=catalog_root)
    assert source.read_bytes() == b'fixture-version-one'
    assert signals.register(source, root=catalog_root) == first
    source.write_bytes(b'fixture-version-two')
    second = signals.register(source, root=catalog_root)
    assert first['sha256'] != second['sha256']
    assert (catalog_root / first['path']).read_bytes() == b'fixture-version-one'
    assert len(signals.load_catalog(catalog_root)['versions']) == 2
    (catalog_root / first['path']).write_bytes(b'tampered-copy')
    with pytest.raises(ValueError, match='hash mismatch'):
        signals.load_catalog(catalog_root)


def test_source_snapshot_rejects_symlink_before_writes(catalog_root, tmp_path):
    source = tmp_path / 'input.wv'; source.write_bytes(b'fixture')
    link = tmp_path / 'alias.wv'; link.symlink_to(source)
    with pytest.raises(ValueError, match='symlink'):
        signals.register(link, root=catalog_root)
    (catalog_root / 'signals/originals').symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError, match='symlink'):
        signals.register(source, root=catalog_root)
    assert not (tmp_path / signals.digest(source)).exists()


def test_derived_input_records_exact_source_version(catalog_root, tmp_path):
    source = tmp_path / 'input.wv'; source.write_bytes(b'fixture-original')
    info = signals.register(source, root=catalog_root)
    derived = catalog_root / 'signals/processed/test/input.bin'
    derived.parent.mkdir(parents=True); derived.write_bytes(b'fixture-derived')
    value = signals.record_derived(derived, info['sha256'], root=catalog_root)
    assert value['source_version'] == info['sha256']
    assert value['sha256'] == signals.digest(derived)
    with pytest.raises(FileExistsError):
        signals.record_derived(derived, info['sha256'], root=catalog_root)
    derived.write_bytes(b'changed-output')
    with pytest.raises(ValueError, match='Derived'):
        signals.load_catalog(catalog_root)


@pytest.fixture
def relocated(tmp_path):
    root = tmp_path / 'relocated'
    run = root / 'results' / package.CURRENT
    source = ROOT / 'results' / package.CURRENT
    for folder in ('dataset', 'models'):
        shutil.copytree(source / folder, run / folder)
    shutil.copyfile(source / 'comparison.json', run / 'comparison.json')
    old_prefix = 'artifacts/comparison/runs/' + package.CURRENT
    summary = json.loads((run / 'comparison.json').read_text())
    metadata = dict(schema='dpd-offline-delivery-v1',
        original_project_root=str(Path(summary['output']).parents[3]),
        comparison_directory='results/' + package.CURRENT,
        comparison_directories={'results/' + package.CURRENT: old_prefix}, files={}, relocations={})
    for path in run.rglob('*'):
        if path.is_file():
            name = path.relative_to(root).as_posix()
            metadata['files'][name] = dict(bytes=path.stat().st_size, sha256=signals.digest(path))
            metadata['relocations'][old_prefix + '/' + path.relative_to(run).as_posix()] = name
    manifest = root / 'DELIVERY_MANIFEST.json'
    manifest.write_text(json.dumps(metadata))
    return root, run, manifest, metadata


def test_exact_old_to_new_mapping_native_load_without_editing_metadata(relocated):
    root, run, manifest, metadata = relocated
    before = (run / 'comparison.json').read_bytes()
    summary, settings, pairs, candidates = c.load_run(run)
    assert len(pairs) == 8 and len(candidates) == 10
    assert settings.alignment == 'fixed-fractional-complex-v2'
    assert summary['output'] != str(run)
    assert all(p.is_relative_to(run / 'models') for p in c.resolve_saved_archives(run).values())
    assert (run / 'comparison.json').read_bytes() == before


@pytest.mark.parametrize('case', ['unlisted', 'traversal', 'symlink', 'hash', 'companion', 'external', 'wrong_run'])
def test_new_relocation_does_not_weaken_boundaries(relocated, case):
    root, run, manifest, metadata = relocated
    model = (run / 'models/ii.npz').relative_to(root).as_posix()
    if case == 'unlisted':
        del metadata['files'][model]
    elif case == 'traversal':
        key = next(iter(metadata['relocations']))
        metadata['relocations'][key] = '../outside'
    elif case == 'symlink':
        target = run / 'models/ii.npz'
        target.unlink(); target.symlink_to(ROOT / 'results' / package.CURRENT / 'models/ii.npz')
    elif case == 'hash':
        (run / 'models/ii.npz').write_bytes(b'changed-copy')
    elif case == 'companion':
        target = (run / 'models/ii.nn.front.npz').relative_to(root).as_posix()
        del metadata['files'][target]
        metadata['relocations'] = {k:v for k,v in metadata['relocations'].items() if v != target}
    elif case == 'external':
        key = next(iter(metadata['relocations']))
        metadata['relocations'][key] = '/outside'
    else:
        metadata['comparison_directories'] = {}
    manifest.write_text(json.dumps(metadata))
    with pytest.raises(ValueError):
        c.load_run(run)


def test_new_run_independent_manifest_supports_relocation(relocated, tmp_path):
    root, run, old_manifest, metadata = relocated
    summary = json.loads((run / 'comparison.json').read_text())
    # Only this temporary copy is treated as a new run producer.
    summary['output'] = str(run)
    summary['model_archives'] = {family:str(run / 'models' / Path(p).name) for family,p in summary['model_archives'].items()}
    (run / 'comparison.json').write_text(json.dumps(summary))
    signals.write_saved_manifest(run)
    moved = tmp_path / 'another-host' / run.name
    shutil.copytree(run, moved)
    assert len(c.load_run(moved)[3]) == 10
    (moved / 'models/ii.nn.front.npz').write_bytes(b'changed-copy')
    with pytest.raises(ValueError, match='hash/size'):
        c.load_run(moved)


def test_new_default_output_is_results_no_experiment(monkeypatch, tmp_path):
    monkeypatch.setattr(c, '__file__', str(tmp_path / 'comparison.py'))
    monkeypatch.setattr(c.uuid, 'uuid4', lambda: SimpleNamespace(hex='path-contract-only'))
    def blocked(*args):
        raise RuntimeError('Test stops before any teacher generation/ILC/fit')
    monkeypatch.setattr(c, 'prepare_teachers', blocked)
    with pytest.raises(RuntimeError, match='before any'):
        c.run()
    assert (tmp_path / 'results/path-contract-only').is_dir()
    assert not (tmp_path / 'artifacts').exists()
    with pytest.raises(FileExistsError):
        c.run()


def test_run_provenance_binds_real_dataset_bytes_only(tmp_path):
    source = ROOT / 'results' / package.CURRENT
    output = tmp_path / 'run'
    shutil.copytree(source / 'dataset', output / 'dataset')
    summary = json.loads((source / 'comparison.json').read_text())
    value = signals.write_run_provenance(output, summary['settings']['source'], summary['dataset_index'])
    assert value['external_original_versions'] == []
    assert len(value['source_versions']) == 8
    for item in value['source_versions']:
        for record in item['records'].values():
            assert signals.digest(output / record['binary']) == record['file_sha256']
            assert signals.digest(output / record['metadata']) == record['metadata_sha256']
    with pytest.raises(FileExistsError):
        signals.write_run_provenance(output, summary['settings']['source'], summary['dataset_index'])


def test_layout_all_moved_historical_bytes_unchanged():
    plan = package.layout()
    for old, info in plan['preserved_files'].items():
        path = ROOT / info['path']
        assert path.stat().st_size == info['bytes'], old
        assert signals.digest(path) == info['sha256'], old
    assert signals.digest(ROOT / 'dist/n6705c-correction-r1/dpd-comparison-n6705c-correction-r1.zip') == plan['legacy_archive_sha256']


def test_selected_payload_and_legacy_packager_share_structure():
    import package_fractional, package_offline
    files = package.selected_files()
    assert set(files) == set(package_fractional.selected_files()) == set(package_offline.selected_files())
    assert 'docs/USER_GUIDE.ko.md' in files
    assert 'signals/CATALOG.json' in files
    assert 'results/' + package.CURRENT + '/comparison.json' in files
    assert not any(n.startswith(('dist/', '.venv/', 'artifacts/comparison/runs/')) for n in files)
    assert not any(p.is_symlink() for p in files.values())
