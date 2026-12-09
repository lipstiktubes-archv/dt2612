"""Frozen measurement-path correction for callback/file ILC acquisitions.

The calibration bypasses the PA: its forward gain is RX-path gain, never PA
linear gain or a fit to iteration error. No fitting occurs in the adapter.
Origins are integer TX-clock coordinates for raw IQ index zero. There is no
resampling, padded sample, wrapped index or inferred time origin.
"""
from dataclasses import asdict, dataclass, replace
import hashlib
import json
import math
from pathlib import Path
import numpy as np
from alignment import AlignmentManifest, fit_calibration, _interpolate, _check_band
from data_contract import IQRecord, output_eligibility
from dpd_common import validate_iq
from ilc_storage import load_record


@dataclass(frozen=True)
class RawAcquisition:
    record: IQRecord
    time_origin_samples: int

    def __post_init__(self):
        if not isinstance(self.record, IQRecord):
            raise ValueError('Raw acquisition IQRecord required')
        # Snapshot external storage immediately; also checked again by the engine.
        object.__setattr__(self, 'record', replace(self.record))
        if isinstance(self.time_origin_samples, (bool, np.bool_)) or not isinstance(self.time_origin_samples, (int, np.integer)):
            raise ValueError('Explicit integer time origin on TX sample clock required')
        object.__setattr__(self, 'time_origin_samples', int(self.time_origin_samples))

    @classmethod
    def from_file(cls, metadata_path, *, time_origin_samples):
        """Existing little-endian IQ bin + explicit IQRecord JSON; no guessed I/O."""
        return cls(load_record(metadata_path), time_origin_samples)


@dataclass(frozen=True)
class CorrectedObservation:
    target: IQRecord
    drive: IQRecord
    observed: IQRecord
    interval: tuple[int, int]
    audit: dict


