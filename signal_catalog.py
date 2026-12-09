"""Content-addressed input snapshots and explicit, read-only source provenance.

This does not assign waveform roles, calibrate, fit a model or operate equipment.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parent


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def owned_file(root, relative):
    from comparison import _relocation_relative, _relocation_node
    path = _relocation_node(Path(root) / _relocation_relative(relative))
    if not path.is_file():
        raise ValueError('Missing owned regular file')
    return path


def load_catalog(root=ROOT):
    root = Path(root)
    catalog = json.loads(owned_file(root, 'signals/CATALOG.json').read_text())
    if catalog.get('schema') != 'dpd-signal-catalog-v1':
        raise ValueError('Unsupported signal catalog')
    for version, info in catalog['versions'].items():
        if not info['path'].startswith('signals/originals/'):
            raise ValueError('Original source outside versioned originals directory')
        path = owned_file(root, info['path'])
        if version != info['sha256'] or digest(path) != version or path.stat().st_size != info['bytes']:
            raise ValueError('Original source version hash mismatch')
    for info in catalog['derived']:
        if not info['path'].startswith('signals/processed/'):
            raise ValueError('Derived source outside processed directory')
        path = owned_file(root, info['path'])
        if (info['source_version'] not in catalog['versions'] or digest(path) != info['sha256']
                or path.stat().st_size != info['bytes']):
            raise ValueError('Derived file/source version mismatch')
    return catalog


def register(source, *, root=ROOT):
    from comparison import _relocation_node
    root = Path(root)
    source = _relocation_node(source)
    if source.suffix.lower() not in {'.wv', '.bin', '.mat'}:
        raise ValueError('Explicit waveform .wv/.bin/.mat required; no credential files')
    if not source.is_file():
        raise ValueError('Source regular file required')
    catalog = load_catalog(root)
    before = digest(source)
    destination = root / 'signals/originals' / before / source.name
    _relocation_node(destination)
    if before in catalog['versions']:
        return catalog['versions'][before]
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise FileExistsError('Refuse to replace an existing source version')
    with source.open('rb') as src, destination.open('xb') as dst:
        shutil.copyfileobj(src, dst)
    if digest(destination) != before or digest(source) != before:
        raise ValueError('Source changed during snapshot; catalog not updated')
    info = dict(path=destination.relative_to(root).as_posix(), sha256=before,
                bytes=destination.stat().st_size, role='unassigned_input_candidate_NOT_ILC_teacher',
                origin_basename=source.name, provenance='explicit user input snapshot; no role inference')
    catalog['versions'][before] = info
    (root / 'signals/CATALOG.json').write_text(json.dumps(catalog, indent=2) + '\n')
    assert load_catalog(root)['versions'][before] == info
    return info


def record_derived(path, version, *, root=ROOT):
    root = Path(root)
    catalog = load_catalog(root)
    if version not in catalog['versions']:
        raise ValueError('Unknown source version')
    relative = Path(path).absolute().relative_to(root.absolute()).as_posix()
    if not relative.startswith('signals/processed/'):
        raise ValueError('Derived signal must be inside signals/processed')
    path = owned_file(root, relative)
    if any(item['path'] == relative for item in catalog['derived']):
        raise FileExistsError('Derived provenance is immutable; choose a new output')
    info = dict(path=relative, sha256=digest(path), bytes=path.stat().st_size,
                source_version=version, role='derived_input_NOT_ILC_teacher')
    catalog['derived'].append(info)
    (root / 'signals/CATALOG.json').write_text(json.dumps(catalog, indent=2) + '\n')
    load_catalog(root)
    return info


def write_run_provenance(output, source, dataset_index):
    output = Path(output)
    inputs = []
    for item in dataset_index:
        records = {}
        for role, name in item['records'].items():
            path = owned_file(output, 'dataset/' + name)
            metadata = json.loads(path.read_text())
            binary = owned_file(output, 'dataset/' + metadata['bin_file'])
            records[role] = dict(metadata='dataset/' + name, metadata_sha256=digest(path),
                                 binary='dataset/' + binary.name, file_sha256=digest(binary),
                                 record_id=metadata['record_id'])
        inputs.append(dict(partition=item['partition'], records=records))
    value = dict(schema='dpd-run-source-v1', source=source, source_versions=inputs,
                 source_kind='synthetic mock snapshots; NOT external xorg.wv',
                 external_original_versions=[], overwritten_originals=False)
    with (output / 'SOURCE_PROVENANCE.json').open('x') as stream:
        json.dump(value, stream, indent=2)
        stream.write('\n')
    return value


def write_saved_manifest(output):
    """Seal a new run independently of its enclosing distribution snapshot."""
    output = Path(output).absolute()
    nodes = list(output.rglob('*'))
    if any(p.is_symlink() for p in nodes):
        raise ValueError('Saved run symlinks forbidden')
    files = {p.relative_to(output).as_posix(): p for p in nodes if p.is_file()}
    for name in files:
        owned_file(output, name)
    manifest = dict(schema='dpd-offline-delivery-v1', original_project_root=str(output.parent),
        comparison_directories={'.': output.name}, comparison_directory='.',
        relocations={output.name + '/' + n: n for n in files},
        files={n: dict(bytes=p.stat().st_size, sha256=digest(p)) for n, p in files.items()})
    with (output / 'RUN_MANIFEST.json').open('x') as stream:
        json.dump(manifest, stream, indent=2)
        stream.write('\n')
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('verify')
    add = sub.add_parser('register'); add.add_argument('source')
    derived = sub.add_parser('derived'); derived.add_argument('path'); derived.add_argument('--source-version', required=True)
    args = parser.parse_args()
    if args.command == 'verify':
        catalog = load_catalog()
        result = dict(status='verified', source_versions=list(catalog['versions']), derived_files=len(catalog['derived']))
    elif args.command == 'register':
        result = register(args.source)
    else:
        result = record_derived(args.path, args.source_version)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
