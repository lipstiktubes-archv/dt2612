"""Final read-only assertions against the actual recovered IPC, no experiments."""
import json
from pathlib import Path
import numpy as np
import pytest
from ilc_storage import load_record
from model_a_storage import _decode
from package_project import saved_reference

ROOT=Path(__file__).resolve().parents[1]
RUN=ROOT/'results/b0582edc0ead464c83b2d957fe0f3f46'


@pytest.fixture(scope='module')
def evidence():
    return _decode(json.loads((RUN/'comparison.json').read_text()))


def test_original_fractional_ilc_checkpoint_not_repeated(evidence):
    assert evidence['recovery']['ILC_and_model_fits_repeated'] is False
    assert evidence['observation_costs']['total_ilc_attempts']==48
    assert len(evidence['callback_ledger'])==70
    assert evidence['recovery']['prior_evaluation_attempts']==22
    for item in evidence['dataset_index']:
        history=saved_reference(item['ilc']['history'])
        events=[json.loads(line) for line in history.read_text().splitlines()]
        accepted=[e for e in events if e['kind']=='accepted_observation']
        assert len(accepted)==6 and accepted[-1]['mse']<accepted[0]['mse']
        old=Path(evidence['recovery']['source'])/'ilc'/history.parent.name
        assert saved_reference(str(old/'events.jsonl')).read_bytes()==history.read_bytes()


def test_all_ten_same_indices_x_kept_unevaluated(evidence):
    assert evidence['registry_model_count']==10 and evidence['successful_model_count']==9
    assert len(evidence['aggregate_drive_reference'])==11
    x=next(r for r in evidence['table'] if r['model']=='x')
    assert x['status']=='unsupported_band' and x['fresh_toy_output_nmse_db'] is None
    assert np.isfinite(x['drive_reference_nmse_db']) and x['fresh_test_evaluation_observations']==2
    for waveform in evidence['comparisons']:
        assert waveform['prediction_success_count']==10 and waveform['evaluation_success_count']==9
        expected=np.asarray(waveform['original_masks']['ILC'])
        for model in waveform['original_masks']:
            expected=np.intersect1d(expected,waveform['original_masks'][model])
        np.testing.assert_array_equal(expected,waveform['sample_indices'])
        raw=load_record(RUN/'evaluation'/waveform['waveform_id']/'records'/waveform['failures']['x']['raw_observation'])
        assert raw.iq.size==len(expected)+80


@pytest.mark.parametrize('case',['trip','trip20','unknown','stale','off_unconfirmed','user_stop','missing_limits','missing_power_limits','trip_pre_update','trip_in_update'])
def test_public_gate_blocks_next_sg_and_measure_and_teacher_consistent(evidence,case):
    item=next(v for v in evidence['safe_closed_loop']['scenarios'] if v['case']==case)
    expected=0 if case in ('stale','missing_limits','missing_power_limits') else 1
    assert item['sg_tx_count']==len(item['captures'])==expected
    assert item['status']!='converged'
    assert item['candidate_id']!=item['selected_drive_id'] or item['candidate_id'] is None
    if case in ('trip','trip20'):
        assert item['power_state']['off_verified'] and item['power_state']['off_attempts']==1
        assert len(item['power_trace'])==1 and item['power_trace'][0]['channel']=='CH3'
    if case=='off_unconfirmed':assert item['power_state']['off_error']
    if case not in ('trip_pre_update','trip_in_update'):assert item['selected_drive_id'] is None
    if expected:
        events=[json.loads(line) for line in saved_reference(item['history_path']).read_text().splitlines()]
        assert len([e for e in events if e['kind']=='measurement_start'])==1
        assert len([e for e in events if e['kind']=='accepted_observation'])==item['accepted']


def test_healthy_runs_real_fractional_correction_and_updates(evidence):
    item=next(v for v in evidence['safe_closed_loop']['scenarios'] if v['case']=='healthy')
    assert item['status']=='converged' and item['sg_tx_count']==6
    events=[json.loads(line) for line in saved_reference(item['history_path']).read_text().splitlines()]
    accepted=[e for e in events if e['kind']=='accepted_observation']
    assert len(accepted)==6 and len(item['updates'])==5
    assert all(e['alignment']['manifest']['version']=='fixed-fractional-complex-v2' for e in accepted)
    assert all(e['alignment']['units']=='digital_envelope' for e in accepted)
    assert accepted[-1]['mse']<=1e-8
