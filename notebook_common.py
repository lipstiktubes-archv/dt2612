"""Small notebook I/O boundaries; no model dispatch, fitting, or live transport.

All default observations are fresh analytic mock PA captures, not SG/SA echo.
Original datasets, accepted teachers, split and frozen calibration are read-only.
"""
from dataclasses import asdict, fields, replace
import csv
import hashlib
import json
from pathlib import Path
import uuid

import numpy as np
import alignment
import comparison
from data_contract import output_eligibility
from dpd_common import BinFormat, ExperimentConfig, check_limits
import instruments
from ilc_observation import FrozenObservationAdapter, RawAcquisition
from ilc_storage import Journal, load_record, iter_records
import metrics
import model_a
import model_a_storage
import power_monitor
import protection
import residual
import waveform_io


DEFAULT_DATASET = 'results/b0582edc0ead464c83b2d957fe0f3f46'
FORMAT = BinFormat('float64', 'little', 'IQ')
METRIC = '10log10(sum(abs(y-x)^2)/sum(abs(x)^2)); no gain/phase fit; original TX intersection'


def require_mock(mode):
    """No live session is implemented by these mock helpers; fail before any I/O."""
    if mode != 'mock':
        raise RuntimeError('실장비 차단: 별도 session/OperationApproval/identity/한도/교정/보호 gate 필요; mock 값을 재사용하지 마세요')


def digest_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_new_json(path, value):
    """Exclusive JSON creation. Re-running a save cannot replace an earlier result."""
    with Path(path).open('x', encoding='utf-8') as stream:
        json.dump(model_a_storage._encode(value), stream, indent=2, ensure_ascii=False, allow_nan=False)
        stream.write('\n')


def new_output(root, scenario):
    """New run UUID, separate from the shared condition hash. Disk side effect only."""
    path = Path(root) / 'results' / 'scenarios' / scenario / uuid.uuid4().hex
    path.mkdir(parents=True, exist_ok=False)
    return path


def require_new_model(path):
    """Guard native writers AND companions before any model file can be replaced."""
    path = Path(path)
    existing = list(path.parent.glob(path.stem + '*.npz'))
    if existing:
        raise FileExistsError('Refusing to overwrite native model/companions: ' + ', '.join(p.name for p in existing))


def read_dataset(directory):
    """Read/verify 8 independent target + accepted mock teacher pairs and fixed split.

    Returns summary, Settings, tuple[ReferencePair]. No native model loading,
    training or repeated teacher acquisition; local metadata/BIN hashes checked.
    Original accepted journal correspondence and convergence are also checked.
    """
    directory = Path(directory).resolve()
    summary = json.loads((directory / 'comparison.json').read_text())
    provenance = json.loads((directory / 'SOURCE_PROVENANCE.json').read_text())
    for item in provenance['source_versions']:
        for record in item['records'].values():
            for name, key in (('metadata', 'metadata_sha256'), ('binary', 'file_sha256')):
                path = (directory / record[name]).resolve()
                if not path.is_relative_to(directory) or digest_file(path) != record[key]:
                    raise ValueError(f'Source hash/path mismatch: {record[name]}')
    raw = dict(summary['settings'])
    for name in ('gmp_powers', 'gmp_cross_lags', 'elm_nodes', 'carrier_centers_hz'):
        raw[name] = tuple(raw[name])
    settings = comparison.Settings(**raw)
    pairs = []
    for item in summary['dataset_index']:
        target = load_record(directory / 'dataset' / item['records']['target'])
        teacher = load_record(directory / 'dataset' / item['records']['teacher'])
        for record in (target, teacher):
            if comparison.digest_iq(record.iq) != summary['raw_sha256'][record.record_id]:
                raise ValueError(f'Raw IQ hash mismatch: {record.record_id}')
        audit = item['adapter']
        if item['ilc']['status'] != 'converged' or teacher.record_id != audit['selected_drive_id']:
            raise ValueError('Teacher is not converged selected accepted drive')
        journal = directory / 'ilc' / target.waveform_id
        records = iter(iter_records(journal))
        canonical = next(records)
        np.testing.assert_array_equal(canonical.iq, target.iq)
        found = False
        for drive in records:
            observed = next(records)
            if drive.record_id == teacher.record_id:
                np.testing.assert_array_equal(drive.iq, teacher.iq)
                if output_eligibility(observed, drive)['status'] != 'eligible_not_scored':
                    raise ValueError('Teacher lacks corresponding accepted observation')
                found = observed.record_id == audit['selected_observation_id']
        if not found:
            raise ValueError('Selected teacher missing from original journal')
        pairs.append(model_a.ReferencePair(target, teacher, audit['supported_teacher_kind']))
    residual._owners(tuple(pairs), summary['split'])
    return summary, settings, tuple(pairs)


