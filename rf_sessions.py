"""Opt-in fixed-surface SMW200A/FSW session paths; never open a resource.

SCPI evidence: dpd-site1/instruments.py SMW.load_wave/FSW.capture and
pa_bench_monitor.py:499-515. Firmware-specific format/convention must be
explicitly evidenced, not inferred from the fake sessions used in tests.
"""
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import hashlib
import threading
import time
import numpy as np
from hardware_sessions import SessionBinding, OperationApproval, RestrictedSession
from instruments import (SessionExperimentConfig, SGRequest, SARequest,
                         power_budget, waveform_hash, _record)
from power_monitor import text, finite
from protection import ProtectionGate
from waveform_io import read_wv, write_bin, read_bin, Waveform
from dpd_common import BinFormat


def _gate(gate):
    if type(gate) is not ProtectionGate or gate.monitor.policy.transport != 'session':
        raise ValueError('Real RF requires shared production power ProtectionGate')


def _approved(binding, approval, scope, models):
    if type(binding) is not SessionBinding or type(approval) is not OperationApproval:
        raise ValueError('Explicit session binding and scoped approval required')
    binding.validate(models)
    approval.validate(scope)


def _block(gate, reason, now):
    if type(gate) is ProtectionGate:
        try:
            gate.stop(reason, now=now)
        except Exception:
            # stop marks its event before touching the clock/lock. Even an
            # invalid clock cannot re-enable TX; preserve the original error.
            pass


