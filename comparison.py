"""One comparison entrypoint: real existing i..x candidates + observed mock ILC.

No new model mathematics, hardware, guessed waveform formats or PA claims.
Synthetic teacher kind is explicit and backed by accepted mock-ILC journal pairs.
"""
from dataclasses import asdict, dataclass, field, replace
import hashlib
import json
import csv
import shutil
from pathlib import Path
from time import perf_counter
import uuid

import numpy as np

from data_contract import IQRecord, output_eligibility
from dpd_common import ExperimentConfig, DigitalLimits, check_limits, integer, validate_iq
from carrier import Band, FilterBank, band_energy
from carrier_demo import synthetic_dataset
import carrier_models as cm
import dvr_models as dm
from joint_front import FrontConfig
from dvr_basis import DVRConfig
import model_a as ma
import model_a_storage as mas
import residual as ii
import phase_residual as pr
import phase_models as pm
from ilc import run_ilc, StopLatch, ILCResult
from ilc_storage import Journal, iter_records, load_record
from ilc_observation import RawAcquisition, FrozenObservationAdapter, analytic_capture, calibrate_path
from alignment import load_manifest, save_manifest
from ilc_closed_loop import healthy_gate, run_safe_scenarios
from metrics import ComparisonSpec, nmse, aclr, power_spectrum, am_data


PARTS = ('train_front','train_residual','validation','test')


@dataclass(frozen=True)
class Settings:
    tx_samples: int = 512
    tx_sample_rate_hz: float = 1e6
    rx_samples: int = 480
    rx_sample_rate_hz: float = 1e6
    waveforms: int = 8
    source: str = 'synthetic_mock_ilc_fractional_toy'
    data_seed: int = 51
    nn_seed: int = 37
    split_seed: int = 19
    train_subsplit_seed: int = 23
    peak_limit: float = 3.
    rms_limit: float = 2.
    hidden_width: int = 4
    nn_epochs: int = 2
    nn_patience: int = 2
    learning_rate: float = .01
    history_taps: int = 2
    gmp_memory: int = 2
    gmp_powers: tuple = (0,2)
    gmp_cross_lags: tuple = ()
    ridge: float = 1e-6
    elm_nodes: tuple = (4,)
    carrier_centers_hz: tuple = (-180e3,180e3)
    carrier_passband_hz: float = 30e3
    carrier_transition_hz: float = 50e3
    filter_taps: int = 129
    phase_origin_sample: int = 0
    phase_mode: str = 'off'
    phase_tau: float = 0.
    zero_response_assumed: bool = True
    alignment: str = 'fixed-fractional-complex-v2'
    fractional_manifest: str | None = None
    measurement_delay_samples: float = .25
    measurement_gain_real: float = 1.3
    measurement_gain_imag: float = .2
    measurement_origin_samples: int = 9
    plant_nonlinear: float = .03
    plant_gain_real: float = .8
    plant_gain_imag: float = .1
    ilc_step: float = 1.
    ilc_max_observations: int = 16
    ilc_max_seconds: float = 30.
    ilc_observation_cost: float = 1.
    ilc_tolerance_mse: float = 1e-8
    fft_nfft: int = 1024

    def __post_init__(self):
        ExperimentConfig(self.tx_samples,self.tx_sample_rate_hz,self.rx_samples,self.rx_sample_rate_hz,self.nn_seed)
        self.limits.validate()
        for name in ('waveforms','hidden_width','nn_epochs','nn_patience','history_taps','gmp_memory','ilc_max_observations','fft_nfft'):
            integer(getattr(self,name),name)
        for name in ('data_seed','split_seed','train_subsplit_seed'):integer(getattr(self,name),name,0)
        if self.source not in ('synthetic_mock_ilc_linear_toy','synthetic_mock_ilc_fractional_toy'):
            raise ValueError('Measured/file sources are not implemented here; no synthetic fallback')
        if self.waveforms!=8 or self.split_seed!=19 or self.train_subsplit_seed!=23:
            raise ValueError('This preregistered integration uses eight independent groups and frozen split seeds 19/23')
        if self.tx_sample_rate_hz!=self.rx_sample_rate_hz:
            raise ValueError('No implicit resampling: TX/RX sample clocks must match')
        if self.alignment=='identity-v1' and (self.tx_samples!=self.rx_samples or self.fractional_manifest is not None):
            raise ValueError('Legacy identity requires full equal lengths and no fractional manifest')
        if self.tx_sample_rate_hz!=1e6 or self.carrier_centers_hz!=(-180e3,180e3):
            raise ValueError('Existing analytic generator is fixed to 1 MHz and +/-180 kHz')
        if self.tx_samples<384:raise ValueError('Insufficient finite two-FIR/model context for this smoke')
        if self.alignment not in ('identity-v1','fixed-fractional-complex-v2'):
            raise ValueError('Explicit supported fixed alignment required')
        if self.phase_mode not in ('off','on'):raise ValueError('Phase mode must be off/on')
        pm.PhaseModelsConfig(self.phase_mode,self.phase_tau,self.zero_response_assumed)
        if not np.isfinite(self.gain) or abs(1-self.ilc_step*self.gain)>=1:
            raise ValueError('Toy linear fixed update must be contractive: abs(1-step*g)<1')
        if self.fft_nfft<self.tx_samples:raise ValueError('FFT must cover all requested samples')

    @property
    def gain(self):return complex(self.plant_gain_real,self.plant_gain_imag)

    @property
    def limits(self):return DigitalLimits(self.peak_limit,self.rms_limit)

    def bank(self):
        return FilterBank(sample_rate_hz=self.tx_sample_rate_hz,
            bands=tuple(Band(name,c) for name,c in zip(('negative','positive'),self.carrier_centers_hz)),
            passband_hz=self.carrier_passband_hz,transition_hz=self.carrier_transition_hz,
            taps=self.filter_taps,phase_origin_sample=self.phase_origin_sample)


@dataclass(frozen=True)
class CandidateSpec:
    model_id: str
    name: str
    family: str
    native_kind: str
    phase_applicable: bool
    training: str
    assumptions: str


REGISTRY = (
    CandidateSpec('i','GMP + DVR','dvr','i',False,'train_front joint complex Ridge', 'GMP+delayed complex hinge candidate; not paper DVR'),
    CandidateSpec('ii','GMP -> NN','ii','ii',True,'train_front GMP; train_residual MLP Adam; validation checkpoint','frozen raw GMP plus restored drive delta once'),
    CandidateSpec('iii','DVR -> NN','dvr','iii',True,'train_front d; train_residual MLP Adam; validation checkpoint','hinge candidate d front plus drive residual'),
    CandidateSpec('iv','GMP + DVR -> NN','dvr','iv',True,'train_front joint i; train_residual MLP Adam; validation checkpoint','same i frozen front plus residual'),
    CandidateSpec('v','per-carrier GMP -> NN','carrier','v',True,'train_front per-band GMP; train_residual wideband MLP Adam','full-rate FIR/mixers; post-synthesis wideband residual'),
    CandidateSpec('vi','GMP + DVR + per-carrier GMP','dvr','vi',False,'train_front one joint complex Ridge','shared raw rows G+D+FIR-synthesized carrier columns'),
    CandidateSpec('vii','GMP + DVR + per-carrier GMP -> NN','dvr','vii',True,'train_front vi; train_residual MLP Adam; validation checkpoint','vi frozen front plus restored residual once'),
    CandidateSpec('viii','Model A GMP + fixed envelope ELM joint LS','A','A',False,'train_front fixed random ELM; one joint complex Ridge; no Adam','Model A research assumption; envelope invariant hidden times IQ; one seed smoke, not five-seed evidence'),
    CandidateSpec('ix','per-carrier direct NN','carrier','ix',True,'train_residual unshared direct MLPs Adam; validation checkpoint','own-channel complex context only; independent phase assumption'),
    CandidateSpec('x','DVR-region direct NN experts','dvr','x',True,'front knots; residual-only sparse merge and expert Adam; validation checkpoint','raw-envelope hard route; fixed boundaries; no blending'),
)


def registry_manifest():
    return [dict(asdict(s),phase_policy='trained off/on option' if s.phase_applicable else
        ('existing envelope-times-IQ equivariant structure; no phase switch' if s.model_id=='viii' else 'not applicable; complex front structure')) for s in REGISTRY]


