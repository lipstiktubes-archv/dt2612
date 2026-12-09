"""Default SG/SA mocks and shared validated waveform/power request contracts.

Explicit production session adapters live in rf_sessions/hardware_sessions;
this module never opens equipment. Actual RMS convention/calibration must be
supplied for session requests, not inferred from mocks. No IQ scaling occurs.
"""
from copy import deepcopy
from dataclasses import dataclass, fields, replace, asdict
from pathlib import Path
from contextlib import contextmanager
import argparse
import hashlib
import json
import math
import threading
import numpy as np
from data_contract import IQRecord
from dpd_common import ExperimentConfig, DigitalLimits, check_limits, BinFormat
from waveform_io import Waveform, write_bin, read_bin
from metrics import aclr
from power_monitor import PowerMonitor, demo_monitor, finite, text
from protection import ProtectionGate


class DisabledRealTransport:
    def __init__(self, *args, **kwargs):
        raise NotImplementedError('All real SG/SA/power sessions disabled; official model commands unverified')


def _record(record, *, session=False):
    provenance = ('measured', 'unevaluated') if session else ('mock',)
    if not isinstance(record, IQRecord) or record.role != 'drive' or record.provenance not in provenance:
        raise ValueError('Explicit drive IQRecord with correct transport provenance required')
    if record.units != 'digital_envelope':
        raise ValueError('DigitalLimits require explicit digital_envelope units, not RF volts/watts')
    if (record.valid_start != 0 or record.valid_stop != record.iq.size or
        record.alignment_rule_id != 'identity-v1' or record.alignment_basis != 'none' or
        record.normalization_history or record.applied_gain != 1 or record.delay_samples != 0 or record.phase_rad != 0):
        raise ValueError('Only full raw identity-v1 mock drives; no scaling/alignment')
    return replace(record, iq=record.iq.copy())


def waveform_hash(record):
    metadata = {f.name: getattr(record, f.name) for f in fields(record) if f.name != 'iq'}
    raw = json.dumps(metadata, sort_keys=True, allow_nan=False).encode()
    return hashlib.sha256(raw + record.iq.dtype.str.encode() + record.iq.tobytes()).hexdigest()


@dataclass(frozen=True)
class SessionExperimentConfig:
    tx_samples: int
    tx_sample_rate_hz: float
    acquisition_samples: int
    acquisition_sample_rate_hz: float
    transport: str = 'session'
    synthetic: bool = False

    def __post_init__(self):
        from dpd_common import integer, positive
        integer(self.tx_samples, 'tx_samples'); integer(self.acquisition_samples, 'acquisition_samples')
        positive(self.tx_sample_rate_hz, 'tx_sample_rate_hz')
        positive(self.acquisition_sample_rate_hz, 'acquisition_sample_rate_hz')
        if self.transport != 'session' or self.synthetic is not False:
            raise ValueError('Explicit non-synthetic session config required')


@dataclass(frozen=True)
class SGRequest:
    config: ExperimentConfig
    digital_limits: DigitalLimits
    frequency_hz: float
    sg_rms_dbm: float
    level_convention: str
    convention_evidence: str
    path_gain_db: float
    uncertainty_db: float
    calibration_evidence: str
    pa_reference_plane: str
    max_sg_rms_dbm: float
    max_sg_peak_dbm: float
    max_pa_rms_dbm: float
    max_pa_peak_dbm: float
    level_tolerance_db: float
    rate_tolerance_hz: float