@dataclass(frozen=True)
class FrozenObservationAdapter:
    plan: AlignmentManifest
    expected_sha256: str | None = None

    def __post_init__(self):
        if not isinstance(self.plan, AlignmentManifest):
            raise ValueError('Frozen calibration/train AlignmentManifest required')
        if self.expected_sha256 is not None and self.expected_sha256 != self.plan_sha256:
            raise ValueError('Frozen plan hash mismatch')

    @property
    def plan_sha256(self):
        return hashlib.sha256(json.dumps(asdict(self.plan),sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()

    def apply(self, target, drive, acquisition, *, required_interval=None):
        """Raw TX target/drive + RawAcquisition -> CorrectedObservation, no fit.

        IQ is complex(N,), clocks Hz; acquisition origin and returned interval
        are ORIGINAL TX sample coordinates, not seconds or cropped-array rows.
        Frozen plan converts receiver units/plane to reference units/plane.
        65-tap context is excluded, never padded. required_interval forbids
        shrinking first-observation support. audit preserves the exact mask.
        원 raw/plan을 수정하거나 test-error 기반 gain/delay를 재추정하지 않음.
        """
        if not isinstance(acquisition, RawAcquisition):
            raise ValueError('Typed RawAcquisition with explicit origin required')
        raw=acquisition.record
        p=self.plan
        for record in (target,drive,raw):
            validate_iq(record.iq)
            if record.sample_rate_hz != p.sample_rate_hz:
                raise ValueError('Calibration/acquisition sample rate mismatch; no resampling')
            if (record.alignment_basis!='none' or record.alignment_rule_id!='identity-v1'
                    or record.delay_samples!=0 or record.phase_rad!=0 or record.applied_gain!=1):
                raise ValueError('Raw uncorrected acquisition/target/drive required; no double plan')
            if record.target_linear_gain!=p.target_linear_gain:
                raise ValueError('Target linear gain mismatch')
            if record.ilc_trajectory_id!=target.ilc_trajectory_id:
                raise ValueError('Acquisition trajectory mismatch')
        if output_eligibility(raw,drive)['status']!='eligible_not_scored':
            raise ValueError('Raw capture/drive ID or context mismatch')
        for record,units,plane in ((target,p.reference_units,p.reference_plane),
                                   (drive,p.reference_units,p.reference_plane),
                                   (raw,p.observation_units,p.observation_plane)):
            if record.units!=units or record.reference_plane!=plane:
                raise ValueError('Calibration units/reference plane mismatch')
        fractional=p.version=='fixed-fractional-complex-v2'
        radius=32 if fractional else 0
        center=p.integer_lag_samples if fractional else p.lag_samples
        offset=center-acquisition.time_origin_samples
        a=max(target.valid_start,drive.valid_start,raw.valid_start-offset+radius)
        b=min(target.valid_stop,drive.valid_stop,raw.valid_stop-offset-radius)
        available=(int(a),int(b))
        if required_interval is not None:
            aa,bb=required_interval
            if a>aa or b<bb:
                raise ValueError('Capture support shrank below fixed convergence/selection support')
            a,b=aa,bb
        if b-a<p.min_samples:
            raise ValueError('Insufficient real common FIR support')
        left,right=int(a+offset-radius),int(b+offset+radius)
        if fractional:
            energy=float(np.vdot(raw.iq[left:right],raw.iq[left:right]).real)
            # Zero drive/output is valid for initial ILC error, not calibration fitting.
            if energy>0:
                _check_band(raw.iq[left:right],p.fractional_bandwidth)
            iq=_interpolate(raw.iq,a,b,p.lag_samples-acquisition.time_origin_samples)*p.correction
        else:
            iq=raw.iq[left:right]*p.correction
        common=dict(valid_start=0,valid_stop=b-a,alignment_rule_id=p.rule_id,alignment_basis=p.basis)
        prefix=f'{raw.record_id}-aligned'
        x=replace(target,iq=target.iq[a:b],record_id=prefix+'-target',**common)
        u=replace(drive,iq=drive.iq[a:b],record_id=prefix+'-drive',**common)
        y=replace(raw,iq=iq,record_id=prefix+'-output',corresponding_drive_id=u.record_id,
            units=p.reference_units,reference_plane=p.reference_plane,delay_samples=p.lag_samples,
            applied_gain=abs(p.correction),phase_rad=float(np.angle(p.correction)),**common)
        audit=dict(plan_sha256=self.plan_sha256,manifest=asdict(p),raw_acquisition_id=raw.record_id,
            raw_drive_id=drive.record_id,raw_target_id=target.record_id,
            raw_time_origin_samples=acquisition.time_origin_samples,time_origin_unit='TX samples',
            reference_interval=[a,b],available_reference_interval=list(available),
            observation_FIR_interval=[left,right],reference_indices=list(range(a,b)),
            common_valid_mask=dict(representation='contiguous-half-open',interval=[a,b],padding=False,circular=False),
            excluded_reference=[[0,a],[b,len(target.iq)]],
            excluded_reason='outside real TX/drive/RX-valid intersection or finite FIR support',
            update_policy='scatter only fixed common interval; retain previous drive everywhere else',
            convergence_policy='fixed first-observation support; reject later shrink; no error-based re-fitting',
            delay_samples=p.lag_samples,forward_gain=[p.forward_gain.real,p.forward_gain.imag],
            units=p.reference_units,reference_plane=p.reference_plane)
        return CorrectedObservation(x,u,y,(a,b),audit)


def analytic_capture(drive, *, delay, gain, pa_gain, samples, origin, acquisition_id, nonlinear=0.):
    """Independent continuous finite-cardinal-sine PA and analytic RX delay.

    u(t)=sum over ACTUAL transmitted sample values u[k]*sinc(t-k), defined for
    real t. This is a declared continuous toy plant, not missing capture padding,
    periodic extension, FFT shift, circular roll, or the correction FIR. The PA
    applies pa_gain*u + nonlinear*|u|²*u BEFORE the RX path gain and delay.
    """
    t=origin+np.arange(samples)-delay
    continuous=np.sinc(t[:,None]-np.arange(len(drive.iq))[None,:]) @ drive.iq
    output=gain*(pa_gain*continuous+nonlinear*abs(continuous)**2*continuous)
    return replace(drive,record_id=acquisition_id,role='observed_pa_output',iq=output,
        valid_start=0,valid_stop=samples,corresponding_drive_id=drive.record_id,
        source_path='synthetic:independent-continuous-finite-sinc-PA/RX',source_format='analytic real-time samples')


def calibrate_path(template, *, delay, gain, basis='calibration'):
    """Mock independent PA-bypass calibration; real users load their frozen plan.

    Actual independent pilot samples are fitted by existing calibration API.
    template supplies clocks/units/planes only; target IQ and PA gain are unused.
    """
    n=max(768,len(template.iq))
    rng=np.random.default_rng(413)
    f=rng.uniform(-.26,.26,23)
    c=np.exp(1j*rng.uniform(-np.pi,np.pi,len(f)))/np.sqrt(len(f))
    def signal(t):return np.exp(2j*np.pi*np.outer(t,f)) @ c
    x=replace(template,record_id='path-calibration-reference',role='target',iq=signal(np.arange(n)),
        waveform_id='independent-calibration',capture_group_id='independent-calibration',
        valid_start=0,valid_stop=n,ilc_trajectory_id=None,source_path='independent PA-bypass analytic pilot')
    y=replace(x,record_id='path-calibration-acquisition',role='observed_pa_output',
        iq=gain*signal(np.arange(n)-delay),corresponding_drive_id='independent-calibration-drive')
    bound=int(math.ceil(abs(delay)))+2
    return fit_calibration(x,y,manifest_id='PA-bypass-fixed-path',basis=basis,pilot=(96,n-96),
        allowed_lags=(-bound,bound),min_samples=64,min_abs_gain=1e-8,min_correlation=.999,
        ambiguity_tolerance=1e-10,fractional_bandwidth=.30)