def digest_iq(iq):
    a=np.asarray(iq)
    return hashlib.sha256(a.dtype.str.encode()+str(a.shape).encode()+a.tobytes()).hexdigest()


def write_json(path,value):
    Path(path).write_text(json.dumps(mas._encode(value),indent=2,allow_nan=False)+'\n')


class ToyPlant:
    """Fresh y=g*u callback each call; no cached outputs or real RF transport."""
    def __init__(self,settings):
        self.settings=settings
        self.calls=[]
        self.adapter=None

    def acquire(self,drive,*,purpose,extended=False):
        if self.adapter is None:
            return self.observe(drive,purpose=purpose)
        s=self.settings
        origin=-40 if extended else s.measurement_origin_samples
        samples=len(drive.iq)+80 if extended else s.rx_samples
        safety=check_limits(drive.iq,s.limits)
        started=perf_counter()
        raw=analytic_capture(drive,delay=s.measurement_delay_samples,
            gain=complex(s.measurement_gain_real,s.measurement_gain_imag),pa_gain=s.gain,
            nonlinear=s.plant_nonlinear,samples=samples,origin=origin,
            acquisition_id=f'fractional-acquisition-{len(self.calls)}-{drive.record_id}')
        self.calls.append(dict(purpose=purpose,drive_id=drive.record_id,observation_id=raw.record_id,
            drive_sha256=digest_iq(drive.iq),output_sha256=digest_iq(raw.iq),samples=len(raw.iq),
            tx_samples=len(drive.iq),time_origin_samples=origin,plan_sha256=self.adapter.plan_sha256,
            seconds=perf_counter()-started,safety=safety,provenance='mock',measured=False))
        return RawAcquisition(raw,origin)

    def observe(self,drive,*,purpose):
        if not isinstance(drive,IQRecord) or drive.role!='drive' or drive.provenance!='mock':
            raise ValueError('Actual mock drive IQRecord required')
        safety=check_limits(drive.iq,self.settings.limits)
        started=perf_counter()
        y=self.settings.gain*drive.iq
        observation=replace(drive,record_id=f'toy-observation-{len(self.calls)}-{drive.record_id}',
            role='observed_pa_output',iq=y,corresponding_drive_id=drive.record_id,
            source_path=f'synthetic-linear-toy:g={self.settings.gain!r};purpose={purpose}',
            source_format='fresh callback complex128',trigger_or_time=f'toy-call-{len(self.calls)}')
        self.calls.append(dict(purpose=purpose,drive_id=drive.record_id,observation_id=observation.record_id,
            drive_sha256=digest_iq(drive.iq),output_sha256=digest_iq(observation.iq),samples=len(drive.iq),
            seconds=perf_counter()-started,safety=safety,provenance='mock',measured=False))
        return observation


@dataclass(frozen=True)
class MockILCTeacher:
    pair: ma.ReferencePair
    result: object
    audit: dict


def adapt_mock_ilc(target,result,directory):
    """Supported synthetic_teacher adapter, NEVER recorded_ilc_drive/measured.

    Requires an actually accepted observation for exactly the selected drive, and
    preserves its record ID, IQ, trajectory and original injected-update source.
    """
    if result.status!='converged' or result.selected_drive is None or result.accepted_observations<1:
        raise ValueError('Mock ILC teacher requires a converged, observed selected drive')
    selected=result.selected_drive
    if selected.provenance!='mock' or selected.ilc_trajectory_id!=result.trajectory_id:
        raise ValueError('Mock selected-drive trajectory/provenance mismatch')
    records=iter(iter_records(directory));canonical=None;accepted=None;observed=None
    for record in records:
        if record.role=='target':canonical=record
        elif record.role=='drive':
            capture=next(records)
            if record.record_id==selected.record_id:
                accepted,observed=record,capture
    if canonical is None or accepted is None or not np.array_equal(canonical.iq,target.iq):
        raise ValueError('Selected drive/canonical raw target missing from accepted ILC journal')
    if not np.array_equal(accepted.iq,selected.iq) or output_eligibility(observed,accepted)['status']!='eligible_not_scored':
        raise ValueError('Selected teacher does not match an accepted corresponding observation')
    paired_target=replace(target,ilc_trajectory_id=result.trajectory_id)
    run_summary=json.loads((Path(directory)/'summary.json').read_text())
    interval=run_summary.get('convergence_interval')
    teacher_drive=selected
    if interval is not None:
        a,b=interval
        paired_target=replace(paired_target,valid_start=a,valid_stop=b)
        teacher_drive=replace(selected,valid_start=a,valid_stop=b)
    pair=ma.ReferencePair(paired_target,teacher_drive,'synthetic_teacher')
    audit=dict(adapter='validated-observed-mock-ILC-to-supported-synthetic-teacher-v1',
        supported_teacher_kind='synthetic_teacher',teacher_origin='actual_selected_accepted_mock_ILC_drive',
        not_recorded_measured_ilc=True,provenance='mock',measured=False,
        selected_drive_id=selected.record_id,selected_observation_id=observed.record_id,
        trajectory_id=result.trajectory_id,source_path=selected.source_path,
        raw_target_sha256=digest_iq(target.iq),teacher_drive_sha256=digest_iq(selected.iq),
        journal=str(Path(directory)/'events.jsonl'),accepted_observations=result.accepted_observations,
        alignment=run_summary.get('alignment'),original_sample_interval=interval)
    return MockILCTeacher(pair,result,audit)


def prepare_teachers(settings,output,plant):
    generated,original_split=synthetic_dataset(samples=settings.tx_samples,waveforms=8,data_seed=settings.data_seed)
    if settings.alignment=='fixed-fractional-complex-v2':
        plan=(load_manifest(settings.fractional_manifest) if settings.fractional_manifest else
            calibrate_path(generated[0].target,delay=settings.measurement_delay_samples,
                gain=complex(settings.measurement_gain_real,settings.measurement_gain_imag)))
        plant.adapter=FrozenObservationAdapter(plan)
        save_manifest(plan,Path(output)/'frozen-path-plan.json')
    teachers=[];split=dict(status='partitioned_not_scored',**{p:[] for p in PARTS})
    for i,p in enumerate(generated):
        # Clean identity metadata for the ILC engine; raw IQ is not transformed.
        target=replace(p.target,normalization_history=(),ilc_trajectory_id=None,
            source_path='synthetic:carrier_demo analytic target; no amplitude transformation')
        assert np.array_equal(target.iq,p.target.iq)
        initial=replace(target,record_id=f'{target.record_id}-initial-zero',role='drive',
            iq=np.zeros_like(target.iq),source_path='synthetic:explicit zero initial drive')
        directory=Path(output)/'ilc'/target.waveform_id
        def update(x,u,y,iteration):
            return u.iq+settings.ilc_step*(x.iq-y.iq)
        result=run_ilc(target=target,initial_drive=initial,
            measure=lambda drive:plant.acquire(drive,purpose='ILC_iteration'),update=update,
            config=ExperimentConfig(settings.tx_samples,settings.tx_sample_rate_hz,settings.rx_samples,settings.rx_sample_rate_hz,settings.nn_seed),
            limits=settings.limits,max_iterations=settings.ilc_max_observations,
            max_seconds=settings.ilc_max_seconds,max_observations=settings.ilc_max_observations,
            observation_cost=settings.ilc_observation_cost,
            max_observation_cost=settings.ilc_observation_cost*settings.ilc_max_observations,
            tolerance_mse=settings.ilc_tolerance_mse,worsening_factor=1.01,selection='best_observed',
            latch=StopLatch(),stop_requested=lambda:False,output_dir=directory,
            update_rule_id=f'MOCK-FIXED-ERROR:u_next=u+{settings.ilc_step!r}*(x-y);PA={settings.gain!r}',
            observation_adapter=plant.adapter,protection_gate=healthy_gate())
        teacher=adapt_mock_ilc(target,result,directory)
        part=next(part for part in PARTS if p.target.record_id in original_split[part])
        split[part].extend((teacher.pair.target.record_id,teacher.pair.reference_drive.record_id))
        teachers.append(teacher)
        write_json(Path(output)/f'{target.waveform_id}-generator.json',
            dict(original_metadata={k:v for k,v in asdict(p.target).items() if k!='iq'},
                 raw_sha256=digest_iq(p.target.iq),adapter=teacher.audit,partition=part))
    ii._owners(tuple(t.pair for t in teachers),split)
    return tuple(teachers),split