def power_budget(drive, request):
    """Worst-case PA input RMS/peak dBm; digital IQ is never transformed.

    SG level means *average power of this exact waveform* at SG RF reference
    plane in the explicit mock convention. Positive path_gain increases power.
    uncertainty_db is an additive worst-case combined level/path power bound.
    PAPR=20log10(peak/rms); PA_rms=SG_rms+path_gain+uncertainty,
    PA_peak=PA_rms+PAPR. dBm refers to power (1mW reference), not volts.
    """
    if not isinstance(request, SGRequest) or type(request.config) not in (ExperimentConfig, SessionExperimentConfig):
        raise ValueError('Explicit SGRequest/ExperimentConfig required')
    r = deepcopy(request)
    c = r.config
    d = _record(drive, session=type(c) is SessionExperimentConfig)
    if type(c) is ExperimentConfig and (c.transport != 'mock' or not c.synthetic):
        raise ValueError('Only synthetic mock config executable')
    if d.iq.size != c.tx_samples or d.sample_rate_hz != c.tx_sample_rate_hz:
        raise ValueError('Drive samples/rate must match explicit TX configuration')
    if r.level_convention != 'waveform_average_power_dbm':
        raise ValueError('Verified mock waveform-average RMS power convention required')
    for k in ('convention_evidence', 'calibration_evidence', 'pa_reference_plane'):
        text(getattr(r, k), k)
    for k in ('frequency_hz', 'sg_rms_dbm', 'path_gain_db', 'uncertainty_db',
              'max_sg_rms_dbm', 'max_sg_peak_dbm', 'max_pa_rms_dbm', 'max_pa_peak_dbm',
              'level_tolerance_db', 'rate_tolerance_hz'):
        finite(getattr(r, k), k)
    if r.frequency_hz <= 0 or min(r.uncertainty_db, r.level_tolerance_db, r.rate_tolerance_hz) < 0:
        raise ValueError('Positive frequency/nonnegative uncertainty and tolerances required')
    if r.max_pa_rms_dbm > r.max_pa_peak_dbm or r.max_sg_rms_dbm > r.max_sg_peak_dbm:
        raise ValueError('RMS limit cannot exceed peak envelope power limit')
    stats = check_limits(d.iq, r.digital_limits)
    if stats['papr_db'] is None:
        raise ValueError('Zero waveform has undefined PAPR/average-power level mapping')
    rms = r.sg_rms_dbm + r.path_gain_db + r.uncertainty_db
    peak = rms + stats['papr_db']
    sg_peak = r.sg_rms_dbm + stats['papr_db']
    sg_rms_worst = r.sg_rms_dbm + r.uncertainty_db
    sg_peak_worst = sg_peak + r.uncertainty_db
    if not all(math.isfinite(v) for v in (rms, peak, sg_peak, sg_rms_worst, sg_peak_worst)):
        raise ValueError('Power budget numeric overflow')
    if (sg_rms_worst > r.max_sg_rms_dbm or sg_peak_worst > r.max_sg_peak_dbm or
        rms > r.max_pa_rms_dbm or peak > r.max_pa_peak_dbm):
        raise ValueError('Transmission blocked: SG/PA worst-case power limit exceeded')
    return dict(**stats, sg_rms_dbm=r.sg_rms_dbm, path_gain_db=r.path_gain_db,
        uncertainty_db=r.uncertainty_db, sg_peak_envelope_dbm=sg_peak,
        sg_rms_worst_dbm=sg_rms_worst, sg_peak_worst_dbm=sg_peak_worst,
        pa_rms_worst_dbm=rms, pa_peak_worst_dbm=peak,
        pa_reference_plane=r.pa_reference_plane, convention=r.level_convention,
        convention_evidence=r.convention_evidence, calibration_evidence=r.calibration_evidence,
        level_tolerance_db=r.level_tolerance_db, rate_tolerance_hz=r.rate_tolerance_hz,
        digital_limits=asdict(r.digital_limits), max_sg_rms_dbm=r.max_sg_rms_dbm,
        max_sg_peak_dbm=r.max_sg_peak_dbm,
        max_pa_rms_dbm=r.max_pa_rms_dbm, max_pa_peak_dbm=r.max_pa_peak_dbm,
        peak_definition='complex-envelope peak power, NOT instantaneous RF voltage peak',
        actual_SMW_convention_verified=False, scaling_applied=False)


class _MockSession:
    def __init__(self, address, session_id, model):
        if not isinstance(address, str) or not address.startswith('mock://'):
            raise ValueError('Only mock:// identity locations allowed; no sessions opened')
        text(session_id, 'session_id')
        self._entry = threading.Lock()
        self._identity = dict(address=address, session_id=session_id, model=model)
        self._settings = None
        self._faults = {}
        self._events = []

    @contextmanager
    def _exclusive(self):
        if not self._entry.acquire(blocking=False):
            raise RuntimeError('Concurrent/reentrant session entry forbidden')
        try:
            yield
        finally:
            self._entry.release()

    @property
    def trace(self):
        with self._exclusive():
            return deepcopy(self._events)

    def simulate_readback(self, **fields):
        """Mock fault injection only; never alters canonical requested state."""
        with self._exclusive():
            self._faults.update(deepcopy(fields))

    def _readback(self):
        self._events.append(dict(event='readback'))
        if self._faults.get('communication_error'):
            raise ValueError('Mock readback communication failure')
        result = deepcopy(self._settings)
        if result is not None:
            result.update(deepcopy(self._faults))
        return result

    def readback(self):
        with self._exclusive():
            # Plain snapshot query does not insert an event into control trace.
            result = deepcopy(self._settings)
            if result is not None:
                result.update(deepcopy(self._faults))
            return result