def frozen_adapter(path):
    """Load immutable PA-bypass calibration; never estimate using test output."""
    return FrozenObservationAdapter(alignment.load_manifest(path))


def common_condition(directory, pairs, split, settings, adapter, *, test_ids, preprocessing='identity-v1'):
    """Exact shared input/split/calibration/plant contract, not scenario or run ID."""
    return dict(schema='dpd-scenario-condition-v1', source_manifest_sha256=digest_file(Path(directory) / 'SOURCE_PROVENANCE.json'),
                sources=[dict(target=p.target.record_id, target_sha256=comparison.digest_iq(p.target.iq),
                              teacher=p.reference_drive.record_id, teacher_sha256=comparison.digest_iq(p.reference_drive.iq),
                              target_metadata={f.name: getattr(p.target, f.name) for f in fields(p.target) if f.name != 'iq'}) for p in pairs],
                split=split, test_ids=list(test_ids), sample_rate_hz=settings.tx_sample_rate_hz,
                units=pairs[0].target.units, reference_plane=pairs[0].target.reference_plane,
                preprocessing=preprocessing, plan_sha256=adapter.plan_sha256,
                mode='mock_NOT_measured', metric=METRIC,
                frame_policy='full original target frame; baseline target retained outside native prediction support; no zero padding',
                plant=dict(gain_real=settings.plant_gain_real, gain_imag=settings.plant_gain_imag,
                           nonlinear=settings.plant_nonlinear, delay=settings.measurement_delay_samples,
                           rx_gain_real=settings.measurement_gain_real, rx_gain_imag=settings.measurement_gain_imag,
                           capture_origin=-40, capture_samples=settings.tx_samples + 80))