@dataclass(frozen=True)
class Prediction:
    iq: np.ndarray
    sample_indices: np.ndarray
    apply_seconds: float
    safety: dict
    audit: dict


@dataclass(frozen=True)
class Candidate:
    spec: CandidateSpec
    state: object
    settings: Settings

    def apply(self,target):
        """No teacher, observations or labels are accepted for test inference."""
        started=perf_counter();before=digest_iq(target.iq)
        s=self.spec
        if s.family=='ii':out=pr.apply(target,self.state,phase_mode=self.settings.phase_mode)
        elif s.family=='A':out=ma.apply(target,self.state)
        elif not s.phase_applicable:out=dm.apply(target,self.state.model,kind=s.native_kind)
        else:out=pm.apply(target,self.state,kind=s.native_kind,phase_mode=self.settings.phase_mode)
        safety=check_limits(out.iq,self.settings.limits)
        rows=np.asarray(out.sample_indices)
        if rows.ndim!=1 or not len(rows) or not np.all(np.diff(rows)==1):
            raise ValueError('Candidate must retain actual contiguous original raw indices')
        if before!=digest_iq(target.iq):raise RuntimeError('Model mutated raw target')
        return Prediction(out.iq,rows,perf_counter()-started,safety,getattr(out,'audit',{}))


def fit_candidates(pairs,split,settings,*,model_ids=None):
    selected=tuple(s for s in REGISTRY if model_ids is None or s.model_id in model_ids)
    if model_ids is not None and set(model_ids)!={s.model_id for s in selected}:raise ValueError('Unknown model ID')
    ii._owners(pairs,split)
    bank=settings.bank()
    gmp=ma.ModelConfig(gmp_memory=settings.gmp_memory,gmp_powers=settings.gmp_powers,cross_lags=settings.gmp_cross_lags,
        hidden_nodes=(),feature_taps=1,output_taps=1,ridge=settings.ridge)
    nn=dict(history_taps=settings.history_taps,hidden_width=settings.hidden_width,seed=settings.nn_seed,
        epochs=settings.nn_epochs,patience=settings.nn_patience,learning_rate=settings.learning_rate)
    states={};failures={};timing={};calls=[]
    for family in dict.fromkeys(s.family for s in selected):
        started=perf_counter()
        try:
            if family=='ii':
                state=pr.fit(pairs,pr.PhaseResidualConfig(residual=ii.ResidualConfig(gmp=gmp,**nn),
                    phase_mode=settings.phase_mode,tau=settings.phase_tau,zero_response_assumed=settings.zero_response_assumed),
                    split=split,limits=settings.limits)
                state=replace(state,nn=replace(state.nn,audit=dict(state.nn.audit,
                    teacher_origin='accepted selected synthetic/mock ILC drive; not measured PA/ILC')))
                called='phase_residual.fit -> existing residual/GMP/Adam routines'
            elif family=='carrier':
                native=cm.fit(pairs,cm.CarrierConfig(bank=bank,gmp=gmp,**nn),split=split,limits=settings.limits)
                native=replace(native,audit=dict(native.audit,
                    teacher_kind='synthetic_teacher; accepted mock-ILC origin; not measured PA/ILC'))
                state=pm.fit(pairs,native,split=split,config=pm.PhaseModelsConfig(settings.phase_mode,settings.phase_tau,settings.zero_response_assumed))
                called='carrier_models.fit + phase_models.fit (native front reused; ON NNs reinitialized)'
            elif family=='dvr':
                config=dm.DVRModelsConfig(front=FrontConfig(gmp=gmp,dvr=DVRConfig(),bank=bank,ridge=settings.ridge),**nn)
                native=dm.fit(pairs,config,split=split,limits=settings.limits)
                native=replace(native,audit=dict(native.audit,
                    teacher='accepted selected synthetic/mock ILC drive; not measured PA/ILC'))
                state=pm.fit(pairs,native,split=split,config=pm.PhaseModelsConfig(settings.phase_mode,settings.phase_tau,settings.zero_response_assumed))
                called='dvr_models.fit + phase_models.fit (frozen fronts/knots/route reused)'
            else:
                aconfig=replace(gmp,hidden_nodes=settings.elm_nodes,feature_taps=2,output_taps=2,seed=settings.nn_seed)
                a_split=dict(status='partitioned_not_scored',train=split['train_front'],
                    validation=split['train_residual']+split['validation'],test=split['test'])
                state=ma.fit(pairs,aconfig,split=a_split)
                state=replace(state,diagnostics=dict(state.diagnostics,
                    teacher_origin='accepted selected synthetic/mock ILC drive; not measured PA/ILC'))
                called='model_a.fit (fixed random envelope ELM + one joint complex Ridge)'
            states[family]=state
            calls.append(dict(family=family,actual_fit_returned=True,entrypoint=called,
                train_front_ids=list(split['train_front']),train_residual_ids=list(split['train_residual']) if family!='A' else [],
                test_used_for_selection=False))
        except Exception as exc:
            failures[family]=f'{type(exc).__name__}: {exc}'
        timing[family]=perf_counter()-started
    candidates={s.model_id:Candidate(s,states[s.family],settings) for s in selected if s.family in states}
    return candidates,dict(states=states,fit_failures=failures,fit_seconds_shared=timing,fit_calls=calls,
        requested_model_ids=[s.model_id for s in selected])


def save_families(states,output):
    output=Path(output);output.mkdir(parents=True,exist_ok=False)
    paths={}
    for family,state in states.items():
        path=output/f'{family}.npz'
        if family=='ii':pr.save_state(state,path)
        elif family=='A':mas.save_state(state,path)
        else:pm.save_state(state,path)
        paths[family]=str(path)
    return paths


def load_families(paths,phase_mode):
    result={}
    for family,path in paths.items():
        if family=='ii':result[family]=pr.load_state(path,expected_phase_mode=phase_mode)
        elif family=='A':result[family]=mas.load_state(path)
        else:result[family]=pm.load_state(path,expected_phase_mode=phase_mode)
    return result


def _relocation_node(path):
    """Reject traversal/symlinks before resolving or opening a relocation node."""
    path=Path(path)
    if '..' in path.parts:raise ValueError('Relocation traversal forbidden')
    absolute=path.absolute()
    current=Path(absolute.anchor)
    for part in absolute.parts[1:]:
        current=current/part
        if current.is_symlink():raise ValueError('Relocation symlink forbidden')
    return absolute


def _relocation_relative(token):
    if (not isinstance(token,str) or not token or '\\' in token or Path(token).is_absolute()
            or any(part in ('','.','..') for part in token.split('/'))):
        raise ValueError('Invalid manifest relative path; no traversal or normalization')
    return Path(token)