class SessionSG:
    """Configure while RF OFF, read back, gate each explicit RF-enable.

    This is continuous RF enable, NOT a sample-synchronous single trigger.
    A software gate prevents future enables; CH3 OFF is the only power action.
    No claim that Python polling can guarantee RF/hardware shutdown latency.
    """
    def __init__(self, binding, *, approval):
        _approved(binding, approval, 'SG-configure-and-transmit', {'SMW200A'})
        self.__binding = binding
        self.__approval = approval
        self.__lock = threading.Lock()
        self.__port = None
        self.__ready = False
        self.__drive = None
        self.__request = None
        self.__gate = None
        self.__path = None
        self.__tx_count = 0
        self.__last = None
        self.__epoch = 0

    @property
    def tx_count(self):
        return self.__tx_count

    @property
    def capture_epoch(self):
        return self.__epoch

    @property
    def trace(self):
        return [] if self.__port is None else self.__port.trace

    def setup(self, drive, request, *, gate, wv_path, expected_wv_sha256, now=None):
        """Explicit approved session upload/configure while RF is confirmed OFF.

        drive digital_envelope IQ(N,) must EXACTLY equal decoded WV, including
        quantization; request gives Hz/dBm/dB limits and calibration evidence.
        Caller-owned armed production gate/session/identity are mandatory.
        Returns audit/readback; writes instrument waveform/settings, no RF ON.
        원 WV hash/한도/교정을 검사하며 session 연결/arm은 대신 하지 않습니다.
        """
        if not self.__lock.acquire(blocking=False):
            raise RuntimeError('Concurrent/reentrant SG entry')
        try:
            self.__ready = False
            self.__last = None
            self.__epoch += 1
            _gate(gate)
            if type(request) is not SGRequest or type(request.config) is not SessionExperimentConfig:
                raise ValueError('Explicit real SGRequest/SessionExperimentConfig required')
            d = _record(drive, session=True)
            r = deepcopy(request)
            audit = power_budget(d, r)
            # Nothing fictional fills missing levels/calibration. User's approval
            # must identify the SAME convention/path calibration, not just True.
            if self.__approval.calibration_evidence != r.calibration_evidence:
                raise ValueError('SG approval must bind exact request calibration evidence')
            if not isinstance(expected_wv_sha256, str) or len(expected_wv_sha256) != 64 or any(
                    c not in '0123456789abcdef' for c in expected_wv_sha256):
                raise ValueError('Exact lowercase WV SHA256 required')
            wave = read_wv(wv_path, expected_sha256=expected_wv_sha256)
            raw = Path(wv_path).read_bytes()
            if hashlib.sha256(raw).hexdigest() != expected_wv_sha256:
                raise ValueError('Waveform file changed while loading')
            if wave.sample_rate_hz != d.sample_rate_hz or not np.array_equal(wave.iq, d.iq):
                raise ValueError('Drive must equal exact decoded WV samples; no hidden quantization/scaling')
            self.__path = '/var/user/dpd_' + expected_wv_sha256 + '.wv'
            upload = "MMEM:DATA '" + self.__path + "',"
            writes = [upload, 'SOUR1:FREQ ' + format(r.frequency_hz, '.17g'),
                'SOUR1:POW ' + format(r.sg_rms_dbm, '.17g'),
                "SOUR1:BB:ARB:WAV:SEL '" + self.__path + "'",
                'SOUR1:BB:ARB:STAT ON', 'OUTP1 ON', 'OUTP1 OFF']
            queries = ['*OPC?', 'SYST:ERR?', 'SOUR1:FREQ?', 'SOUR1:POW?',
                'SOUR1:BB:ARB:WAV:SEL?', 'SOUR1:BB:ARB:STAT?',
                'SOUR1:BB:ARB:CLOC?', 'OUTP1:STAT?']
            self.__port = RestrictedSession(self.__binding, queries, writes)
            self.__request, self.__drive, self.__gate = r, d, gate
            gate.require_clear(now=now)
            self.__port.identity()
            if self.__port.query('OUTP1:STAT?') not in ('0', 'OFF'):
                raise ValueError('Explicit initial RF OFF required; setup refuses live RF')
            self.__port.write_block(upload, raw)
            self.__opc()
            for command in writes[1:5]:
                gate.require_clear(now=now)
                self.__port.write(command)
            self.__opc()
            readback = self.__verify()
            with gate._permit(now=now):
                gate.validate_commit()
                self.__ready = True
            return dict(audit=audit, readback=readback, waveform_sha256=waveform_hash(d),
                        wv_sha256=expected_wv_sha256, device_file_digest_readback=False,
                        transfer_bytes_verified=True, real_hardware_tested=False)
        except BaseException as exc:
            self.__ready = False
            _block(gate, f'SG setup aborted: {exc}', now)
            raise
        finally:
            self.__lock.release()

    def __opc(self):
        if self.__port.query('*OPC?') != '1' or self.__port.query('SYST:ERR?').split(',')[0] not in ('0', '+0'):
            raise ValueError('SG operation/error readback failed')

    def __verify(self):
        p, r = self.__port, self.__request
        p.identity()
        rb = dict(frequency_hz=finite(float(p.query('SOUR1:FREQ?')), 'SG frequency'),
            level_dbm=finite(float(p.query('SOUR1:POW?')), 'SG level'),
            sample_rate_hz=finite(float(p.query('SOUR1:BB:ARB:CLOC?')), 'ARB rate'),
            path=p.query('SOUR1:BB:ARB:WAV:SEL?').strip("'\""),
            arb=p.query('SOUR1:BB:ARB:STAT?'))
        if (rb['frequency_hz'] != r.frequency_hz or abs(rb['level_dbm']-r.sg_rms_dbm) > r.level_tolerance_db or
            abs(rb['sample_rate_hz']-r.config.tx_sample_rate_hz) > r.rate_tolerance_hz or
            rb['path'] != self.__path or rb['arb'] not in ('1', 'ON')):
            raise ValueError('SG settings/waveform readback mismatch')
        power_budget(self.__drive, replace(r, sg_rms_dbm=rb['level_dbm']))
        return rb

    def transmit(self, drive, *, now=None):
        """Explicit continuous physical RF enable, NOT sample-synchronous trigger.

        Exact setup drive hash, current settings/identity and final production
        gate permit must pass. Returns actual-enable count/readback. Errors
        latch; no retries/rearm. Caller must explicitly close to confirm RF OFF.
        """
        if not self.__lock.acquire(blocking=False):
            raise RuntimeError('Concurrent/reentrant SG entry')
        try:
            if not self.__ready:
                raise ValueError('SG not explicitly configured/readback ready')
            self.__epoch += 1
            self.__gate.require_clear(now=now)
            candidate = _record(drive, session=True)
            if waveform_hash(candidate) != waveform_hash(self.__drive):
                raise ValueError('Drive data or metadata changed after setup')
            # Slow RF settings queries do NOT hold the polling lock. A second
            # fresh permit below closes the check-to-enable race.
            rb = self.__verify()
            with self.__gate._permit(now=now):
                self.__gate.validate_commit()
                self.__port.write('OUTP1 ON')
                # Count the actual enable, even if subsequent readback fails.
                self.__tx_count += 1
                self.__last = _record(self.__drive, session=True)
            self.__opc()
            if self.__port.query('OUTP1:STAT?') not in ('1', 'ON'):
                raise ValueError('RF enable not confirmed')
            self.__gate.require_clear(now=now)
            return dict(mode='real_session_RF_enable', tx_count=self.__tx_count,
                readback=rb, waveform_sha256=waveform_hash(self.__drive))
        except BaseException as exc:
            self.__ready = False
            _block(self.__gate, f'SG transmission aborted: {exc}', now)
            raise
        finally:
            self.__lock.release()

    def acquisition_drive(self):
        if not self.__lock.acquire(blocking=False):
            raise RuntimeError('SG configuration/transmission in progress during acquisition')
        try:
            if self.__last is None or not self.__ready:
                raise ValueError('No current verified SG transmission')
            return _record(self.__last, session=True)
        finally:
            self.__lock.release()

    def close(self):
        if not self.__lock.acquire(blocking=False):
            raise RuntimeError('Concurrent/reentrant SG entry')
        try:
            self.__ready = False
            self.__last = None
            self.__epoch += 1
            if self.__port is not None:
                self.__port.identity()
                self.__port.write('OUTP1 OFF')
                if self.__port.query('OUTP1:STAT?') not in ('0', 'OFF'):
                    raise ValueError('RF OFF not confirmed')
        finally:
            self.__lock.release()


