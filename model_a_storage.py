"""Versioned non-pickle Model A archive with actual fixed arrays and SHA-256 checks.

Checks detect accidental array corruption, not authenticity of an untrusted author.
"""
from dataclasses import asdict
import hashlib
import json
import math
from pathlib import Path
import numpy as np
from model_a import ModelConfig, ModelState, frozen_array


def _encode(v):
    if isinstance(v,complex): return {'_complex': [v.real,v.imag]}
    if isinstance(v,float) and not math.isfinite(v): return {'_float':str(v)}
    if isinstance(v,dict): return {k:_encode(x) for k,x in v.items()}
    if isinstance(v,(list,tuple)): return [_encode(x) for x in v]
    return v


def _decode(v):
    if isinstance(v,dict):
        if set(v) == {'_complex'}: return complex(*v['_complex'])
        if set(v) == {'_float'}: return float(v['_float'])
        return {k:_decode(x) for k,x in v.items()}
    if isinstance(v,list): return [_decode(x) for x in v]
    return v


def _digest(a):
    header = json.dumps([a.dtype.str,list(a.shape)],separators=(',',':')).encode()
    return hashlib.sha256(header+a.tobytes(order='C')).hexdigest()


def save_state(state, path):
    if not isinstance(state,ModelState): raise ValueError('Fitted ModelState required')
    arrays = dict(feature_rms=state.feature_rms,column_rms=state.column_rms,coefficients=state.coefficients)
    arrays.update({f'weight_{i}':a for i,a in enumerate(state.weights)})
    arrays.update({f'bias_{i}':a for i,a in enumerate(state.biases)})
    metadata = dict(version=1,config=asdict(state.config),active_columns=state.active_columns,
        labels=state.labels,training_record_ids=state.training_record_ids,input_contract=state.input_contract,
        output_units=state.output_units,output_reference_plane=state.output_reference_plane,
        teacher_kind=state.teacher_kind,diagnostics=state.diagnostics,fit_seconds=state.fit_seconds,
        rng='numpy.default_rng/PCG64; actual arrays authoritative',dtype='float64/complex128',
        array_sha256={k:_digest(a) for k,a in arrays.items()})
    path = Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('wb') as stream:
        np.savez_compressed(stream,manifest=np.asarray(json.dumps(_encode(metadata),allow_nan=False)),**arrays)
    return path


def load_state(path):
    with np.load(path,allow_pickle=False) as archive:
        m = _decode(json.loads(str(archive['manifest'].item())))
        if m['version'] != 1: raise ValueError('Unsupported model archive version')
        if set(archive.files) != {'manifest',*m['array_sha256']}:
            raise ValueError('Archive array set mismatch')
        arrays = {k:frozen_array(archive[k]) for k in m['array_sha256']}
    for key,a in arrays.items():
        if _digest(a) != m['array_sha256'][key]: raise ValueError(f'Array integrity failure: {key}')
        if not np.all(np.isfinite(a)): raise ValueError('Nonfinite model arrays')
        expected = np.dtype('complex128') if key == 'coefficients' else np.dtype('float64')
        if a.dtype != expected: raise ValueError('Unexpected stored dtype')
    config = m['config']
    for key in ('gmp_powers','cross_lags','hidden_nodes'): config[key] = tuple(config[key])
    config = ModelConfig(**config)
    weights = tuple(arrays[f'weight_{i}'] for i in range(len(config.hidden_nodes)))
    biases = tuple(arrays[f'bias_{i}'] for i in range(len(config.hidden_nodes)))
    width = config.feature_taps
    for nodes,w,b in zip(config.hidden_nodes,weights,biases):
        if w.shape != (width,nodes) or b.shape != (nodes,): raise ValueError('Hidden shape mismatch')
        width = nodes
    labels = tuple(tuple(x) for x in m['labels'])
    if arrays['feature_rms'].shape != (config.feature_taps,) or arrays['column_rms'].shape != (len(labels),) or arrays['coefficients'].shape != (len(labels),):
        raise ValueError('Normalization/basis shape mismatch')
    if np.any(arrays['feature_rms'] <= 0) or np.any(arrays['column_rms'] <= 0):
        raise ValueError('Nonpositive saved scales')
    return ModelState(config,arrays['feature_rms'],weights,biases,arrays['column_rms'],
        tuple(m['active_columns']),arrays['coefficients'],labels,tuple(m['training_record_ids']),
        tuple(m['input_contract']),m['output_units'],m['output_reference_plane'],m['teacher_kind'],
        m['diagnostics'],m['fit_seconds'])
