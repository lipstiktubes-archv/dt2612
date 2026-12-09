from dataclasses import replace
import numpy as np
import pytest
from data_contract import IQRecord, grouped_split, output_eligibility


def record(record_id, waveform='w1', group='c1', **kwargs):
    fields = dict(record_id=record_id, role='target', iq=np.array([.1+.2j]*8),
        provenance='mock', waveform_id=waveform, capture_group_id=group,
        operating_point_id='synthetic_op', sample_rate_hz=1e6,
        units='digital_arbitrary', reference_plane='synthetic', valid_start=1,
        valid_stop=7, alignment_rule_id='identity-v1', alignment_basis='none',
        delay_samples=0, phase_rad=0, applied_gain=1, target_linear_gain=1,
        normalization_history=(), source_path='synthetic://fixture',
        source_format='complex128 array', trigger_or_time='synthetic-trigger-0')
    return IQRecord(**(fields | kwargs))


def test_union_split_windows_repeats_and_transitive_links():
    records = [record('a','w1','repeat1'), record('b','w1','repeat2'),
               record('c','w2','repeat2'), record('d','w2','repeat3'),
               record('e','w3','repeat4'), record('f','w4','repeat5'),
               record('g','w5','repeat6')]
    result = grouped_split(records, seed=3)
    assert result['status'] == 'partitioned_not_scored'
    assert result['independent_groups'] == 4
    assert result == grouped_split(list(reversed(records)), seed=3)
    assignments = {i: name for name in ('train','validation','test') for i in result[name]}
    assert len(assignments) == len(records)
    assert len({assignments[i] for i in 'abcd'}) == 1
    for attribute in ('waveform_id','capture_group_id'):
        owners = {}
        for r in records:
            owners.setdefault(getattr(r,attribute), set()).add(assignments[r.record_id])
        assert all(len(s) == 1 for s in owners.values())


def test_insufficient_groups_is_unevaluated_not_sample_split():
    result = grouped_split([record('window1'), record('window2'), record('repeat',group='c2')],seed=0)
    assert result['status'] == 'unevaluated'
    assert result['independent_groups'] == 1
    assert result['reason']
    assert not result['train'] and not result['validation'] and not result['test']
    assert grouped_split([],seed=0)['status'] == 'unevaluated'


def test_group_seed_reproducibility():
    records = [record(str(i),f'w{i}',f'c{i}') for i in range(20)]
    assert grouped_split(records,seed=1) == grouped_split(records,seed=1)
    assert grouped_split(records,seed=1)['train'] != grouped_split(records,seed=2)['train']


@pytest.mark.parametrize('kwargs', [dict(role='iq'),dict(provenance='probably_measured'),
    dict(valid_start=2,valid_stop=2),dict(valid_stop=9),dict(alignment_basis='per_model_test_optimal'),
    dict(reference_plane=''),dict(applied_gain=float('nan')),dict(normalization_history=[]),
    dict(role='observed_pa_output')])
def test_bad_record_metadata_rejected(kwargs):
    with pytest.raises(ValueError): record('invalid',**kwargs)


def test_iq_snapshot_and_explicit_valid_region():
    x = np.array([1j]*8)
    r = record('a',iq=x)
    x[:] = 0
    assert np.all(r.iq == 1j)
    assert (r.valid_start,r.valid_stop) == (1,7)
    with pytest.raises(ValueError): r.iq[0] = 0


@pytest.mark.parametrize('provenance',['mock','measured','unevaluated'])
def test_provenance_preserved_and_no_fixed_output_reuse(provenance):
    old_drive = record('drive-old',role='drive',provenance=provenance)
    new_drive = record('drive-new',role='drive',provenance=provenance)
    output = record('output',role='observed_pa_output',provenance=provenance,
                    corresponding_drive_id=old_drive.record_id)
    assert output_eligibility(output,new_drive)['status'] == 'unevaluated'
    result = output_eligibility(output,old_drive)
    if provenance == 'unevaluated':
        assert result['status'] == 'unevaluated'
    else:
        assert result == {'status':'eligible_not_scored','provenance':provenance}


def test_mismatched_context_and_source_not_eligible():
    drive = record('drive',role='drive')
    output = record('output',role='observed_pa_output',corresponding_drive_id='drive')
    assert output_eligibility(replace(output,operating_point_id='other'),drive)['status'] == 'unevaluated'
    assert output_eligibility(replace(output,provenance='measured'),drive)['status'] == 'unevaluated'
    with pytest.raises(ValueError): output_eligibility(record('target'),drive)


def test_bad_group_inputs():
    with pytest.raises(ValueError): grouped_split([record('a'),record('a')],seed=0)
    with pytest.raises(ValueError): grouped_split([record('a')],seed=-1)
    with pytest.raises(ValueError): grouped_split([record('a')],seed=0,train=.8,validation=.3)