def condition_id(condition):
    return hashlib.sha256(json.dumps(condition, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def make_frame(target, iq, indices):
    """complex(K,), original int(K,) -> full-length target/drive; baseline outside K.

    No normalization/resampling. Original role, units/plane/rate retained. New
    frame IDs remove archived trajectory identity; index coverage stays explicit.
    """
    indices = np.asarray(indices, dtype=np.int64)
    if len(indices) != len(iq) or not len(indices) or np.any(np.diff(indices) != 1):
        raise ValueError('Contiguous actual prediction indices required')
    if indices[0] < 0 or indices[-1] >= len(target.iq):
        raise ValueError('Prediction indices outside source')
    frame_id = uuid.uuid4().hex
    x = replace(target, record_id='target-' + frame_id, ilc_trajectory_id=None)
    values = target.iq.copy()
    values[indices] = iq
    u = replace(x, record_id='drive-' + frame_id, role='drive', iq=values)
    return x, u


def mock_transport(drive, limits):
    """Create mock SG/SA + protection gate and fictional RF requests; no network.

    Retains real digital limits; RF dBm settings here are FICTIONAL, never usable
    as a physical path calibration. CH3 OFF-only production logic is unchanged.
    """
    config = ExperimentConfig(len(drive.iq), drive.sample_rate_hz, len(drive.iq), drive.sample_rate_hz, 37)
    request = instruments.SGRequest(config, limits, 1e9, -30., 'waveform_average_power_dbm',
        'FICTIONAL mock convention', 0., 1., 'FICTIONAL mock calibration', 'FICTIONAL-PA-input',
        -10., -5., -10., -5., .01, 0.)
    sa_request = instruments.SARequest(len(drive.iq), drive.sample_rate_hz, 0.,
        (-500e3, 500e3), (-210e3, -150e3), (-270e3, -210e3), (-150e3, -90e3), 1024, 'hann_periodic')
    gate = protection.ProtectionGate(power_monitor.demo_monitor(now=0.), clock=lambda: 0.)
    gate.arm(operator='mock-notebook', approval_reference='FICTIONAL MOCK ONLY', now=0.)
    return (instruments.MockSG('mock://scenario-sg', uuid.uuid4().hex),
            instruments.MockSA('mock://scenario-sa', uuid.uuid4().hex), request, sa_request, gate)


def send_mock(sg, drive, request, gate, directory):
    """Export/read back IQ -> gated mock SG setup/transmit. New directory only.

    Explicit numeric-copy playback frame uses digital_envelope at a FICTIONAL
    plane, not a physical unit conversion. PA/model frames keep original units.
    Receipt maps source drive to transport drive; SA echo belongs only to latter.
    """
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=False)
    check_limits(drive.iq, request.digital_limits)
    waveform_io.write_bin(waveform_io.Waveform(drive.iq, drive.sample_rate_hz), directory / 'drive.bin', fmt=FORMAT)
    back = waveform_io.read_bin(directory / 'drive.bin', fmt=FORMAT, expected_samples=len(drive.iq), sample_rate_hz=drive.sample_rate_hz)
    np.testing.assert_array_equal(back.iq, drive.iq)
    playback = replace(drive, record_id='mock-playback-' + uuid.uuid4().hex,
                       units='digital_envelope', reference_plane='FICTIONAL-mock-playback',
                       valid_start=0, valid_stop=len(drive.iq), ilc_trajectory_id=None)
    instruments.setup_sg(sg, playback, request, monitor=gate, now=0.)
    receipt = sg.transmit(playback, now=0.)
    return dict(receipt, source_drive_id=drive.record_id, playback_drive_id=playback.record_id,
                framing='explicit numeric copy; NOT RF unit calibration')


def capture_echo(sa, sg, request, directory):
    """Mock SA dump + explicit-format readback; SG ECHO IS NOT PA OUTPUT."""
    instruments.setup_sa(sa, request)
    capture = sa.acquire(sg, Path(directory) / 'sa-echo.bin', fmt=FORMAT)
    back = waveform_io.read_bin(Path(directory) / 'sa-echo.bin', fmt=FORMAT, expected_samples=request.samples, sample_rate_hz=request.sample_rate_hz)
    np.testing.assert_array_equal(back.iq, capture['record'].iq)
    return capture


def save_raw(acquisition, directory):
    """Save fresh PA RawAcquisition metadata/BIN and read it back with origin."""
    journal = Journal(directory)
    name = journal.record(acquisition.record)
    return RawAcquisition.from_file(journal.path / name, time_origin_samples=acquisition.time_origin_samples)


def score_arrays(target, observed):
    """Unfitted energy-ratio NMSE on caller's exact common original-index mask."""
    energy = float(np.sum(abs(target)**2))
    if energy <= 0:
        raise ValueError('Zero target energy: metric unevaluated, not ranked')
    ratio = float(np.sum(abs(observed - target)**2) / energy)
    return dict(ratio=ratio, db=-float('inf') if ratio == 0 else float(10*np.log10(ratio)))


def training_traces(state):
    """Extract real saved Adam audit traces, without fitting or fabricating curves."""
    from dataclasses import fields, is_dataclass
    found = []
    def visit(value, label):
        if isinstance(value, dict):
            if 'trace' in value and isinstance(value['trace'], list):
                found.append(dict(label=label, trace=value['trace']))
            for key, item in value.items():
                if key != 'trace':
                    visit(item, label + '.' + str(key))
        elif is_dataclass(value):
            for field in fields(value):
                visit(getattr(value, field.name), label + '.' + field.name)
        elif isinstance(value, (list, tuple)):
            for index, item in enumerate(value):
                visit(item, label + '.' + str(index))
    visit(state, 'state')
    return found


def save_result(output, scenario, condition, frame_target, frame_drive, indices, corrected, *, fit_seconds, apply_seconds, cost, status, reason=None, history=None, config=None):
    """Save exact native valid mask + fresh corrected PA arrays, immutable report.

    Original-mask metric is NOT a cross-support ranking. Comparison recomputes
    metrics from saved arrays on an actual intersection, excluding unsupported.
    """
    output = Path(output)
    rows = np.asarray(indices, dtype=np.int64)
    if corrected is not None:
        a, b = corrected.interval
        rows = np.intersect1d(rows, np.arange(a, b))
        x = corrected.target.iq[rows - a]
        u = corrected.drive.iq[rows - a]
        y = corrected.observed.iq[rows - a]
        native_metric = metrics.nmse(corrected.target, corrected.observed, corrected.drive,
            comparison=metrics.ComparisonSpec(corrected.target.record_id, corrected.drive.record_id,
                corrected.observed.record_id, (int(rows[0] - a), int(rows[-1] - a) + 1)))
        if native_metric['status'] != 'evaluated':
            raise ValueError(native_metric['reason'])
        own = dict(ratio=native_metric['error_energy'] / native_metric['reference_energy'],
                   db=native_metric['nmse_db'])
    else:
        x, u, y, own = frame_target.iq[rows], frame_drive.iq[rows], np.array([], dtype=complex), None
    if not len(rows):
        raise ValueError('Empty actual valid mask')
    arrays = output / 'evaluation.npz'
    with arrays.open('xb') as stream:
        np.savez_compressed(stream, indices=rows, target=x, drive=u, observed=y)
    report = dict(schema='dpd-scenario-result-v1', scenario=scenario, run_id=output.name,
                  condition=condition, condition_id=condition_id(condition), pa_status=status, reason=reason,
                  original_mask_metric=own, fit_seconds=fit_seconds, apply_seconds=apply_seconds,
                  feedback=cost, history=history or [], config=config,
                  target_id=frame_target.record_id, drive_id=frame_drive.record_id,
                  arrays='evaluation.npz', arrays_sha256=digest_file(arrays), measured=False)
    write_new_json(output / 'result.json', report)
    return output / 'result.json'


def load_result(path):
    """Read exact result/array hashes; never refit, acquire, alter old files."""
    path = Path(path)
    report = model_a_storage._decode(json.loads(path.read_text(encoding='utf-8')))
    if report['condition_id'] != condition_id(report['condition']):
        raise ValueError(f'Condition hash mismatch: {path}')
    if Path(report['arrays']).name != report['arrays']:
        raise ValueError('Result arrays must be local')
    arrays_path = path.parent / report['arrays']
    if digest_file(arrays_path) != report['arrays_sha256']:
        raise ValueError(f'Result payload hash mismatch: {path}')
    with np.load(arrays_path, allow_pickle=False) as archive:
        arrays = {key: archive[key] for key in archive.files}
    indices = arrays['indices']
    if (indices.dtype.kind not in 'iu' or indices.ndim != 1 or not len(indices)
            or np.any(np.diff(indices) != 1)):
        raise ValueError(f'Invalid actual original-index mask: {path}')
    for key in ('target', 'drive'):
        if arrays[key].shape != indices.shape or not np.all(np.isfinite(arrays[key])):
            raise ValueError(f'Invalid {key} shape/values: {path}')
    if report['pa_status'] == 'evaluated' and (arrays['observed'].shape != indices.shape
            or not np.all(np.isfinite(arrays['observed']))):
        raise ValueError(f'Invalid observed shape/values: {path}')
    # Read the exact saved fresh acquisition, not SG echo or an archived PA file.
    raw = load_record(path.parent / 'fresh-pa-raw' / 'record-000000.json')
    if raw.corresponding_drive_id != report['drive_id'] or raw.role != 'observed_pa_output':
        raise ValueError(f'Fresh PA/drive correspondence mismatch: {path}')
    if raw.provenance != 'mock' or report['measured'] is not False:
        raise ValueError(f'Mock/real provenance mismatch: {path}')
    for key in ('sample_rate_hz', 'units', 'reference_plane'):
        if getattr(raw, key) != report['condition'][key]:
            raise ValueError(f'Fresh PA condition mismatch: {key}: {path}')
    return report, arrays


def check_conditions(reports):
    """Reject explicit differing contract keys; never fix gain/axes to pass."""
    if not reports:
        raise ValueError('실행 결과 없음: scenario_i 또는 scenario_ii Notebook을 먼저 실행하세요')
    first = reports[0]
    for report in reports[1:]:
        keys = set(first['condition']) | set(report['condition'])
        differences = [k for k in sorted(keys) if first['condition'].get(k) != report['condition'].get(k)]
        if differences:
            raise ValueError(f"비교 조건 불일치 {first['scenario']} / {report['scenario']}: {', '.join(differences)}")


def comparison_indices(results):
    eligible = [a['indices'] for r, a in results if r['pa_status'] == 'evaluated']
    if not eligible:
        raise ValueError('No eligible fresh mock PA result')
    rows = eligible[0]
    for indices in eligible[1:]:
        rows = np.intersect1d(rows, indices)
    if not len(rows):
        raise ValueError('No actual common original-index intersection')
    return rows


def compare_results(paths):
    """Load chosen runs, reject mismatches, recompute common-support PA NMSE."""
    results = [load_result(p) for p in paths]
    check_conditions([r for r, _ in results])
    rows = comparison_indices(results)
    table = []
    reference = None
    for report, arrays in results:
        value = None
        if report['pa_status'] == 'evaluated':
            pos = np.searchsorted(arrays['indices'], rows)
            x, y = arrays['target'][pos], arrays['observed'][pos]
            if reference is None:
                reference = x
            np.testing.assert_array_equal(reference, x)
            value = score_arrays(x, y)['db']
        table.append(dict(scenario=report['scenario'], run_id=report['run_id'], status=report['pa_status'],
                          common_nmse_db=value, original_mask_nmse_db=(report['original_mask_metric'] or {}).get('db'),
                          common_samples=len(rows) if value is not None else 0,
                          native_samples=len(arrays['indices']), fit_seconds=report['fit_seconds'],
                          apply_seconds=report['apply_seconds'], feedback_observations=report['feedback']['observations'],
                          feedback_cost=report['feedback']['cost'], reason=report['reason']))
    return table, rows, results


def save_comparison(directory, table, rows):
    """New comparison directory only; no scenario result mutation."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=False)
    write_new_json(directory / 'comparison.json', dict(table=table, common_original_indices=rows.tolist(), measured=False))
    with (directory / 'table.csv').open('x', newline='', encoding='utf-8-sig') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(table[0]))
        writer.writeheader()
        writer.writerows(table)
    return directory