class SessionSA:
    """Raw IQ acquisition contract, no implicit alignment, scaling or metrics."""
    def __init__(self, binding, *, approval, fmt, format_evidence):
        # Exact model variants must be listed; 'FSW' prefix matching is forbidden.
        _approved(binding, approval, 'SA-raw-IQ-acquisition', {'FSW-43'})
        if type(fmt) is not BinFormat or fmt != BinFormat('float32', 'little', 'IQ'):
            raise ValueError('Only explicitly evidenced REAL32 little-endian IQP supported')
        text(format_evidence, 'firmware/byte-order/format evidence')
        if approval.configuration_evidence != format_evidence:
            raise ValueError('SA approval must bind exact binary format evidence')
        self.__binding = binding
        self.__fmt = fmt
        self.__evidence = format_evidence
        self.__port = None
        self.__request = None
        self.__gate = None
        self.__lock = threading.Lock()
        self.__captures = 0

    @property
    def trace(self):
        return [] if self.__port is None else self.__port.trace

    def setup(self, request, *, gate, now=None):
        if not self.__lock.acquire(blocking=False):
            raise RuntimeError('Concurrent/reentrant SA entry')
        try:
            self.__request = None
            _gate(gate)
            if type(request) is not SARequest:
                raise ValueError('Explicit SARequest required')
            request.validate()
            r = deepcopy(request)
            writes = ['TRAC:IQ:SRAT ' + format(r.sample_rate_hz, '.17g'),
                      'TRAC:IQ:RLEN ' + str(r.samples),
                      'FREQ:CENT ' + format(r.center_hz, '.17g'),
                      'INIT:IMM', 'FORM REAL,32', 'TRAC:IQ:DATA:FORM IQP']
            query = 'TRAC:IQ:DATA:MEM? 0,' + str(r.samples)
            self.__port = RestrictedSession(self.__binding,
                ['TRAC:IQ:SRAT?', 'TRAC:IQ:RLEN?', 'FREQ:CENT?', '*OPC?', 'SYST:ERR?', query], writes)
            self.__gate = gate
            gate.require_clear(now=now)
            self.__port.identity()
            for command in writes[:3]:
                self.__port.write(command)
            self.__request = r
            self.__verify()
            gate.require_clear(now=now)
            return dict(request=r, format_evidence=self.__evidence)
        except BaseException as exc:
            self.__request = None
            _block(gate, f'SA setup aborted: {exc}', now)
            raise
        finally:
            self.__lock.release()

    def __verify(self):
        p, r = self.__port, self.__request
        p.identity()
        if (float(p.query('TRAC:IQ:SRAT?')) != r.sample_rate_hz or
            float(p.query('TRAC:IQ:RLEN?')) != r.samples or
            float(p.query('FREQ:CENT?')) != r.center_hz):
            raise ValueError('SA rate/length/frequency readback mismatch')
        if p.query('SYST:ERR?').split(',')[0] not in ('0', '+0'):
            raise ValueError('SA device error')

    def acquire(self, sg, path, *, now=None):
        """Acquire real receiver-native complex IQ, dump exclusive BIN and read back.

        Approved SessionSG/current capture epoch + armed shared gate required.
        count/rate Hz are SARequest, format REAL32 little IQP was evidenced at
        construction. Returns record/dump/identities/timing; no calibration,
        alignment or PA metrics. 기준면 SA-input, units receiver_native_IQ이며
        이를 digital drive/teacher로 재표시하지 마세요. Existing path is refused.
        """
        if not self.__lock.acquire(blocking=False):
            raise RuntimeError('Concurrent/reentrant SA entry')
        try:
            if self.__request is None or type(sg) is not SessionSG:
                raise ValueError('Configured SA and actual SessionSG required')
            epoch = sg.capture_epoch
            drive = sg.acquisition_drive()
            started = time.monotonic()
            self.__gate.require_clear(now=now)
            self.__verify()
            p, r = self.__port, self.__request
            p.write('INIT:IMM')
            if p.query('*OPC?') != '1':
                raise ValueError('SA acquisition incomplete')
            p.write('FORM REAL,32'); p.write('TRAC:IQ:DATA:FORM IQP')
            if p.query('SYST:ERR?').split(',')[0] not in ('0', '+0'):
                raise ValueError('SA format rejected')
            # The independent power guard continues while the analyzer blocks.
            raw = p.query_block('TRAC:IQ:DATA:MEM? 0,' + str(r.samples), expected_bytes=r.samples*8)
            self.__gate.require_clear(now=now)
            if sg.capture_epoch != epoch:
                raise ValueError('SG changed during raw acquisition; correspondence is unknown')
            completed = time.monotonic()
            values = np.frombuffer(raw, self.__fmt.numpy_dtype).astype(np.float64)
            iq = values[::2] + 1j*values[1::2]
            if not np.all(np.isfinite(iq)):
                raise ValueError('SA non-finite raw IQ')
            dump = write_bin(Waveform(iq, r.sample_rate_hz), path, fmt=self.__fmt)
            back = read_bin(path, fmt=self.__fmt, expected_samples=r.samples, sample_rate_hz=r.sample_rate_hz)
            if not np.array_equal(iq, back.iq):
                raise ValueError('Raw dump readback mismatch')
            self.__captures += 1
            observed = replace(drive, record_id=drive.record_id + ':live-capture-' + str(self.__captures),
                role='observed_pa_output', provenance='measured', iq=back.iq,
                units='receiver_native_IQ', reference_plane='SA-input', sample_rate_hz=r.sample_rate_hz,
                valid_start=0, valid_stop=r.samples, corresponding_drive_id=drive.record_id,
                source_path=str(Path(path).resolve()), source_format='bin',
                trigger_or_time='session-capture-' + str(self.__captures))
            return dict(record=observed, drive=drive, dump=dump, raw_iq=True,
                binary_payload_sha256=hashlib.sha256(raw).hexdigest(),
                drive_waveform_sha256=waveform_hash(drive), format_evidence=self.__evidence,
                acquisition_started_monotonic=started, acquisition_completed_monotonic=completed,
                sg_capture_epoch=epoch, receiver_identity=self.__binding.identity,
                actual_hardware_tested=False, scaling_applied=False, alignment_applied=False)
        except BaseException as exc:
            _block(self.__gate, f'SA acquisition aborted: {exc}', now)
            raise
        finally:
            self.__lock.release()