def resolve_saved_archives(directory,*,relocation_manifest=None):
    """Resolve ONLY completed saved model archives through an included manifest.

    A supplied manifest, or DELIVERY_MANIFEST.json enclosing a delivered run,
    explicitly authorizes original_project_root -> manifest.parent. All listed
    bytes and every required native companion must be present/hash-valid. No
    original-path fallback is attempted; source/audit metadata remains untouched.
    Without a manifest the legacy original-location behavior is unchanged.
    """
    directory=Path(directory)
    if relocation_manifest is None and ((directory/'RUN_MANIFEST.json').exists()
            or (directory/'RUN_MANIFEST.json').is_symlink()):
        relocation_manifest=directory/'RUN_MANIFEST.json'
    if relocation_manifest is None:
        for parent in (directory,*directory.parents):
            candidate=parent/'DELIVERY_MANIFEST.json'
            if candidate.exists() or candidate.is_symlink():
                relocation_manifest=candidate
                break
    if relocation_manifest is None:
        legacy=json.loads((directory/'comparison.json').read_text())
        if legacy.get('output') is not None and directory.absolute()!=Path(legacy['output']):
            raise ValueError('Relocated saved run requires an explicit delivery manifest; no original-path fallback')
        return legacy['model_archives']
    manifest_path=_relocation_node(relocation_manifest)
    root=manifest_path.parent
    manifest=json.loads(manifest_path.read_text())
    if manifest.get('schema')!='dpd-offline-delivery-v1':raise ValueError('Unsupported relocation manifest')
    original=manifest.get('original_project_root')
    if (not isinstance(original,str) or not Path(original).is_absolute() or '\\' in original
            or any(p in ('','.','..') for p in original.split('/')[1:])):
        raise ValueError('Explicit canonical original root required')
    authorized=manifest.get('comparison_directories')
    if authorized is None:
        run_relative=_relocation_relative(manifest.get('comparison_directory'))
        source_run_relative=run_relative
    else:
        if not isinstance(authorized,dict):raise ValueError('Invalid authorized run mapping')
        run_relative=_relocation_node(directory).relative_to(root)
        if run_relative.as_posix() not in authorized:raise ValueError('Run not authorized by relocation manifest')
        source_run_relative=_relocation_relative(authorized[run_relative.as_posix()])
    if _relocation_node(directory)!=root/run_relative:raise ValueError('Run not authorized by relocation manifest')
    files=manifest.get('files')
    if not isinstance(files,dict) or not files:raise ValueError('Included file manifest required')
    relocations=manifest.get('relocations',{})
    if not isinstance(relocations,dict):raise ValueError('Invalid relocation mapping')
    for old,new in relocations.items():
        _relocation_relative(old);_relocation_relative(new)
        if new not in files:raise ValueError('Relocation target not included in manifest')

    def included(relative):
        relative=_relocation_relative(relative).as_posix()
        relative=relocations.get(relative,relative)
        if relative not in files:raise ValueError(f'File not included in relocation manifest: {relative}')
        path=_relocation_node(root/relative)
        if not path.is_file():raise ValueError(f'Missing included relocation file: {relative}')
        info=files[relative]
        sha=info.get('sha256') if isinstance(info,dict) else None
        if (not isinstance(sha,str) or len(sha)!=64 or any(c not in '0123456789abcdef' for c in sha)
                or type(info.get('bytes')) is not int):raise ValueError('Invalid included file hash/size declaration')
        if path.stat().st_size!=info['bytes'] or hashlib.sha256(path.read_bytes()).hexdigest()!=sha:
            raise ValueError(f'Relocation included file hash/size mismatch: {relative}')
        return path

    for relative in files:included(relative)
    summary=json.loads(included((source_run_relative/'comparison.json').as_posix()).read_text())
    if summary.get('output')!=str(Path(original)/source_run_relative):
        raise ValueError('Saved source run does not match explicit original root mapping')
    for item in summary['dataset_index']:
        for name in ('target','teacher'):
            filename=item['records'][name]
            if _relocation_relative(filename).name!=filename:raise ValueError('Nonlocal dataset record reference')
            relative=source_run_relative/'dataset'/filename
            record=json.loads(included(relative.as_posix()).read_text())
            binary=record['bin_file']
            if _relocation_relative(binary).name!=binary:raise ValueError('Nonlocal dataset BIN reference')
            included((relative.parent/binary).as_posix())
    paths={}
    for family,token in summary['model_archives'].items():
        if (not isinstance(token,str) or '\\' in token
                or any(p in ('','.','..') for p in (token.split('/')[1:] if token.startswith('/') else token.split('/')))):
            raise ValueError('Invalid saved archive path')
        path=Path(token)
        try:relative=path.relative_to(original) if path.is_absolute() else _relocation_relative(token)
        except ValueError as exc:raise ValueError('External archive outside original root forbidden') from exc
        if relative.parent!=source_run_relative/'models' or relative.suffix!='.npz':
            raise ValueError('Archive outside declared saved-run models forbidden')
        paths[family]=included(relative.as_posix())
        if family=='A':companions=[]
        elif family=='ii':companions=[relative.with_suffix('.nn.npz'),relative.with_suffix('.nn.front.npz')]
        elif family in ('carrier','dvr'):
            native=relative.with_suffix('.model.npz');companions=[native]
            if family=='carrier':
                companions += [native.with_name(native.name+f'.gmp{i}.npz')
                    for i in range(len(summary['settings']['carrier_centers_hz']))]
        else:raise ValueError('Unknown saved model family')
        for companion in companions:included(companion.as_posix())
    return paths


def load_run(directory,*,relocation_manifest=None):
    """Read exact archived settings, IQ bins/metadata and non-pickle models.

    반환: (summary dict, Settings, tuple[ReferencePair], ID->Candidate dict).
    IQ retains original dtype, sample-index origin, Hz clock, units and planes;
    source file hashes and grouped split/native companion contracts are checked.
    This performs disk reads only: no fit, ILC, transport, arm or RF side effect.
    An enclosing delivery manifest must match the current declared snapshot.
    """
    directory=Path(directory)
    archive_paths=resolve_saved_archives(directory,relocation_manifest=relocation_manifest)
    summary=mas._decode(json.loads((directory/'comparison.json').read_text()))
    raw=dict(summary['settings'])
    for key in ('gmp_powers','gmp_cross_lags','elm_nodes','carrier_centers_hz'):
        raw[key]=tuple(raw[key])
    settings=Settings(**raw)
    pairs=[]
    for item in summary['dataset_index']:
        target=load_record(directory/'dataset'/item['records']['target'])
        teacher=load_record(directory/'dataset'/item['records']['teacher'])
        for r in (target,teacher):
            if digest_iq(r.iq)!=summary['raw_sha256'][r.record_id]:
                raise ValueError('Archived raw IQ hash mismatch')
        pairs.append(ma.ReferencePair(target,teacher,item['adapter']['supported_teacher_kind']))
    ii._owners(tuple(pairs),summary['split'])
    states=load_families(archive_paths,settings.phase_mode)
    candidates={s.model_id:Candidate(s,states[s.family],settings) for s in REGISTRY if s.family in states}
    return summary,settings,tuple(pairs),candidates


def common_indices(predictions,teacher):
    """Actual set intersection only. Never pads failed/missing candidates."""
    rows=np.arange(teacher.reference_drive.valid_start,teacher.reference_drive.valid_stop)
    for prediction in predictions.values():rows=np.intersect1d(rows,prediction.sample_indices)
    if not len(rows):raise ValueError('Empty actual common raw-reference intersection')
    if not np.all(np.diff(rows)==1):raise ValueError('Noncontiguous common mask cannot use interval metrics')
    return rows


def _fronts_and_nns(candidate):
    s,state=candidate.spec,candidate.state
    if s.family=='A':return [('joint_A',state.diagnostics)],[state.coefficients,state.column_rms,state.feature_rms,*state.weights,*state.biases]
    if s.family=='ii':
        n=state.nn;f=n.front
        return [('GMP',f.diagnostics)],[f.coefficients,f.column_rms,f.feature_rms,n.feature_mean,n.feature_rms,*n.parameters.values()]
    m=state.model;fronts=[];arrays=[];nns=[]
    if s.family=='carrier':
        if s.model_id=='v':
            fronts=[(k,f.diagnostics) for k,f in m.fronts.items()]
            arrays=[a for f in m.fronts.values() for a in (f.coefficients,f.column_rms,f.feature_rms)]
            nns=[m.residual]
        else:nns=list(m.direct.values())
    else:
        front_kind={'i':'i','iii':'d','iv':'i','vi':'vi','vii':'vi'}.get(s.model_id)
        if front_kind:
            f=m.fronts[front_kind]
            fronts=[(front_kind,diag) for diag in f.audit['stages']]
            arrays=[f.coefficients,f.column_rms]
        if s.model_id in ('iii','iv','vii'):nns=[m.residuals[s.model_id]]
        if s.model_id=='x':nns=list(m.experts);arrays=[np.asarray(m.boundaries,dtype=float)]
    for n in nns:arrays.extend((n.feature_mean,n.feature_rms,*n.parameters.values()))
    return fronts,arrays