class MockSG(_MockSession):
    def __init__(self, address, session_id):
        super().__init__(address, session_id, 'R&S SMW-200A')
        self.__request = None
        self.__drive = None
        self.__monitor = None
        self.__ready = False
        self.__tx_count = 0
        self.__configure_count = 0
        self.__last = None

    @property
    def tx_count(self):
        return self.__tx_count

    @property
    def configure_count(self):
        return self.__configure_count

    def _expected(self):
        r = self.__request
        return dict(**self._identity, frequency_hz=r.frequency_hz,
            level_dbm=r.sg_rms_dbm, sample_rate_hz=r.config.tx_sample_rate_hz,
            samples=r.config.tx_samples, waveform_sha256=waveform_hash(self.__drive))

    def __verify(self):
        rb, expected = self._readback(), self._expected()
        if rb is None or set(rb) != set(expected):
            raise ValueError('Settings readback fields mismatch')
        r = self.__request
        for key in expected:
            if key in ('level_dbm', 'sample_rate_hz'):
                tol = r.level_tolerance_db if key == 'level_dbm' else r.rate_tolerance_hz
                if abs(finite(rb[key], key) - expected[key]) > tol:
                    raise ValueError(f'{key} readback mismatch')
            elif rb[key] != expected[key]:
                raise ValueError(f'{key} identity/waveform/settings mismatch')
        # Readback tolerance is NOT additional permission above operating limits.
        audit = power_budget(self.__drive, replace(r, sg_rms_dbm=rb['level_dbm']))
        audit.update(requested_sg_rms_dbm=r.sg_rms_dbm, readback=rb,
                     waveform_sha256=waveform_hash(self.__drive))
        return audit

    def _setup(self, drive, request, monitor, now):
        with self._exclusive():
            self.__ready = False
            self.__last = None
            self._events.append(dict(event='request'))
            d, r = _record(drive), deepcopy(request)
            power_budget(d, r)  # before mock settings have any effect
            if type(monitor) not in (PowerMonitor, ProtectionGate):
                raise ValueError('Concrete PowerMonitor required, no callback gate')
            with monitor._permit(now=now):
                self.__request, self.__drive, self.__monitor = r, d, monitor
                self._settings = self._expected()
                self.__configure_count += 1
                self._events.append(dict(event='configure'))
                audit = self.__verify()
                self.__ready = True
                self._events.append(dict(event='ready'))
                return deepcopy(audit)

    def transmit(self, drive, *, now):
        """Commit one mock TX of the exact setup drive; never emits physical RF.

        drive is full complex IQ(N,) digital_envelope; now is mock monotonic s.
        Re-polls the shared power gate and checks identity/settings/waveform hash
        and worst-case dBm limits. Returns receipt/count/audit, no IQ scaling.
        실패는 arming을 무효화하며 다음 송신에 명시 setup이 다시 필요합니다.
        """
        with self._exclusive():
            if not self.__ready:
                raise ValueError('SG not setup/readback verified')
            try:
                # Power gate remains held until trigger count is committed. No
                # untrusted callback/clock is called between check and commit.
                with self.__monitor._permit(now=now) as gate_snapshot:
                    self._events.append(dict(event='pretx'))
                    d = _record(drive)
                    if waveform_hash(d) != waveform_hash(self.__drive):
                        raise ValueError('Waveform or metadata changed after setup')
                    audit = self.__verify()
                    self.__last = _record(self.__drive)
                    if type(self.__monitor) is ProtectionGate:
                        self.__monitor.validate_commit()
                    self.__tx_count += 1
                    self._events.append(dict(event='mock_tx'))
                    return dict(mode='mock_not_RF', tx_count=self.__tx_count,
                                audit=deepcopy(audit), power_gate=gate_snapshot)
            except BaseException:
                # Abort invalidates this arming; fresh explicit setup is needed.
                self.__ready = False
                raise

    def acquisition_drive(self):
        with self._exclusive():
            if self.__last is None:
                raise ValueError('No mock transmission to acquire')
            return _record(self.__last)


def setup_sg(sg, drive, request, *, monitor, now):
    """Validate/configure/read back MockSG; return power/settings audit dict.

    IQRecord drive(N,) has digital-envelope units and explicit Hz clock.
    SGRequest levels/limits are dBm, path terms dB, now monotonic seconds.
    Concrete PowerMonitor/ProtectionGate required; no missing-limit defaults,
    calibration fitting, amplitude normalization, real connection or RF enable.
    """
    if type(sg) is not MockSG:
        raise ValueError('Only concrete MockSG supported; real transport disabled')
    return sg._setup(drive, request, monitor, now)


