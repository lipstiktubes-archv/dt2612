"""Package the real fractional ILC delivery; preserve intermediate ZIPs.

Verification only reads/applies saved states. It never fits, measures, transmits,
executes Notebooks, imports a real session, or opens network equipment.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import zipfile
import xml.etree.ElementTree as ET
from package_offline import selected_files as historical_files, safe_relative, safe_source, environment, digest

ROOT=Path(__file__).resolve().parent
RUN='artifacts/comparison/runs/b0582edc0ead464c83b2d957fe0f3f46'
FAILED='artifacts/comparison/runs/b699198badef4841a3f83e94f899ca51'
MANIFEST='DELIVERY_MANIFEST.json'
ARCHIVE='dpd-comparison-n6705c-correction-r1.zip'
CORRECTION_PAYLOAD=(
    'power_monitor.py','hardware_sessions.py','n6750c_session.py',
    'tests/test_protection_sessions.py','tests/test_n6750c_designation.py',
    'N6750C_CORRECTION.ko.md','DELIVERY.ko.md','FRACTIONAL_ILC_REPORT.ko.md',
    'README.md','INSTRUMENT_REPORT.ko.md','PROTECTION_SESSION_REPORT.ko.md',
    'artifacts/n6750c-designation-red.xml','artifacts/n6750c-designation-green.xml',
    'artifacts/n6750c-designation-trace.json')
CORRECTION_PAYLOAD += (
    'N6705C_CORRECTION.ko.md','tests/test_n6705c_correction.py','tests/test_power_monitor.py',
    'artifacts/comparison/mock_workflow.py',
    'artifacts/n6705c-correction-targeted.xml','artifacts/n6705c-correction-trace.json')


def selected_files():
    if (ROOT/'PROJECT_LAYOUT.json').exists():
        from package_project import selected_files as organized_files
        return organized_files(ROOT)
    paths=historical_files()
    extra=[]
    for directory in (RUN,FAILED):
        extra.extend(p for p in (ROOT/directory).rglob('*') if p.is_file() or p.is_symlink())
    extra.extend(ROOT.glob('*.ipynb'))
    extra.extend(ROOT/'artifacts'/name for name in (
        'ilc_final_boundaries.xml','fractional_delivery_boundaries.xml',
        'protection_session_verification.json','protection_session_pytest.xml'))
    extra.append(ROOT/'artifacts/comparison/comparison.fractional.recovered.ipynb')
    extra.extend(ROOT/name for name in CORRECTION_PAYLOAD)
    for path in extra:
        paths[safe_source(path)]=path
    return dict(sorted(paths.items()))


def verify_unpacked():
    if (ROOT/'PROJECT_LAYOUT.json').exists():
        from package_project import verify_unpacked as organized_verify
        return organized_verify(ROOT)
    manifest=json.loads((ROOT/MANIFEST).read_text())
    assert manifest['comparison_directory']==RUN
    assert set(CORRECTION_PAYLOAD)<=set(manifest['files'])
    original=Path(manifest['original_project_root'])
    for name,info in manifest['files'].items():
        safe_relative(name)
        path=ROOT/name
        assert safe_source(path)==name
        assert path.stat().st_size==info['bytes'] and digest(path)==info['sha256'],name
    def no_original_or_network(event,args):
        if event=='socket.connect':raise RuntimeError('No network during delivery verification')
        if event=='open' and args and isinstance(args[0],(str,bytes,os.PathLike)):
            path=Path(os.fsdecode(args[0])).resolve()
            if path.is_relative_to(original) and not path.is_relative_to(ROOT) and not path.is_relative_to(original/'.venv'):
                raise RuntimeError(f'Original evidence access forbidden: {path}')
    sys.addaudithook(no_original_or_network)
    import numpy as np
    from comparison import load_run
    from verify_fractional_delivery import verify_run
    verification=verify_run(ROOT/RUN)
    summary,settings,pairs,candidates=load_run(ROOT/RUN)
    apply_calls=0
    before={p.target.record_id:p.target.iq.tobytes() for p in pairs}
    for waveform in summary['comparisons']:
        target=next(p.target for p in pairs if p.target.record_id==waveform['target_id'])
        rows=np.asarray(waveform['sample_indices'])
        for name,candidate in candidates.items():
            prediction=candidate.apply(target)
            with np.load(ROOT/RUN/'evaluation'/waveform['waveform_id']/f'{name}-prediction.npz',allow_pickle=False) as data:
                np.testing.assert_array_equal(data['sample_indices'],rows)
                positions=np.searchsorted(prediction.sample_indices,rows)
                np.testing.assert_array_equal(prediction.sample_indices[positions],rows)
                np.testing.assert_array_equal(prediction.iq[positions],data['drive'])
            apply_calls+=1
    assert apply_calls==20
    assert all(before[p.target.record_id]==p.target.iq.tobytes() for p in pairs)
    notebook=json.loads((ROOT/'artifacts/comparison/comparison.fractional.recovered.ipynb').read_text())
    code=[c for c in notebook['cells'] if c['cell_type']=='code']
    assert len(code)==4 and all(c['execution_count'] is not None for c in code)
    assert not [o for c in code for o in c['outputs'] if o['output_type']=='error']
    return dict(**verification,manifest_payload_entries=len(manifest['files']),
        native_candidate_apply_calls=apply_calls,native_common_predictions_exact=True,
        no_original_evidence_access=True,additional_fit_ILC_SG_notebook_calls=0,
        executed_notebook_code_cells=len(code),all_payload_SHA256_verified=True,
        evidence_scope=manifest['evidence_scope'],
        fractional_ILC_integrated=True,formal_PA_evaluated_models=9,
        formal_PA_unevaluated_model='x: unsupported_band',real_hardware_connected=False)


def build():
    if (ROOT/'PROJECT_LAYOUT.json').exists():
        from package_project import build as organized_build
        return organized_build()
    output=ROOT/'dist/n6705c-correction-r1'
    output.mkdir(parents=True,exist_ok=False)
    files=selected_files()
    previous=[]
    for relative in ('dist/dpd-comparison-offline.zip','dist/native-portable/dpd-comparison-offline.zip',
                     'dist/fractional-final/dpd-comparison-fractional-final.zip',
                     'dist/n6750c-correction-r1/dpd-comparison-n6750c-correction-r1.zip'):
        path=ROOT/relative
        if path.exists():
            previous.append(dict(path=relative,sha256=digest(path),status='preserved intermediate'))
    summary=json.loads((ROOT/RUN/'comparison.json').read_text())
    assert summary['recovery']['ILC_and_model_fits_repeated'] is False
    assert set(CORRECTION_PAYLOAD)<=set(files)
    green=ET.parse(ROOT/'artifacts/n6750c-designation-green.xml').getroot().find('testsuite')
    red=ET.parse(ROOT/'artifacts/n6750c-designation-red.xml').getroot().find('testsuite')
    assert (green.get('tests'),green.get('failures'),green.get('errors'))==('20','0','0')
    assert (red.get('tests'),red.get('failures'))==('2','2')
    json.loads((ROOT/'artifacts/n6750c-designation-trace.json').read_text())
    current=ET.parse(ROOT/'artifacts/n6705c-correction-targeted.xml').getroot().find('testsuite')
    assert (current.get('tests'),current.get('failures'),current.get('errors'))==('67','0','0')
    json.loads((ROOT/'artifacts/n6705c-correction-trace.json').read_text())
    scope=dict(
        prior_fractional_ILC_and_fit='Saved pre-correction ILC48/10 fit-apply/native states; not rerun',
        prior_protection_100_and_safe_11='Historical pre-correction software/mock evidence; not rerun or relabelled as current bench verification',
        prior_N6750C_red_green='Superseded semantic-contract fixtures: red2/green20, preserved unchanged; NOT N6705C SCPI evidence',
        correction='User corrected literal model to N6705C CH3; existing RestrictedSession SCPI connected directly',
        correction_targeted='Current fake-session tests: 67 passed/22 deselected; no ILC learning, fits, Notebook or real hardware',
        correction_payload=list(CORRECTION_PAYLOAD),
        native_wire_protocol_backend_provided=True,
        command_evidence='Existing RestrictedSession and read-only dpdtest0/site2.py:340-349,386-396; psu_panel.py:2624-2634,2679-2682',
        official_programming_manual_retrieved_this_revision=False,
        physical_equipment_verified=False,
        operational_ready_claim=False,
        packaging_execution='Manifest/hash/ZIP integrity and relocated native saved-state read/apply only')
    metadata=dict(schema='dpd-offline-delivery-v1',delivery_revision='literal-N6705C-CH3-correction-r1',
        original_project_root=str(ROOT),comparison_directory=RUN,
        failed_fractional_checkpoint_directory=FAILED,
        historical_identity_comparison_directory='artifacts/comparison/runs/a23bfc439e50434fb23cfd17890f2f0d',
        historical_artifacts_not_current_results=True,environment=environment(),
        evidence_scope=scope,
        files={name:dict(bytes=path.stat().st_size,sha256=digest(path)) for name,path in files.items()},
        previous_archives=previous,actual_main_ILC_attempts=summary['observation_costs']['total_ilc_attempts'],
        actual_main_callback_ledger_count=len(summary['callback_ledger']),
        formal_PA_evaluated_models=9,formal_PA_unevaluated_model='x: unsupported_band',
        first_IPC_failed_then_one_checkpoint_recovery_IPC=True,ILC_and_fits_not_repeated=True,
        exclusions=['venv/runtime/kernel/credentials/env/pycache','personal inputs','unrelated experiment runs'],
        evidence_source_versions=dict(current_comparison=summary['source_sha256'],
            original_fit_wrapper_source='not captured before initial IPC failure; do not infer current source as original'),
        hardware_status='N6705C restricted SCPI CH3 OFF/readback implemented and fake-tested; physical equipment/operating limits/calibration unverified')
    archive=output/ARCHIVE
    with zipfile.ZipFile(archive,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as target:
        for name,path in files.items():
            info=zipfile.ZipInfo(name);info.create_system=3
            info.external_attr=(stat.S_IFREG|0o644)<<16;info.compress_type=zipfile.ZIP_DEFLATED
            target.writestr(info,path.read_bytes())
        info=zipfile.ZipInfo(MANIFEST);info.create_system=3
        info.external_attr=(stat.S_IFREG|0o644)<<16;info.compress_type=zipfile.ZIP_DEFLATED
        target.writestr(info,json.dumps(metadata,indent=2,allow_nan=False)+'\n')
    extracted=output/'portable-readback'
    extracted.mkdir()
    with zipfile.ZipFile(archive) as source:
        assert source.testzip() is None
        infos=source.infolist()
        assert len(infos)==len(files)+1==len({i.filename for i in infos})
        for info in infos:
            safe_relative(info.filename)
            assert stat.S_ISREG(info.external_attr>>16)
            assert (extracted/info.filename).resolve().is_relative_to(extracted.resolve())
        assert json.loads(source.read(MANIFEST))==metadata
        for name,info in metadata['files'].items():
            assert hashlib.sha256(source.read(name)).hexdigest()==info['sha256']
        source.extractall(extracted)
        uncompressed=sum(i.file_size for i in infos)
    env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',MPLBACKEND='Agg')
    checked=subprocess.run([sys.executable,str(extracted/'package_fractional.py'),'--verify-unpacked'],
        cwd=extracted,env=env,text=True,capture_output=True)
    (output/'portable-verification.stdout.txt').write_text(checked.stdout)
    (output/'portable-verification.stderr.txt').write_text(checked.stderr)
    if checked.returncode:
        raise RuntimeError(f'Portable verification failed ({checked.returncode}): {checked.stderr}')
    readback=json.loads(checked.stdout)
    (output/'portable-readback.json').write_text(json.dumps(readback,indent=2,allow_nan=False)+'\n')
    sha=digest(archive)
    (output/(ARCHIVE+'.sha256')).write_text(f'{sha}  {ARCHIVE}\n')
    for prior in previous:assert digest(ROOT/prior['path'])==prior['sha256']
    report=dict(archive=str(archive),sha256=sha,archive_entries=len(infos),
        manifest_payload_entries=len(files),compressed_bytes=archive.stat().st_size,
        uncompressed_bytes=uncompressed,testzip='OK',all_payload_SHA256='verified',
        previous_archives=previous,portable=readback)
    report['evidence_scope']=scope
    (output/'package-report.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
    print(json.dumps(report,indent=2,allow_nan=False))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify-unpacked',action='store_true')
    arguments=parser.parse_args()
    if arguments.verify_unpacked:print(json.dumps(verify_unpacked(),indent=2,allow_nan=False))
    else:build()
