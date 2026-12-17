"""Explicit PA u→y registration, fixed alignment and leakage-aware offline splits.

No equipment access, format inference, output normalization or PA calibration.
Stored original/processed versions are immutable and verified on load.
"""
from dataclasses import asdict
import hashlib
import itertools
import json
import math
from pathlib import Path
import shutil
import tempfile
import numpy as np
from dpd_common import BinFormat, integer, positive, validate_iq
from waveform_io import Waveform, IOLimits, read_bin, read_wv
from signal_catalog import digest
from data_contract import IQRecord, grouped_split
from alignment import interpolation_response


def canonical(value):
    """Canonical finite JSON bytes used for all immutable identities."""
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def identity(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def write_json(path, value):
    """Create a new JSON artifact exclusively; never replace an old version."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('xb') as stream:
        stream.write(canonical(value))
    return path


def checked_file(root, relative, sha256):
    """Resolve an owned regular non-symlink artifact and check its exact hash."""
    root = Path(root).resolve()
    rel = Path(relative)
    if rel.is_absolute() or any(p in ('.', '..') for p in rel.parts):
        raise ValueError('Unsafe artifact path')
    path = root / rel
    if any(p.is_symlink() for p in [path, *path.parents] if p != root.parent):
        raise ValueError('Symlink artifact forbidden')
    if not path.is_file() or digest(path) != sha256:
        raise ValueError('Artifact hash mismatch or missing file')
    return path


def read_source(path, schema):
    """Read explicit BIN schema or supported WV subset without changing original.

    BIN requires dtype/endian/interleave/header_bytes/count/rate. Header bytes
    are stripped only into private staging for the existing waveform_io reader.
    WV uses embedded CLOCK; caller's rate/count overrides must agree exactly.
    """
    path = Path(path)
    if path.suffix.lower() not in ('.bin', '.wv') or path.is_symlink():
        raise ValueError('Explicit regular .bin/.wv source required')
    limits = IOLimits()
    if not path.is_file() or not 0 < path.stat().st_size <= limits.max_file_bytes:
        raise ValueError('Source file outside I/O bounds')
    before = digest(path)
    if path.suffix.lower() == '.wv':
        if set(schema) - {'sample_rate_hz', 'expected_samples'}:
            raise ValueError('Unsupported WV interpretation override')
        record = read_wv(path, expected_sha256=before)
        if 'sample_rate_hz' in schema and schema['sample_rate_hz'] != record.sample_rate_hz:
            raise ValueError('WV CLOCK conflicts with declared rate')
        if 'expected_samples' in schema and schema['expected_samples'] != len(record.iq):
            raise ValueError('WV sample count mismatch')
    else:
        keys = {'dtype', 'endian', 'interleave', 'header_bytes', 'expected_samples', 'sample_rate_hz'}
        if set(schema) != keys:
            raise ValueError('BIN schema ambiguous: explicit dtype/endian/IQ/header/count/rate required')
        integer(schema['header_bytes'], 'header_bytes', 0)
        if schema['header_bytes'] > limits.max_header_bytes:
            raise ValueError('Header outside allowed bounds')
        fmt = BinFormat(schema['dtype'], schema['endian'], schema['interleave'])
        kwargs = dict(fmt=fmt, expected_samples=schema['expected_samples'], sample_rate_hz=schema['sample_rate_hz'])
        if schema['header_bytes']:
            with tempfile.TemporaryDirectory(prefix='pa-bin-') as folder:
                payload = Path(folder)/'payload.bin'
                payload.write_bytes(path.read_bytes()[schema['header_bytes']:])
                record = read_bin(payload, **kwargs)
        else:
            record = read_bin(path, **kwargs)
    if digest(path) != before:
        raise ValueError('Source changed during read')
    return Waveform(record.iq, record.sample_rate_hz,
                    dict(record.metadata, source_sha256=before, interpretation=schema,
                         header_bytes=schema.get('header_bytes', 0)), str(path))


def diagnose_bin(path, *, header_bytes, sample_rate_hz):
    """Return float32/64 × endian × IQ/planar candidates, NEVER a winner.

    Statistics and spectra cannot identify the correct layout. Unknown clock is
    permitted for diagnosis only, not for reading/registering/training.
    """
    integer(header_bytes, 'header_bytes', 0)
    if sample_rate_hz is not None:
        positive(sample_rate_hz, 'sample_rate_hz')
    path = Path(path)
    if path.suffix.lower() != '.bin' or path.is_symlink():
        raise ValueError('Explicit BIN regular file required')
    size = path.stat().st_size
    if not 0 < size <= IOLimits().max_file_bytes or header_bytes > IOLimits().max_header_bytes:
        raise ValueError('Diagnostic file/header exceeds limits')
    payload = path.read_bytes()[header_bytes:]
    candidates = []
    for dtype, endian, layout in itertools.product(('float32','float64'), ('little','big'),
                                                   ('IQ','QI','planar_IQ','planar_QI')):
        fmt = BinFormat(dtype, endian, layout)
        stride = 2*fmt.numpy_dtype.itemsize
        if not payload or len(payload) % stride:
            continue
        with np.errstate(invalid='ignore', over='ignore'):
            c = np.frombuffer(payload, dtype=fmt.numpy_dtype).astype(np.float64)
        a, b = np.split(c,2) if layout.startswith('planar') else (c[::2],c[1::2])
        z = b+1j*a if layout.endswith('QI') else a+1j*b
        finite = np.isfinite(z)
        stats = dict(finite_fraction=float(finite.mean()), peak=None, rms=None, spectral_peak_cycles=None)
        if finite.all() and np.max(abs(z)) < 1e100:
            stats.update(peak=float(np.max(abs(z))), rms=float(np.sqrt(np.mean(abs(z)**2))))
            stats['spectral_peak_cycles'] = float(np.fft.fftfreq(len(z))[np.argmax(abs(np.fft.fft(z)))])
        candidates.append(dict(dtype=dtype, endian=endian, interleave=layout,
                               expected_samples=len(z), header_bytes=header_bytes,
                               sample_rate_hz=sample_rate_hz, statistics=stats))
    return dict(status='ambiguous_explicit_schema_required', source_sha256=digest(path),
                clock_known=sample_rate_hz is not None, candidates=candidates,
                warning='Statistics do not determine role/layout/clock; obtain exporter schema')


def validate_metadata(meta):
    """Reject target/teacher roles and missing actual-drive correspondence."""
    required = ('pair_id','waveform_id','trajectory_id','capture_group_id','frame_id','time_origin','version',
                'input_units','output_units','input_plane','output_plane','drive_id','corresponding_drive_id')
    if any(not isinstance(meta.get(k), str) or not meta[k].strip() for k in required):
        raise ValueError('Explicit pair identity/units/reference planes/time origin required')
    if meta.get('input_role') != 'actual_pa_input' or meta.get('output_role') != 'observed_pa_output':
        raise ValueError('Wrong role: require actual PA input u and corresponding observed output y, not target/teacher')
    if meta['drive_id'] != meta['corresponding_drive_id']:
        raise ValueError('Output does not identify this actual drive')
    if meta.get('provenance') not in ('synthetic','measured'):
        raise ValueError('Explicit synthetic or measured provenance required')
    integer(meta.get('iteration'), 'iteration', 0)
    conditions = meta.get('conditions')
    keys = ('center_frequency_hz','bandwidth_hz','drive_setting','output_setting','temperature_c','instrument_chain')
    if not isinstance(conditions, dict) or any(k not in conditions or conditions[k] in (None, '') for k in keys):
        raise ValueError('Explicit measurement conditions required; unknown values must be labelled unknown')
    if not isinstance(meta.get('conditions_confirmed'), bool):
        raise ValueError('Explicit conditions_confirmed boolean required')
    canonical(meta)


def validate_alignment(plan):
    """Validate frozen user/train/calibration delay/phasor; no estimation here."""
    if set(plan) != {'delay_samples','phase_rad','common_scale','basis','evidence','bandwidth'}:
        raise ValueError('Explicit frozen delay/phase/common scale/basis/evidence/bandwidth required')
    if plan['basis'] not in ('training', 'independent_calibration') or not isinstance(plan['evidence'], str) or not plan['evidence'].strip():
        raise ValueError('Alignment must have training or independent calibration evidence, not holdout fit')
    if not all(isinstance(plan[k], (int,float,np.number)) and not isinstance(plan[k], (bool,complex,np.complexfloating))
               and math.isfinite(plan[k]) for k in ('delay_samples','phase_rad','common_scale')):
        raise ValueError('Explicit finite numeric alignment required; fill template null fields')
    positive(plan['common_scale'], 'common_scale')
    if abs(plan['delay_samples']) > 1e6:
        raise ValueError('Delay outside allowed bounds')
    fraction = plan['delay_samples'] - math.floor(plan['delay_samples']+.5)
    if fraction:
        response = interpolation_response(fraction, bandwidth=plan['bandwidth'])
        if response['max_amplitude_error'] > 5e-5 or response['max_phase_error_rad'] > 5e-5:
            raise ValueError('Unsupported fractional interpolation error')


def register_pair(root, input_path, output_path, *, input_schema, output_schema, metadata, alignment):
    """Snapshot explicit actual u→y sources plus settings; return immutable version.

    No role inference: user must establish actual applied drive/output pairing.
    This project-local registry does not relabel the existing input CATALOG.
    """
    validate_metadata(metadata); validate_alignment(alignment)
    u, y = read_source(input_path, input_schema), read_source(output_path, output_schema)
    if u.sample_rate_hz != y.sample_rate_hz:
        raise ValueError('Rate mismatch; no implicit resampling')
    root = Path(root)
    sources = []
    for path, record in ((input_path,u),(output_path,y)):
        sha = record.metadata['source_sha256']
        destination = root/'signals/originals'/sha/Path(path).name
        destination.parent.mkdir(parents=True, exist_ok=True)
        if not destination.exists():
            with Path(path).open('rb') as src, destination.open('xb') as dst:
                shutil.copyfileobj(src,dst)
        checked_file(root, destination.relative_to(root).as_posix(), sha)
        if digest(path) != sha:
            raise ValueError('Original source changed during snapshot')
        sources.append(dict(path=destination.relative_to(root).as_posix(), sha256=sha,
                            reader_metadata=record.metadata))
    spec = dict(schema='pa-forward-pair-v1', metadata=metadata, alignment=alignment,
                sources=sources, sample_rate_hz=u.sample_rate_hz)
    version = identity(spec)
    manifest_path = root/'signals/processed/pa-surrogate'/version/'pair.json'
    if manifest_path.exists():
        load_pair(root, version)
        return version
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    iq_path = manifest_path.parent/'iq.npz'
    with iq_path.open('xb') as stream:
        np.savez(stream, u=u.iq, y=y.iq)
    manifest = dict(spec, version=version,
                    processed=dict(path=iq_path.relative_to(root).as_posix(), sha256=digest(iq_path)))
    write_json(manifest_path, manifest)
    load_pair(root, version)
    return version


def load_pair(root, version):
    """Verify settings, original hashes, processed IQ and return standard complex arrays."""
    if not isinstance(version, str) or len(version) != 64 or any(c not in '0123456789abcdef' for c in version):
        raise ValueError('Exact lowercase SHA256 pair version required')
    path = Path(root)/'signals/processed/pa-surrogate'/version/'pair.json'
    if path.is_symlink():
        raise ValueError('Symlink manifest forbidden')
    meta = json.loads(path.read_text())
    spec = {k:v for k,v in meta.items() if k not in ('version','processed')}
    if identity(spec) != version or meta['version'] != version:
        raise ValueError('Pair manifest hash mismatch')
    validate_metadata(meta['metadata']); validate_alignment(meta['alignment'])
    for src in meta['sources']:
        checked_file(root,src['path'],src['sha256'])
    processed = checked_file(root,meta['processed']['path'],meta['processed']['sha256'])
    with np.load(processed, allow_pickle=False) as data:
        u, y = validate_iq(data['u']).copy(), validate_iq(data['y']).copy()
    # Reinterpret immutable originals, checking that the processed data is not a relabelled payload.
    for src, z in zip(meta['sources'], (u,y)):
        rec = read_source(Path(root)/src['path'], src['reader_metadata']['interpretation'])
        if not np.array_equal(rec.iq,z) or rec.sample_rate_hz != meta['sample_rate_hz']:
            raise ValueError('Processed/original interpretation mismatch')
    return dict(meta,u=u,y=y)


def align_pair(pair):
    """Apply frozen y[n+delay] phasor and ONE common scale to u and y.

    No PA gain fitting/removal. Fractional 65-tap finite sinc uses existing
    alignment response contract; raw observation indices and valid support saved.
    Units/reference planes remain the declared measurement planes, not physical PA.
    """
    plan = pair['alignment']; validate_alignment(plan)
    u, y = validate_iq(pair['u']), validate_iq(pair['y'])
    delay = plan['delay_samples']; center = math.floor(delay+.5); fraction = delay-center
    context = 32 if fraction else 0
    start, stop = max(0, context-center), min(len(u), len(y)-center-context)
    if stop-start < 4:
        raise ValueError('Insufficient real alignment context')
    index = np.arange(start,stop)
    response = None
    if fraction:
        bandwidth = plan['bandwidth']
        response = interpolation_response(fraction, bandwidth=bandwidth)
        power = abs(np.fft.fft(y*np.hanning(len(y))))**2
        if len(y) < 64 or power.sum() <= 0 or power[abs(np.fft.fftfreq(len(y))) > bandwidth].sum()/power.sum() > 1e-3:
            raise ValueError('Unsupported fractional signal bandwidth')
        offsets = np.arange(-32,33)
        kernel = np.sinc(fraction-offsets)*np.kaiser(65,8.6); kernel /= kernel.sum()
        windows = np.lib.stride_tricks.sliding_window_view(y[start+center-32:stop+center+32],65)
        aligned_y = windows @ kernel
    else:
        kernel = np.ones(1)
        aligned_y = y[index+center]
    result = dict(pair)
    result.update(u=u[index]/plan['common_scale'],
                  y=aligned_y*np.exp(-1j*plan['phase_rad'])/plan['common_scale'],
                  input_indices=index, output_center_indices=index+center,
                  output_sample_coordinates=index+delay,
                  alignment_audit=dict(plan=plan, context=context, input_valid=[start,stop],
                                       output_support=[start+center-context,stop+center+context],
                                       kernel=kernel.tolist(), response=response, gain_fitted=False,
                                       reference_plane='declared measurement planes; no physical PA calibration'))
    return result


def leakage_keys(pair):
    m = pair['metadata']
    return {('waveform',m['waveform_id']), ('trajectory',m['trajectory_id']),
            ('capture',m['capture_group_id']),
            *(('source',s['sha256']) for s in pair['sources'])}


def _groups(pairs):
    groups = []
    for p in pairs:
        keys = leakage_keys(p)
        hits = [g for g in groups if g[0] & keys]
        members = [p]
        for g in hits:
            keys |= g[0]; members += g[1]; groups.remove(g)
        groups.append((keys,members))
    return groups


def _pair_fingerprint(pair):
    return identity(dict(version=pair['version'], metadata=pair['metadata'], alignment=pair['alignment'],
                         alignment_audit=pair['alignment_audit'],
                         u_sha=hashlib.sha256(np.asarray(pair['u'],dtype='<c16').tobytes()).hexdigest(),
                         y_sha=hashlib.sha256(np.asarray(pair['y'],dtype='<c16').tobytes()).hexdigest()))


def freeze_split(pairs, *, memory, seed):
    """Freeze connected-group holdout; one group permits ONLY internal time blocks.

    Block fallback uses matching origins/lengths and the same cut for all related
    iterations, with memory+alignment context embargo. It cannot certify novel
    waveform generalization or physically independent captures.
    """
    integer(memory,'memory'); integer(seed,'seed',0)
    if not pairs or len({p['version'] for p in pairs}) != len(pairs):
        raise ValueError('Nonempty unique registered pairs required')
    groups = _groups(pairs)
    context = max(p['alignment_audit']['context']+math.ceil(abs(p['alignment']['delay_samples'])) for p in pairs)
    embargo = memory-1+2*context
    train, holdout = {}, {}
    if len(groups) >= 3:
        records = []
        for keys, members in groups:
            group_id = identity(sorted(keys))
            for p in members:
                m = p['metadata']
                records.append(IQRecord(p['version'],'drive',p['u'], 'mock' if m['provenance']=='synthetic' else 'measured',
                    group_id,group_id,identity(m['conditions']),p['sample_rate_hz'],m['input_units'],m['input_plane'],
                    0,len(p['u']),'identity','none',0.,0.,1.,1.,(),p['sources'][0]['path'],'registered',m['time_origin'],
                    ilc_trajectory_id=group_id))
        partition = grouped_split(records, seed=seed)
        train_ids = set(partition['train'])
        for p in pairs:
            (train if p['version'] in train_ids else holdout)[p['version']] = [memory-1,len(p['u'])]
        kind = 'independent_group_holdout'
    else:
        for keys,members in groups:
            if len({(len(p['u']),p['metadata']['time_origin'],p['alignment']['delay_samples']) for p in members}) != 1:
                raise ValueError('Internal time blocks require matching raw time origins/lengths/delay within group')
        for p in pairs:
            n = len(p['u']); cut = int(n*.65)
            if cut <= memory or cut+embargo+memory >= n:
                raise ValueError('Insufficient samples for embargoed internal holdout')
            train[p['version']] = [memory-1,cut]
            holdout[p['version']] = [cut+embargo,n]
        kind = 'internal_time_block_only'
    spec = dict(schema='pa-fixed-split-v1', seed=seed, memory=memory, embargo=embargo,
                independent_groups=len(groups), evaluation_kind=kind, train=train, holdout=holdout,
                fingerprints={p['version']:_pair_fingerprint(p) for p in pairs},
                condition_ids=sorted({identity(p['metadata']['conditions']) for p in pairs}))
    return dict(spec, split_hash=identity(spec))


def validate_split(split, pairs):
    spec = {k:v for k,v in split.items() if k != 'split_hash'}
    if identity(spec) != split['split_hash']:
        raise ValueError('Fixed split hash mismatch')
    by_id = {p['version']:p for p in pairs}
    for version, fingerprint in split['fingerprints'].items():
        if version not in by_id or _pair_fingerprint(by_id[version]) != fingerprint:
            raise ValueError('Frozen pair fingerprint mismatch')
    if set(by_id) != set(split['fingerprints']):
        raise ValueError('Unregistered additions: use extend_training')
    for partition in ('train','holdout'):
        for version,(a,b) in split[partition].items():
            if not split['memory']-1 <= a < b <= len(by_id[version]['u']):
                raise ValueError('Invalid fixed split interval')


def extend_training(split, existing, additions):
    """Append independent training pairs only; retain ALL old holdout rows forever.

    New related holdout waveform/trajectory/source is refused, not silently
    assigned a fresh group. New conditions are retained but baseline fit rejects
    mixing conditions; use a separate registry/model for that domain.
    """
    validate_split(split, existing)
    blocked = set().union(*(leakage_keys(p) for p in existing if p['version'] in split['holdout']))
    versions = set(split['fingerprints'])
    for p in additions:
        if p['version'] in versions or leakage_keys(p) & blocked:
            raise ValueError('New data duplicate or related to fixed holdout')
        versions.add(p['version'])
    spec = json.loads(canonical({k:v for k,v in split.items() if k != 'split_hash'}))
    for p in additions:
        spec['train'][p['version']] = [split['memory']-1,len(p['u'])]
        spec['fingerprints'][p['version']] = _pair_fingerprint(p)
    spec['parent_split_hash'] = split['split_hash']
    spec['condition_ids'] = sorted({identity(p['metadata']['conditions']) for p in existing+additions})
    result = dict(spec, split_hash=identity(spec))
    validate_split(result,existing+additions)
    return result
