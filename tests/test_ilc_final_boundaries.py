"""Final changed-connection boundaries; no model fit, sweep or equipment."""
from dataclasses import replace
import json
from pathlib import Path
import numpy as np
import pytest
from ilc import run_ilc
from ilc_observation import RawAcquisition
from ilc_storage import Journal
from tests.test_ilc_fractional_integration import arguments


def test_callback_metadata_mutation_excluded(tmp_path):
    args,calls=arguments(tmp_path)
    original=args['measure']
    def measure(drive):
        acquisition=original(drive)
        object.__setattr__(drive,'trigger_or_time','tampered')
        return acquisition
    args['measure']=measure
    result=run_ilc(**args)
    assert len(calls)==1 and result.accepted_observations==0
    assert 'metadata' in result.reason and result.selected_drive is None


def test_retained_raw_mutation_isolated_and_frozen_scope_growth(tmp_path):
    args,calls=arguments(tmp_path)
    original=args['measure'];retained=[]
    def measure(drive):
        raw=original(drive)
        # First capture has narrower valid context. Later growth is safe but
        # cannot change error/selection scope or update unobserved first rows.
        start=20 if not retained else 0
        raw=RawAcquisition(replace(raw.record,valid_start=start),raw.time_origin_samples)
        retained.append(raw)
        return raw
    def update(x,u,y,k):
        for raw in retained:
            raw.record.iq.flags.writeable=True
            raw.record.iq[:]=123
        return u.iq+(x.iq-y.iq)
    args.update(measure=measure,update=update)
    result=run_ilc(**args)
    assert result.status=='converged',result.reason
    accepted=[json.loads(line) for line in Path(result.history_path).read_text().splitlines() if json.loads(line)['kind']=='accepted_observation']
    assert len({tuple(e['alignment']['reference_interval']) for e in accepted})==1
    assert len(calls)>2


def test_different_target_drive_valid_intersection_and_file_adapter(tmp_path):
    args,_=arguments(tmp_path)
    target=replace(args['target'],valid_start=55,valid_stop=460,ilc_trajectory_id='file-trajectory')
    drive=replace(args['initial_drive'],valid_start=70,valid_stop=445,ilc_trajectory_id='file-trajectory')
    raw=args['measure'](drive)
    journal=Journal(tmp_path/'input-file')
    metadata=journal.record(raw.record)
    restored=RawAcquisition.from_file(journal.path/metadata,time_origin_samples=raw.time_origin_samples)
    corrected=args['observation_adapter'].apply(target,drive,restored)
    assert corrected.interval==(70,445)
    np.testing.assert_array_equal(restored.record.iq,raw.record.iq)
    assert corrected.audit['observation_FIR_interval'][0]>=restored.record.valid_start


@pytest.mark.parametrize('basis',['validation','test'])
def test_relabelled_plan_basis_forbidden(tmp_path,basis):
    args,_=arguments(tmp_path)
    with pytest.raises(ValueError):
        replace(args['observation_adapter'].plan,basis=basis)