@dataclass(frozen=True)
class SARequest:
    samples: int
    sample_rate_hz: float
    center_hz: float
    observed_band_hz: tuple[float, float]
    main_band_hz: tuple[float, float]
    left_band_hz: tuple[float, float]
    right_band_hz: tuple[float, float]
    nfft: int
    window: str

    def validate(self):
        from dpd_common import integer, positive
        integer(self.samples, 'samples'); integer(self.nfft, 'nfft')
        positive(self.sample_rate_hz, 'sample_rate_hz'); finite(self.center_hz, 'center_hz')
        if self.nfft < self.samples or self.window not in ('rectangular', 'hann_periodic'):
            raise ValueError('Explicit valid nfft/window required')
        for k in ('observed_band_hz', 'main_band_hz', 'left_band_hz', 'right_band_hz'):
            band = getattr(self, k)
            if not isinstance(band, tuple) or len(band) != 2 or finite(band[0], k) >= finite(band[1], k):
                raise ValueError('Explicit half-open band tuple required')
        low, high = self.observed_band_hz
        if low < self.center_hz-self.sample_rate_hz/2 or high > self.center_hz+self.sample_rate_hz/2:
            raise ValueError('Mock observation coverage exceeds Nyquist interval')
        if self.left_band_hz[1] > self.main_band_hz[0] or self.main_band_hz[1] > self.right_band_hz[0]:
            raise ValueError('Left/main/right bands must be ordered/nonoverlapping')


class MockSA(_MockSession):
    def __init__(self, address, session_id):
        super().__init__(address, session_id, 'FSW')
        self.__request = None
        self.__capture_count = 0

    def _setup(self, request):
        with self._exclusive():
            self.__request = None
            if not isinstance(request, SARequest):
                raise ValueError('Explicit SARequest required')
            request.validate()
            self._events.append(dict(event='configure'))
            self._settings = dict(**self._identity, **asdict(request))
            if self._readback() != self._settings:
                raise ValueError('SA setup readback mismatch')
            self.__request = deepcopy(request)
            return deepcopy(self._settings)

    def acquire(self, sg, path, *, fmt):
        """New SG echo -> exclusive raw BIN, readback and observed record/audit.

        Requires prior successful mock TX and matching explicit SA count/Hz.
        fmt declares component dtype/endian/layout; returned IQ is exactly the
        decoded dump (float32 selection quantizes). Units remain digital, plane
        mock_echo_not_RF: 실측 FSW/PA/ILC teacher가 아닙니다. Existing path fails.
        """
        with self._exclusive():
            if self.__request is None or self._readback() != self._settings:
                raise ValueError('SA not setup or readback mismatch')
            if type(sg) is not MockSG:
                raise ValueError('Only mock SG echo acquisition supported')
            d = sg.acquisition_drive()
            r = self.__request
            if d.iq.size != r.samples or d.sample_rate_hz != r.sample_rate_hz:
                raise ValueError('Echo requires matching length/rate; no resampling/padding')
            w = Waveform(d.iq, d.sample_rate_hz)
            dump = write_bin(w, path, fmt=fmt)
            back = read_bin(path, fmt=fmt, expected_samples=r.samples, sample_rate_hz=r.sample_rate_hz)
            expected_iq = (d.iq.real.astype(fmt.numpy_dtype).astype(np.float64) +
                           1j*d.iq.imag.astype(fmt.numpy_dtype).astype(np.float64))
            if not np.array_equal(back.iq, expected_iq):
                raise ValueError('Actual BIN dump readback differs from explicit-format echo')
            # An explicitly selected float32 format quantizes the measured echo;
            # record/metrics represent the actual dump bytes, never hidden raw IQ.
            self.__capture_count += 1
            observed = replace(d, record_id=f'{d.record_id}:mock-capture-{self.__capture_count}',
                role='observed_pa_output', iq=back.iq, corresponding_drive_id=d.record_id,
                source_path=str(Path(path).resolve()), source_format='bin',
                reference_plane='mock_echo_not_RF', trigger_or_time=f'mock:{self.__capture_count}')
            result = aclr(observed, d, valid_interval=(0,r.samples), nfft=r.nfft, window=r.window,
                center_hz=r.center_hz, observed_band_hz=r.observed_band_hz,
                main_band_hz=r.main_band_hz, left_band_hz=r.left_band_hz, right_band_hz=r.right_band_hz)
            self._events.append(dict(event='mock_acquire_dump_readback'))
            return dict(mode='mock_echo_not_FSW_measurement', record=observed, drive=d,
                dump=dict(**dump, readback_verified=True, corresponding_drive_id=d.record_id,
                          drive_waveform_sha256=waveform_hash(d)), aclr=result,
                settings_readback=deepcopy(self._settings))


