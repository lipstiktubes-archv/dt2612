"""Streaming ILC journal: explicit float64 little-endian IQ bin + JSON metadata."""
from dataclasses import asdict, fields
from datetime import datetime, timezone
import json
from pathlib import Path
import numpy as np
from data_contract import IQRecord
from dpd_common import BinFormat, write_bin, read_bin

FORMAT = BinFormat(dtype='float64', endian='little', interleave='IQ')


def json_value(value):
    if isinstance(value, dict):
        return {k: json_value(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [json_value(v) for v in value]
    if isinstance(value, (float, np.floating)) and not np.isfinite(value):
        return {'nonfinite': str(value)}
    if isinstance(value, np.generic):
        return value.item()
    return value


def write_json(path, value):
    Path(path).write_text(json.dumps(json_value(value), indent=2, allow_nan=False) + '\n')


class Journal:
    def __init__(self, path):
        self.path = Path(path).resolve()
        # Never overwrite an earlier trajectory, including a failed run.
        self.path.mkdir(parents=True, exist_ok=False)
        self.sequence = 0

    def event(self, **fields):
        fields = {'recorded_at_utc': datetime.now(timezone.utc).isoformat(), **fields}
        with (self.path / 'events.jsonl').open('a') as stream:
            stream.write(json.dumps(json_value(fields), allow_nan=False) + '\n')

    def record(self, record, *, prefix='record'):
        stem = f'{prefix}-{self.sequence:06d}'
        self.sequence += 1
        write_bin(self.path / f'{stem}.bin', record.iq, fmt=FORMAT)
        metadata = {f.name: getattr(record, f.name) for f in fields(record) if f.name != 'iq'}
        metadata.update(bin_file=f'{stem}.bin', samples=record.iq.size, bin_format=asdict(FORMAT))
        write_json(self.path / f'{stem}.json', metadata)
        return f'{stem}.json'

    def candidate(self, value):
        """Preserve even nonfinite numeric candidates as forensic, NOT sendable IQ."""
        a = np.asarray(value)
        stem = f'candidate-{self.sequence:06d}'
        self.sequence += 1
        if a.dtype.kind not in 'fcui':
            write_json(self.path / f'{stem}.json', {'status': 'unserializable_rejected_candidate', 'dtype': str(a.dtype)})
            return f'{stem}.json'
        a = np.asarray(a, dtype=np.complex128)
        components = np.column_stack((a.real.ravel(), a.imag.ravel())).astype('<f8')
        (self.path / f'{stem}.bin').write_bytes(components.tobytes())
        write_json(self.path / f'{stem}.json', dict(status='unchecked_callback_return_not_sendable',
                   shape=a.shape, samples=a.size, bin_file=f'{stem}.bin', bin_format=asdict(FORMAT)))
        return f'{stem}.json'


def load_record(path):
    """JSON metadata + local explicit-format BIN -> owned IQRecord(N,).

    Hz clock, units/reference plane, role, corresponding drive and original
    valid interval come from metadata, never filename inference. JSON paths
    cannot point to an external BIN. Read-only: no normalization/alignment,
    teacher eligibility inference, transport or existing-record modification.
    """
    path = Path(path)
    metadata = json.loads(path.read_text())
    fmt = BinFormat(**metadata.pop('bin_format'))
    filename = metadata.pop('bin_file')
    if Path(filename).name != filename:
        raise ValueError('Archive bin filename must be local')
    iq = read_bin(path.parent / filename, fmt=fmt, expected_samples=metadata.pop('samples'))
    metadata['normalization_history'] = tuple(metadata['normalization_history'])
    return IQRecord(iq=iq, **metadata)


def iter_records(directory):
    """Stream only canonical target and accepted drive/output pairs.

    Raw inputs, rejected/late captures and unobserved candidates are forensic
    artifacts, never silently included in a downstream training dataset.
    """
    directory = Path(directory)
    with (directory / 'events.jsonl').open() as stream:
        for line in stream:
            event = json.loads(line)
            if event['kind'] == 'prepared_inputs':
                yield load_record(directory / event['target'])
            elif event['kind'] == 'accepted_observation':
                yield load_record(directory / event['drive'])
                # Return the actual full raw capture for drive correspondence.
                # Corrected/cropped output and its original-index map remain
                # separately archived in the accepted event alignment audit.
                yield load_record(directory / event.get('raw_observation', event['observation']))