def complexity(candidate,fit_seconds):
    fronts,arrays=_fronts_and_nns(candidate)
    ranks=[dict(component=name,raw_rank=d.get('raw',{}).get('numerical_rank'),raw_columns=d.get('raw',{}).get('columns'),
        retained_rank=d.get('scaled_retained',{}).get('numerical_rank'),retained_columns=d.get('scaled_retained',{}).get('columns')) for name,d in fronts]
    state=candidate.state;s=candidate.spec
    if s.family=='A':
        front_counts={'joint_A':state.diagnostics['rows']};nn_counts={}
    elif s.family=='ii':
        front_counts={'GMP':state.nn.front.diagnostics['rows']}
        nn_counts={'ii':sum(b-a for a,b in state.nn.audit['rows']['train_residual'].values())}
    elif s.family=='carrier':
        front_counts={k:f.diagnostics['rows'] for k,f in state.model.fronts.items()} if s.model_id=='v' else {}
        nns=[('v',state.model.residual)] if s.model_id=='v' else list(state.model.direct.items())
        nn_counts={name:(sum(len(rows) for rows in n.audit['phase_training_rows']['train_residual'])
            if 'phase_training_rows' in n.audit else sum(b-a for a,b in n.audit['raw_row_intervals']['train_residual']))
            for name,n in nns}
    else:
        m=state.model;k={'i':'i','iii':'d','iv':'i','vi':'vi','vii':'vi'}.get(s.model_id)
        front_counts={} if k is None else {k:sum(len(rows) for rows in m.fronts[k].audit['training_rows'].values())}
        if s.model_id=='x':
            nn_counts={f'x:{i}':(sum(len(rows) for rows in n.audit['phase_training_rows']['train_residual'])
                if 'phase_training_rows' in n.audit else sum(len(rows) for rows in m.audit['expert_training_rows'][str(i)]['train_residual'].values()))
                for i,n in enumerate(m.experts)}
        elif s.model_id in ('iii','iv','vii'):
            n=m.residuals[s.model_id]
            nn_counts={s.model_id:(sum(len(rows) for rows in n.audit['phase_training_rows']['train_residual'])
                if 'phase_training_rows' in n.audit else sum(b-a for a,b in n.audit['raw_row_intervals']['train_residual']))}
        else:nn_counts={}
    return dict(predictor_numeric_array_bytes=sum(a.nbytes for a in arrays),
        real_array_values=sum(a.size for a in arrays if not np.iscomplexobj(a)),
        complex_array_values=sum(a.size for a in arrays if np.iscomplexobj(a)),
        size_definition='predictor coefficient/NN/normalization arrays; shared archive and filter/metadata costs separate',
        ranks=ranks or None,rank_reason=None if ranks else 'direct NN/expert predictor has no LS design rank',
        fit_seconds_shared_family=fit_seconds,family_fit_cost_must_not_be_summed_per_model=True,
        actual_train_front_rows_by_component=front_counts,actual_train_residual_rows_by_NN=nn_counts,
        row_count_rule='actual design rows; routed expert rows counted explicitly, never bounding-interval padding',
        operations_per_sample=None,operations_reason='not instrumented; no invented FLOP estimate')


def _energy_score(prediction,reference):
    error=float(np.sum(abs(prediction-reference)**2));energy=float(np.sum(abs(reference)**2))
    return dict(error_energy=error,reference_energy=energy,nmse_db=None if energy<=0 else
        (-float('inf') if error==0 else float(10*np.log10(error/energy))),gain_fit=False)


def evaluate_waveform(teacher,candidates,settings,plant,output,loaded_candidates=None):
    target=teacher.pair.target;output=Path(output)
    journal=Journal(output/'records')
    predictions={};failures={};call_audit=[]
    for spec in REGISTRY:
        if spec.model_id not in candidates:
            failures[spec.model_id]=dict(stage='fit',reason='family fit failed; see fit_failures',sample_indices=None)
            continue
        try:
            pred=candidates[spec.model_id].apply(target)
            if loaded_candidates is not None:
                loaded=loaded_candidates[spec.model_id].apply(target)
                np.testing.assert_array_equal(pred.iq,loaded.iq)
                np.testing.assert_array_equal(pred.sample_indices,loaded.sample_indices)
            predictions[spec.model_id]=pred
            call_audit.append(dict(model_id=spec.model_id,actual_apply_returned=True,teacher_argument=False,
                original_indices=pred.sample_indices.tolist(),apply_seconds=pred.apply_seconds,
                loaded_prediction_exact=loaded_candidates is not None))
        except Exception as exc:
            failures[spec.model_id]=dict(stage='apply',reason=f'{type(exc).__name__}: {exc}',sample_indices=None,
                mask_reason='apply failed before returning a valid raw-index prediction')
    selected=teacher.result.selected_drive
    valid_teacher=teacher.pair.reference_drive
    predictions['ILC']=Prediction(selected.iq[valid_teacher.valid_start:valid_teacher.valid_stop],
        np.arange(valid_teacher.valid_start,valid_teacher.valid_stop),0.,
        check_limits(selected.iq,settings.limits),dict(selected_observed_drive_id=selected.record_id))
    rows=common_indices(predictions,teacher.pair)
    complete=all(s.model_id in predictions for s in REGISTRY)
    local_target=replace(target,record_id=f'{target.record_id}-common-evaluation-target',iq=target.iq[rows],
        valid_start=0,valid_stop=len(rows),source_path='explicit common raw indices; no padding')
    target_ref=journal.record(local_target)
    teacher_iq=selected.iq[rows]
    scores={};plot_records={};drive_scores={};before_observations=len(plant.calls)
    for name,pred in predictions.items():
        raw_evaluation_ref=None
        try:
            positions=np.searchsorted(pred.sample_indices,rows)
            if not np.array_equal(pred.sample_indices[positions],rows):raise ValueError('Missing actual common row')
            drive=replace(local_target,record_id=f'{target.record_id}-{name}-evaluated-drive',role='drive',iq=pred.iq[positions],
                source_path=f'actual model prediction:{name};ILC source={selected.record_id if name=="ILC" else "none"}')
            drive_scores[name]=_energy_score(drive.iq,teacher_iq)
            np.savez_compressed(output/f'{name}-prediction.npz',sample_indices=rows,
                target=local_target.iq,teacher_drive=teacher_iq,drive=drive.iq)
            acquired=plant.acquire(drive,purpose=f'fresh_evaluation:{name}',extended=True)
            eval_target=local_target
            if plant.adapter is not None:
                raw_evaluation_ref=journal.record(acquired.record)
                corrected=plant.adapter.apply(local_target,drive,acquired)
                if corrected.interval!=(0,len(rows)):
                    raise ValueError('Extended actual evaluation capture must cover every common index')
                eval_target,drive,observed=corrected.target,corrected.drive,corrected.observed
                journal.event(kind='evaluation_alignment',raw_observation=raw_evaluation_ref,
                              alignment=corrected.audit)
            else:
                observed=acquired
            if output_eligibility(observed,drive)['status']!='eligible_not_scored':raise ValueError('Fresh callback correspondence failure')
            metric=nmse(eval_target,observed,drive,comparison=ComparisonSpec(eval_target.record_id,drive.record_id,
                observed.record_id,(0,len(rows))))
            fft=power_spectrum(observed,drive=drive,valid_interval=(0,len(rows)),nfft=settings.fft_nfft,window='hann_periodic',center_hz=0.)
            estimates={}
            W=settings.carrier_passband_hz
            for center in settings.carrier_centers_hz:
                estimates[str(center)]=aclr(observed,drive,valid_interval=(0,len(rows)),nfft=settings.fft_nfft,
                    window='hann_periodic',center_hz=0.,observed_band_hz=(-settings.rx_sample_rate_hz/2,settings.rx_sample_rate_hz/2),
                    main_band_hz=(center-W,center+W),left_band_hz=(center-3*W,center-W),right_band_hz=(center+W,center+3*W))
            am=am_data(drive,observed,valid_interval=(0,len(rows)),zero_threshold=0.,phase_policy='principal')
            refs=dict(target=journal.record(eval_target),drive=journal.record(drive),observed=journal.record(observed))
            for reference,record in ((refs['drive'],drive),(refs['observed'],observed)):
                reread=load_record(journal.path/reference)
                np.testing.assert_array_equal(reread.iq,record.iq)
                assert reread.record_id==record.record_id
            np.savez_compressed(output/f'{name}-evaluation.npz',sample_indices=rows,target=local_target.iq,
                teacher_drive=teacher_iq,drive=drive.iq,observed=observed.iq,frequency_hz=fft['frequency_hz'],psd=fft['psd'],
                am_input=am['input_amplitude'],am_output=am['output_amplitude'],phase_difference=am['phase_difference_rad'],phase_valid=am['phase_valid'])
            scores[name]=dict(status='evaluated',drive_reference=_energy_score(drive.iq,teacher_iq),toy_output=metric,
                digital=check_limits(drive.iq,settings.limits),fft_band_estimates=estimates,
                measured_aclr=None,measured_aclr_reason='No FSW/real capture; FFT toy estimate only',
                evm=None,evm_reason='No modulation symbols/reference demodulator specified',
                apply_seconds=pred.apply_seconds,feedback_observations_for_test_adaptation=teacher.result.measurement_attempts if name=='ILC' else 0,
                fresh_evaluation_observations=1,record_references=refs,drive_sha256=digest_iq(drive.iq),
                corresponding_drive_id=observed.corresponding_drive_id,output_record_id=observed.record_id)
            plot_records[name]=(drive,observed)
        except Exception as exc:
            failures[name]=dict(stage='fresh evaluation',reason=f'{type(exc).__name__}: {exc}',sample_indices=rows.tolist(),
                status='unsupported_band' if 'bandwidth' in str(exc) else 'failed',
                raw_observation=raw_evaluation_ref if plant.adapter is not None else None,
                PA_metric='unevaluated; never bypassed or fitted to pass')
    summary=dict(target_id=target.record_id,waveform_id=target.waveform_id,trajectory_id=teacher.result.trajectory_id,
        registry_model_count=len(REGISTRY),prediction_success_count=sum(s.model_id in predictions for s in REGISTRY),
        evaluation_success_count=sum(s.model_id in scores for s in REGISTRY),
        all_ten_and_ilc_common_intersection=complete,common_scope='all ten + selected observed ILC' if complete else 'successful subset ONLY; not all ten',
        sample_indices=rows.tolist(),interval=[int(rows[0]),int(rows[-1])+1],samples=len(rows),padding=False,
        original_masks={name:p.sample_indices.tolist() for name,p in predictions.items()},
        failures=failures,actual_apply_calls=call_audit,scores=scores,
        drive_reference_scores=drive_scores,
        fresh_evaluation_callback_count=len(plant.calls)-before_observations,
        ilc_test_adaptation_observations=teacher.result.measurement_attempts,
        ilc_test_adaptation_cost=teacher.result.observation_cost_spent,
        ilc_selected_observed_drive_id=selected.record_id)
    write_json(output/'waveform-summary.json',summary)
    return summary,plot_records