def setup_sa(sa, request):
    """Independent SA setup: no SG or power polling side effect."""
    if type(sa) is not MockSA:
        raise ValueError('Only concrete MockSA supported; real transport disabled')
    return sa._setup(request)


def main():
    parser = argparse.ArgumentParser(description='Mock contracts only; never opens real sessions')
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=False)
    d = IQRecord('demo-drive','drive',np.array([1,0,1j,0],complex),'mock','wave','capture','op',
        4000.,'digital_envelope','SG-digital',0,4,'identity-v1','none',0.,0.,1.,1.,(),
        'synthetic://four','memory','mock:0')
    req = SGRequest(ExperimentConfig(4,4000.,4,4000.,7),DigitalLimits(1.,1.),1e9,-20.,
        'waveform_average_power_dbm','FICTIONAL mock convention',10.,1.,
        'FICTIONAL calibration, NOT actual SMW/PA','PA-input',-10.,-5.,-5.,0.,.01,0.)
    monitor = demo_monitor(now=0.)
    sg = MockSG('mock://sg','mock-smw-session')
    setup = setup_sg(sg,d,req,monitor=monitor,now=0.)
    tx = sg.transmit(d,now=0.)
    sa = MockSA('mock://sa','mock-fsw-session')
    setup_sa(sa,SARequest(4,4000.,0.,(-2000.,2000.),(-500.,500.),(-1500.,-500.),(500.,1500.),4,'rectangular'))
    capture = sa.acquire(sg,out/'capture.bin',fmt=BinFormat('float64','big','QI'))
    blocked = []
    for sensor in ('E3632A-25V','E3632A-20V'):
        m = demo_monitor(now=0.)
        s = MockSG('mock://trip-sg','mock-trip-session')
        setup_sg(s,d,req,monitor=m,now=0.)
        m.transport.simulate_reading(sensor,current=3.)
        try:
            s.transmit(d,now=.1)
            raise AssertionError('Trip did not block mock TX')
        except ValueError as exc:
            blocked.append(dict(sensor=sensor,error=str(exc),tx_count=s.tx_count,
                                state=m.snapshot,control_trace=m.control_trace))
    failure_monitor = demo_monitor(now=0.)
    failure_monitor.transport.simulate_off_failure('readback')
    failure_monitor.transport.simulate_reading('E3632A-25V',current=3.)
    failure_monitor.poll(now=.1)
    failure_monitor.poll(now=.1)
    failed_off = dict(state=failure_monitor.snapshot,control_trace=failure_monitor.control_trace)
    reset_monitor = demo_monitor(now=0.)
    reset_monitor.transport.simulate_reading('E3632A-20V',current=3.)
    reset_monitor.poll(now=.1)
    reset_monitor.poll(now=.1)
    reset_monitor.transport.simulate_reading('E3632A-20V',current=.2)
    reset_state = reset_monitor.manual_reset(operator='mock-human',reason='fictional manual inspection',now=.1)
    unknown_monitor = demo_monitor(now=0.)
    unknown_monitor.transport.simulate_reading('E3631A-Driver',current_units='mA')
    unknown_state = unknown_monitor.poll(now=.1)
    result = dict(mode='MOCK_ONLY_NOT_HARDWARE_PROTECTION',setup=setup,tx=tx,
        sg_trace=sg.trace,sa_trace=sa.trace,policy=asdict(monitor.policy),
        dump=capture['dump'],aclr=capture['aclr'],
        dump_readback_iq=[[float(v.real),float(v.imag)] for v in capture['record'].iq],
        blocked_trips=blocked,off_readback_failure=failed_off,manual_reset=reset_state,
        unknown_sensor=dict(state=unknown_state,control_trace=unknown_monitor.control_trace),
        real_transports='disabled',actual_models_thresholds_addresses='unconfirmed')
    with (out/'verification.json').open('x') as stream:
        json.dump(result,stream,indent=2,allow_nan=False)
    print(json.dumps(result,indent=2,allow_nan=False))


if __name__ == '__main__':
    main()
