"""Read back the NEW fractional evidence; never fit, measure, or transmit."""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np
from alignment import load_manifest
from ilc_observation import FrozenObservationAdapter, RawAcquisition
from ilc_storage import load_record


def verify_run(directory):
    from comparison import load_run
    root=Path(directory).resolve()
    summary,settings,pairs,candidates=load_run(root)
    assert summary['schema']=='comparison-fractional-ilc-v2'
    assert summary['registry_model_count']==10
    assert summary['successful_model_count']==9
    assert next(row for row in summary['table'] if row['model']=='x')['status']=='unsupported_band'
    assert settings.alignment=='fixed-fractional-complex-v2'
    plan=load_manifest(root/'frozen-path-plan.json')
    adapter=FrozenObservationAdapter(plan,expected_sha256=summary['alignment']['plan_sha256'])
    assert plan.basis in ('calibration','train')
    ids=[];accepted_count=0;binary_records=0
    for item in summary['dataset_index']:
        history=Path(item['ilc']['history'])
        if not history.is_relative_to(root):
            # Only the exact original run prefix is authorized, never a basename fallback.
            from comparison import _relocation_relative, _relocation_node
            relative=history.relative_to(Path(summary['output']))
            _relocation_relative(relative.as_posix())
            if len(relative.parts)!=3 or relative.parts[0]!='ilc' or relative.name!='events.jsonl':
                raise ValueError('Unexpected saved ILC history location')
            history=_relocation_node(root/relative)
        events=[json.loads(line) for line in history.read_text().splitlines()]
        prepared=next(e for e in events if e['kind']=='prepared_inputs')
        x=load_record(history.parent/prepared['target'])
        initial=load_record(history.parent/prepared['initial_drive'])
        final=json.loads((history.parent/'summary.json').read_text())
        assert final['status']=='converged' and not final['latch_tripped']
        accepted=[e for e in events if e['kind']=='accepted_observation']
        assert len(accepted)==item['ilc']['accepted']==item['ilc']['attempts']
        selected=load_record(history.parent/final['selected_drive'])
        assert selected.record_id in [load_record(history.parent/e['drive']).record_id for e in accepted]
        interval=tuple(final['convergence_interval'])
        for event in accepted:
            audit=event['alignment']
            assert audit['plan_sha256']==adapter.plan_sha256
            assert tuple(audit['reference_interval'])==interval
            raw=load_record(history.parent/event['raw_observation'])
            drive=load_record(history.parent/event['drive'])
            aligned=load_record(history.parent/event['observation'])
            assert raw.corresponding_drive_id==drive.record_id
            reconstructed=adapter.apply(x,drive,RawAcquisition(raw,audit['raw_time_origin_samples']),required_interval=interval)
            np.testing.assert_array_equal(aligned.iq,reconstructed.observed.iq)
            a,b=interval
            np.testing.assert_array_equal(drive.iq[:a],initial.iq[:a])
            np.testing.assert_array_equal(drive.iq[b:],initial.iq[b:])
            ids.append(raw.record_id)
        accepted_count+=len(accepted)
        # Every canonical input/raw/aligned IQ bin+JSON is actually decoded.
        for path in history.parent.glob('*.json'):
            data=json.loads(path.read_text())
            if 'record_id' in data:
                record=load_record(path)
                assert record.iq.size==data['samples']
                binary_records+=1
    ledger=summary['callback_ledger']
    assert accepted_count==summary['observation_costs']['total_ilc_attempts']
    ilc_ledger=[e for e in ledger if e['purpose']=='ILC_iteration']
    assert {e['observation_id'] for e in ilc_ledger}==set(ids)
    assert len(ledger)==summary['observation_costs']['callbacks_total']
    assert len(ledger)==len({e['observation_id'] for e in ledger})
    assert all(e['plan_sha256']==adapter.plan_sha256 for e in ledger)
    eval_calls=0
    for evaluation in summary['comparisons']:
        rows=np.asarray(evaluation['original_masks']['ILC'])
        for spec in summary['registry']:
            rows=np.intersect1d(rows,evaluation['original_masks'][spec['model_id']])
        np.testing.assert_array_equal(rows,evaluation['sample_indices'])
        assert set(evaluation['failures'])=={'x'} and len(evaluation['scores'])==10
        assert evaluation['failures']['x']['status']=='unsupported_band'
        rejected=load_record(root/'evaluation'/evaluation['waveform_id']/'records'/evaluation['failures']['x']['raw_observation'])
        assert rejected.role=='observed_pa_output'
        directory=root/'evaluation'/evaluation['waveform_id']
        for name,score in evaluation['scores'].items():
            refs=score['record_references']
            target,drive,observed=[load_record(directory/'records'/refs[k]) for k in ('target','drive','observed')]
            assert observed.corresponding_drive_id==drive.record_id
            assert observed.alignment_rule_id==plan.rule_id
            with np.load(directory/f'{name}-evaluation.npz',allow_pickle=False) as data:
                np.testing.assert_array_equal(data['sample_indices'],rows)
                np.testing.assert_array_equal(data['drive'],drive.iq)
                np.testing.assert_array_equal(data['observed'],observed.iq)
            eval_calls+=1
    actual_eval_attempts=sum(e['purpose'].startswith('fresh_evaluation:') for e in ledger)
    assert actual_eval_attempts==summary['observation_costs']['fresh_evaluation_calls']
    assert eval_calls+len(summary['comparisons'])==actual_eval_attempts
    scenario_report=json.loads((root/'safe-closed-loop'/'safe-scenarios.json').read_text())
    assert scenario_report==summary['safe_closed_loop']
    cases={v['case']:v for v in scenario_report['scenarios']}
    assert cases['healthy']['status']=='converged'
    for name,value in cases.items():
        if name=='healthy':continue
        assert value['status']!='converged'
        assert value['sg_tx_count']==len(value['captures'])
        if name in ('stale','missing_limits','missing_power_limits'):assert value['sg_tx_count']==0
        else:assert value['sg_tx_count']==1
    previous=root.parents[0]/'a23bfc439e50434fb23cfd17890f2f0d'/'comparison.json'
    previous_audit=None
    if previous.exists() and previous!=root/'comparison.json':
        old=json.loads(previous.read_text())
        assert old['observation_costs']['total_ilc_attempts']==88
        assert not old['alignment']['fractional_supported_in_this_entrypoint']
        previous_audit=dict(path=str(previous),sha256=hashlib.sha256(previous.read_bytes()).hexdigest(),
            status='unchanged intermediate identity evidence, NOT new fractional run')
    return dict(status='verified',output=str(root),plan_sha256=adapter.plan_sha256,
        actual_ilc_attempts=accepted_count,fresh_evaluation_captures=actual_eval_attempts,
        scored_evaluation_captures=eval_calls,unsupported_band_model='x',
        callback_ledger_count=len(ledger),decoded_ilc_record_bins=binary_records,
        model_states_loaded=len(candidates),safe_scenarios=len(cases),
        previous_intermediate=previous_audit,no_fits_or_measurements_in_readback=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory')
    args=parser.parse_args()
    print(json.dumps(verify_run(args.directory),indent=2))