def comparison_table(summary):
    """One honest table for registered models and a separate feedback ILC row."""
    table=[]
    for spec in REGISTRY:
        metric=summary['aggregate_test'].get(spec.model_id)
        size=summary['complexity'].get(spec.model_id,{})
        applied=[w['scores'][spec.model_id] for w in summary['comparisons'] if spec.model_id in w['scores']]
        unsupported=any(w['failures'].get(spec.model_id,{}).get('status')=='unsupported_band' for w in summary['comparisons'])
        table.append(dict(model=spec.model_id,status='evaluated' if metric is not None else ('unsupported_band' if unsupported else 'failed_or_incomplete'),
            drive_reference_nmse_db=summary.get('aggregate_drive_reference',{}).get(spec.model_id,{}).get('nmse_db')
                if metric is None else metric['drive_reference_nmse_db'],
            fresh_toy_output_nmse_db=None if metric is None else metric['toy_output_nmse_db'],
            digital_peak=None if metric is None else metric['peak_digital'],
            digital_rms_max_per_waveform=None if metric is None else metric['rms_digital_max_per_waveform'],
            digital_papr_db_max_per_waveform=None if metric is None else metric['papr_db_max_per_waveform'],
            fit_seconds_shared_family=size.get('fit_seconds_shared_family'),
            apply_seconds_test_total=sum(a['apply_seconds'] for w in summary['comparisons'] for a in w['actual_apply_calls'] if a['model_id']==spec.model_id),
            test_feedback_observations=0,fresh_test_evaluation_observations=sum(
                spec.model_id in w['scores'] or w['failures'].get(spec.model_id,{}).get('stage')=='fresh evaluation'
                for w in summary['comparisons']),
            test_adaptation_seconds=0.,
            predictor_numeric_array_bytes=size.get('predictor_numeric_array_bytes'),
            shared_family_archive_bytes=size.get('shared_family_archive_bytes'),
            raw_and_retained_ranks=size.get('ranks'),rank_reason=size.get('rank_reason'),
            measured_aclr=None,measured_evm=None,missing_measurement_reason='No real PA/FSW/symbol reference; see per-waveform FFT estimates',
            phase_mode=summary['phase_mode'] if spec.phase_applicable else 'not_applicable',
            fit_family=spec.family))
    metric=summary['aggregate_test'].get('ILC')
    applied=[w['scores']['ILC'] for w in summary['comparisons'] if 'ILC' in w['scores']]
    table.append(dict(model='ILC',status='evaluated' if metric is not None else 'failed_or_incomplete',
        drive_reference_nmse_db=None if metric is None else metric['drive_reference_nmse_db'],
        fresh_toy_output_nmse_db=None if metric is None else metric['toy_output_nmse_db'],
        digital_peak=None if metric is None else metric['peak_digital'],
        digital_rms_max_per_waveform=None if metric is None else metric['rms_digital_max_per_waveform'],
        digital_papr_db_max_per_waveform=None if metric is None else metric['papr_db_max_per_waveform'],
        fit_seconds_shared_family=None,apply_seconds_test_total=sum(a['apply_seconds'] for a in applied),
        test_feedback_observations=sum(w['ilc_test_adaptation_observations'] for w in summary['comparisons']),
        fresh_test_evaluation_observations=sum(a['fresh_evaluation_observations'] for a in applied),
        test_adaptation_seconds=sum(item['ilc']['seconds'] for item in summary['dataset_index'] if item['partition']=='test'),
        predictor_numeric_array_bytes=None,shared_family_archive_bytes=None,raw_and_retained_ranks=None,
        rank_reason='iterative per-waveform feedback, not a learned LS model',measured_aclr=None,measured_evm=None,
        missing_measurement_reason='toy only; no FSW/EVM reference',phase_mode='not_applicable',fit_family=None))
    return table


def render_plots(summary,records,settings,output):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from plots import plot_power_spectrum,plot_am_am,plot_am_pm
    names=[s.model_id for s in REGISTRY]+['ILC']
    aggregate=summary['aggregate_test']
    available=[n for n in names if n in aggregate]
    fig,axes=plt.subplots(1,2,figsize=(13,4))
    for ax,key in zip(axes,('drive_reference_nmse_db','toy_output_nmse_db')):
        values=[aggregate[n][key] for n in available]
        ax.bar(available,[v if np.isfinite(v) else np.nan for v in values])
        for i,v in enumerate(values):
            if not np.isfinite(v):ax.text(i,0,'exact (-inf)',rotation=90,ha='center',va='top')
    axes[0].set_title('Synthetic observed-mock-ILC drive reproduction')
    axes[1].set_title('Fresh scalar toy output NMSE; NOT measured PA')
    for ax in axes:ax.set_ylabel('NMSE dB');ax.grid(True,axis='y')
    fig.tight_layout();fig.savefig(Path(output)/'comparison.png');plt.close(fig)
    fig,axes=plt.subplots(1,3,figsize=(16,4))
    for name in ('viii','x','ILC'):
        if name not in records:continue
        drive,observed=records[name];interval=(0,len(drive.iq))
        plot_power_spectrum(observed,drive=drive,valid_interval=interval,nfft=settings.fft_nfft,window='hann_periodic',center_hz=0.,ax=axes[0])
        axes[0].lines[-1].set_label(name)
        plot_am_am(drive,observed,valid_interval=interval,ax=axes[1])
        plot_am_pm(drive,observed,valid_interval=interval,zero_threshold=0.,phase_policy='principal',ax=axes[2])
    axes[0].legend();fig.tight_layout();fig.savefig(Path(output)/'toy-spectrum-am.png');plt.close(fig)


def recover_checkpoint(directory,settings,output):
    """Explicit recovery of an interrupted metrics stage; never reruns ILC/fit.

    Actual native archives, accepted journals, raw hashes, split and settings are
    revalidated. Callback timing comes from the real journal return durations,
    not invented lost in-process timer values. Original failed artifacts remain.
    """
    directory=Path(directory);output=Path(output)
    if settings.phase_mode!='off':raise ValueError('This recovery format is native OFF only')
    paths={name:str(directory/'models'/f'{name}.npz') for name in ('dvr','ii','carrier','A')}
    states=load_families(paths,'off')
    split=dict(status='partitioned_not_scored',**states['dvr'].model.audit['split'])
    gmp=ma.ModelConfig(gmp_memory=settings.gmp_memory,gmp_powers=settings.gmp_powers,cross_lags=settings.gmp_cross_lags,
        hidden_nodes=(),feature_taps=1,output_taps=1,ridge=settings.ridge)
    nn=dict(history_taps=settings.history_taps,hidden_width=settings.hidden_width,seed=settings.nn_seed,
        epochs=settings.nn_epochs,patience=settings.nn_patience,learning_rate=settings.learning_rate)
    expected_c=cm.CarrierConfig(bank=settings.bank(),gmp=gmp,**nn)
    expected_d=dm.DVRModelsConfig(front=FrontConfig(gmp=gmp,dvr=DVRConfig(),bank=settings.bank(),ridge=settings.ridge),**nn)
    expected_a=replace(gmp,hidden_nodes=settings.elm_nodes,feature_taps=2,output_taps=2,seed=settings.nn_seed)
    if (states['carrier'].model.config!=expected_c or states['dvr'].model.config!=expected_d
            or states['ii'].config.residual!=ii.ResidualConfig(gmp=gmp,**nn) or states['A'].config!=expected_a):
        raise ValueError('Recovery settings do not match actual trained checkpoint')
    if states['carrier'].model.limits!=settings.limits or states['dvr'].model.limits!=settings.limits or states['ii'].nn.limits!=settings.limits:
        raise ValueError('Recovery digital limits mismatch')
    shutil.copytree(directory/'ilc',output/'ilc')
    fractional=settings.alignment=='fixed-fractional-complex-v2'
    recovered_adapter=None
    if fractional:
        recovered_adapter=FrozenObservationAdapter(load_manifest(directory/'frozen-path-plan.json'))
        save_manifest(recovered_adapter.plan,output/'frozen-path-plan.json')
    expected_data,_=synthetic_dataset(samples=settings.tx_samples,waveforms=8,data_seed=settings.data_seed)
    expected_raw={p.target.record_id:digest_iq(p.target.iq) for p in expected_data}
    teachers=[];ledger=[]
    for metadata_path in sorted(directory.glob('synthetic-carrier-w*-generator.json')):
        metadata=json.loads(metadata_path.read_text());waveform=metadata['original_metadata']['waveform_id']
        journal=output/'ilc'/waveform
        summary=json.loads((journal/'summary.json').read_text())
        if summary['status']!='converged' or summary['unobserved_candidate_id'] is not None or summary['latch_tripped']:
            raise ValueError('Recovery requires converged observed ILC checkpoints')
        events=[json.loads(line) for line in (journal/'events.jsonl').read_text().splitlines()]
        start=events[0]
        expected_update=f'MOCK-LINEAR-ONLY:u_next=u+{settings.ilc_step!r}*(x-y);g={settings.gain!r}'
        if fractional:
            expected_update=f'MOCK-FIXED-ERROR:u_next=u+{settings.ilc_step!r}*(x-y);PA={settings.gain!r}'
        expected_budgets=dict(iterations=settings.ilc_max_observations,seconds=settings.ilc_max_seconds,
            observations=settings.ilc_max_observations,observation_cost=settings.ilc_observation_cost,
            max_observation_cost=settings.ilc_observation_cost*settings.ilc_max_observations)
        if (start['update_rule_id']!=expected_update or start['limits']!=asdict(settings.limits)
                or start['budgets']!=expected_budgets or start['tolerance_mse']!=settings.ilc_tolerance_mse
                or start['config']!=asdict(ExperimentConfig(settings.tx_samples,settings.tx_sample_rate_hz,settings.rx_samples,settings.rx_sample_rate_hz,settings.nn_seed))):
            raise ValueError('Recovery plant/ILC/source settings mismatch')
        target=next(iter(iter_records(journal)))
        if expected_raw.get(target.record_id)!=metadata['raw_sha256']:raise ValueError('Recovery generator/seed mismatch')
        selected=load_record(journal/summary['selected_drive'])
        result=ILCResult(summary['trajectory_id'],summary['status'],summary['reason'],selected,
            load_record(journal/summary['last_observed_drive']),load_record(journal/summary['best_observed_drive']),None,
            str(journal/'events.jsonl'),summary['measurement_attempts'],summary['completed_observations'],
            summary['accepted_observations'],summary['observation_cost_spent'],summary['elapsed_seconds'])
        if digest_iq(target.iq)!=metadata['raw_sha256']:raise ValueError('Recovery raw target hash mismatch')
        teacher=adapt_mock_ilc(target,result,journal);teachers.append(teacher)
        shutil.copy2(metadata_path,output/metadata_path.name)
        for event in events:
            if event['kind']!='measurement_return':continue
            drive=load_record(journal/event['drive']);observed=load_record(journal/event['observation'])
            if fractional:
                audit=summary['alignment']
                if audit['plan_sha256']!=recovered_adapter.plan_sha256:
                    raise ValueError('Recovery frozen plan hash mismatch')
                expected=analytic_capture(drive,delay=settings.measurement_delay_samples,
                    gain=complex(settings.measurement_gain_real,settings.measurement_gain_imag),
                    pa_gain=settings.gain,nonlinear=settings.plant_nonlinear,
                    samples=settings.rx_samples,origin=settings.measurement_origin_samples,
                    acquisition_id=observed.record_id)
                np.testing.assert_array_equal(observed.iq,expected.iq)
            else:
                np.testing.assert_array_equal(observed.iq,settings.gain*drive.iq)
            ledger.append(dict(purpose='ILC_iteration',drive_id=drive.record_id,observation_id=observed.record_id,
                drive_sha256=digest_iq(drive.iq),output_sha256=digest_iq(observed.iq),samples=len(observed.iq),
                **(dict(tx_samples=len(drive.iq),time_origin_samples=settings.measurement_origin_samples,
                        plan_sha256=recovered_adapter.plan_sha256) if fractional else {}),
                seconds=event['seconds'],seconds_source='original measurement_return journal duration, including journal overhead',
                safety=check_limits(drive.iq,settings.limits),provenance='mock',measured=False))
    if len(teachers)!=8:raise ValueError('Recovery needs all eight original independent ILC waveforms')
    ii._owners(tuple(t.pair for t in teachers),split)
    times={name:(state.nn.fit_seconds if name=='ii' else state.fit_seconds if name=='A' else state.model.fit_seconds)
           for name,state in states.items()}
    calls=[dict(family=name,actual_fit_returned=True,entrypoint='validated actual fitted native checkpoint from interrupted run',
        checkpoint_source=paths[name],timing_source='saved native fit_seconds; lost wrapper overhead not reconstructed',
        train_front_ids=list(split['train_front']),train_residual_ids=list(split['train_residual']) if name!='A' else [],
        test_used_for_selection=False) for name in states]
    return tuple(teachers),split,dict(states=states,fit_failures={},fit_seconds_shared=times,fit_calls=calls),ledger


def run(settings=None,*,output_dir=None,resume_from=None):
    settings=Settings() if settings is None else settings
    if not isinstance(settings,Settings):raise ValueError('Settings required')
    output=Path(output_dir) if output_dir is not None else Path(__file__).resolve().parent/'results'/uuid.uuid4().hex
    output.mkdir(parents=True,exist_ok=False)
    started=perf_counter();plant=ToyPlant(settings)

    if resume_from is None:
        teachers,split=prepare_teachers(settings,output,plant)
        fit=None
    else:
        teachers,split,fit,plant.calls=recover_checkpoint(resume_from,settings,output)
        if settings.alignment=='fixed-fractional-complex-v2':
            plant.adapter=FrozenObservationAdapter(load_manifest(output/'frozen-path-plan.json'))
    pairs=tuple(t.pair for t in teachers)
    raw_before={r.record_id:digest_iq(r.iq) for p in pairs for r in (p.target,p.reference_drive)}
    data_journal=Journal(output/'dataset')
    dataset_index=[]
    for teacher in teachers:
        p=teacher.pair
        refs=dict(target=data_journal.record(p.target),teacher=data_journal.record(p.reference_drive))
        part=next(part for part in PARTS if p.target.record_id in split[part])
        dataset_index.append(dict(partition=part,records=refs,adapter=teacher.audit,
            ilc=dict(status=teacher.result.status,trajectory_id=teacher.result.trajectory_id,
                attempts=teacher.result.measurement_attempts,completed=teacher.result.completed_observations,
                accepted=teacher.result.accepted_observations,cost=teacher.result.observation_cost_spent,
                seconds=teacher.result.elapsed_seconds,history=teacher.result.history_path,
                selected_drive_id=p.reference_drive.record_id)))
    # Bind this run to its actual synthetic input snapshots, not to an unrelated
    # mutable external waveform. File hashes and IQ hashes are distinct IDs.
    from signal_catalog import write_run_provenance
    write_run_provenance(output,settings.source,dataset_index)
    if fit is None:
        candidates,fit=fit_candidates(pairs,split,settings)
    else:
        candidates={s.model_id:Candidate(s,fit['states'][s.family],settings) for s in REGISTRY}
    paths=save_families(fit['states'],output/'models')
    restored=load_families(paths,settings.phase_mode)
    loaded={s.model_id:Candidate(s,restored[s.family],settings) for s in REGISTRY if s.family in restored}
    comparisons=[];plot_records={}
    for teacher in teachers:
        if teacher.pair.target.record_id not in split['test']:continue
        path=output/'evaluation'/teacher.pair.target.waveform_id;path.mkdir(parents=True)
        value,records=evaluate_waveform(teacher,candidates,settings,plant,path,loaded)
        comparisons.append(value)
        if not plot_records:plot_records=records
    aggregate={}
    for name in [s.model_id for s in REGISTRY]+['ILC']:
        parts=[v['scores'][name] for v in comparisons if name in v['scores']]
        if len(parts)!=len(comparisons):continue
        drive_error=sum(p['drive_reference']['error_energy'] for p in parts)
        drive_energy=sum(p['drive_reference']['reference_energy'] for p in parts)
        output_error=sum(p['toy_output']['error_energy'] for p in parts)
        output_energy=sum(p['toy_output']['reference_energy'] for p in parts)
        aggregate[name]=dict(drive_reference_nmse_db=-float('inf') if drive_error==0 else float(10*np.log10(drive_error/drive_energy)),
            toy_output_nmse_db=-float('inf') if output_error==0 else float(10*np.log10(output_error/output_energy)),
            peak_digital=max(p['digital']['peak_digital'] for p in parts),
            rms_digital_max_per_waveform=max(p['digital']['rms_digital'] for p in parts),
            papr_db_max_per_waveform=max((p['digital']['papr_db'] for p in parts if p['digital']['papr_db'] is not None),default=None),
            test_feedback_observations=sum(p['feedback_observations_for_test_adaptation'] for p in parts),
            fresh_evaluation_observations=sum(p['fresh_evaluation_observations'] for p in parts))
    for p in pairs:
        for r in (p.target,p.reference_drive):assert raw_before[r.record_id]==digest_iq(r.iq)
    successful=[s.model_id for s in REGISTRY if s.model_id in aggregate]
    family_files={family:[str(p) for p in (output/'models').glob(Path(path).name+'*')] for family,path in paths.items()}
    complexity_table={name:complexity(c,fit['fit_seconds_shared'][c.spec.family]) for name,c in candidates.items()}
    for name,value in complexity_table.items():
        family=candidates[name].spec.family
        # All archives in this family, including companion suffix variants.
        files=[p for p in (output/'models').iterdir() if p.name.startswith(family+'.') and p.suffix=='.npz']
        value['shared_family_archive_bytes']=sum(p.stat().st_size for p in files)
    aggregate_drive_reference={}
    for name in [s.model_id for s in REGISTRY]+['ILC']:
        values=[w['drive_reference_scores'][name] for w in comparisons if name in w['drive_reference_scores']]
        if len(values)==len(comparisons):
            error=sum(v['error_energy'] for v in values);energy=sum(v['reference_energy'] for v in values)
            aggregate_drive_reference[name]=dict(error_energy=error,reference_energy=energy,
                nmse_db=-float('inf') if error==0 else float(10*np.log10(error/energy)),gain_fit=False)
    safe_report=run_safe_scenarios(output/'safe-closed-loop')
    summary=dict(schema='comparison-fractional-ilc-v2',output=str(output.resolve()),settings=asdict(settings),
        safe_closed_loop=safe_report,prior_identity_run_is_intermediate=True,
        registry=registry_manifest(),registry_model_count=len(REGISTRY),successful_model_ids=successful,successful_model_count=len(successful),
        ilc_reference_separate=True,real_measured_data_present=False,source='synthetic/mock only',
        teacher_adapter='actual accepted selected mock ILC -> supported synthetic_teacher; never measured recorded_ilc_drive',
        split=split,dataset_index=dataset_index,raw_sha256=raw_before,model_archives=paths,
        fit_failures=fit['fit_failures'],fit_calls=fit['fit_calls'],complexity=complexity_table,
        phase_mode=settings.phase_mode,phase_applicable_model_ids=[s.model_id for s in REGISTRY if s.phase_applicable],
        comparisons=comparisons,aggregate_test=aggregate,aggregate_drive_reference=aggregate_drive_reference,
        observation_costs=dict(total_ilc_attempts=sum(t.result.measurement_attempts for t in teachers),
            per_partition={part:sum(t.result.measurement_attempts for t in teachers if t.pair.target.record_id in split[part]) for part in PARTS},
            fresh_evaluation_calls=sum(c['purpose'].startswith('fresh_evaluation:') for c in plant.calls),
            callbacks_total=len(plant.calls),test_ILC_adaptation_is_NOT_zero_feedback=True,
            sample_counts_are_logged_per_callback=True),
        callback_ledger=plant.calls,model_test_adaptation_feedback=0,raw_unchanged=True,nonpickle_roundtrip_checked=True,
        recovery=None if resume_from is None else dict(source=str(Path(resume_from).resolve()),
            cause='explicit checkpoint recovery after integration boundary failure; original artifacts retained',
            ILC_and_model_fits_repeated=False,original_artifacts_preserved=True,
            prior_evaluation_attempts=sum(json.loads(p.read_text())['fresh_evaluation_callback_count']
                for p in (Path(resume_from)/'evaluation').glob('*/waveform-summary.json')),
            prior_healthy_SG_attempt='failed before configure/TX because generated fixture used incompatible units',
            original_source_hash='not captured before first failure; current source hash is recovery code, not original fit producer',
            timing='native saved fit times and real journal callback durations; wrapper overhead not fabricated'),
        test_used_for_model_or_epoch_or_mode_selection=False,
        model_A_smoke_seed_count=1,model_A_original_five_seed_evidence_not_replaced=True,
        fit_data_consumption='A/i/vi use train_front; NN paths additionally use train_residual; validation selects NN checkpoints; ILC adapts every waveform including test',
        alignment=dict(applied=settings.alignment,fractional_supported_in_this_entrypoint=True,
            plan_sha256=None if plant.adapter is None else plant.adapter.plan_sha256,
            scope='Every raw ILC acquisition and fresh comparison capture; fixed independent PA-bypass calibration'),
        unfinished=dict(real_SG_SA=False,real_power_control=False,measured_PA_ILC=False,
            guessed_WV_MAT_IO=False,external_hidden_state=False),
        wall_seconds=perf_counter()-started,source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    summary['table']=comparison_table(summary)
    with (output/'table.csv').open('w',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=list(summary['table'][0]))
        writer.writeheader()
        for row in summary['table']:
            writer.writerow({k:json.dumps(v,allow_nan=False) if isinstance(v,(dict,list)) else v for k,v in row.items()})
    render_plots(summary,plot_records,settings,output)
    write_json(output/'comparison.json',summary)
    write_json(output/'settings.json',asdict(settings));write_json(output/'split.json',split)
    reread=mas._decode(json.loads((output/'comparison.json').read_text()))
    assert reread['successful_model_count']==summary['successful_model_count']
    assert reread['raw_sha256']==summary['raw_sha256']
    from signal_catalog import write_saved_manifest
    write_saved_manifest(output)
    latest=Path(__file__).resolve().parent/'results'/'latest-run.json'
    latest.parent.mkdir(parents=True,exist_ok=True);write_json(latest,dict(output=str(output.resolve())))
    print(json.dumps(mas._encode({k:summary[k] for k in ('output','registry_model_count','successful_model_count',
        'successful_model_ids','phase_mode','aggregate_test','observation_costs','fit_failures','wall_seconds')}),indent=2,allow_nan=False))
    return summary


if __name__=='__main__':run()
