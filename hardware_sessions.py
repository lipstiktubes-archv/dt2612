"""Restricted production session adapters. Import/construction never opens equipment.

Command evidence: existing dpd-site1/site2.py:119-121,340-349,386-396;
psu_panel.py:2624-2632,2670-2682. No voltage/current setters or ON exposed.
The actuator is literal N6705C CH3, using the existing restricted SCPI surface.
Exact identity/resource and finite caller-owned VISA timeout are mandatory.
"""
from copy import deepcopy
from dataclasses import dataclass
import math
import threading
import time
from power_monitor import finite, text



def decode_definite_block(raw, *, expected_bytes):
    """Reject indefinite, truncated, oversized, extra-byte and ambiguous blocks."""
    if type(raw) is not bytes or len(raw) < 3 or raw[:1] != b'#' or raw[1:2] not in b'123456789':
        raise ValueError('IEEE definite-length binblock required')
    digits = int(raw[1:2])
    size_field = raw[2:2+digits]
    if len(size_field) != digits or not size_field.isdigit():
        raise ValueError('Invalid binblock length field')
    size = int(size_field)
    if size != expected_bytes:
        raise ValueError('Binblock payload size differs from explicit format/count')
    start = 2 + digits
    payload = raw[start:start+size]
    if len(payload) != size or raw[start+size:] not in (b'', b'\n', b'\r\n'):
        raise ValueError('Truncated binblock or extra response bytes')
    return payload


@dataclass(frozen=True)
class SessionBinding:
    address: str
    identity: str
    model: str
    session: object
    io_timeout_s: float

    def validate(self, allowed):
        text(self.address, 'resource address'); text(self.identity, 'exact *IDN? identity')
        parts = self.identity.split(',')
        if len(parts) != 4 or parts[1] != self.model or self.model not in allowed:
            raise ValueError('Exact supported model and four-field identity required')
        if parts[0] not in ('HEWLETT-PACKARD', 'Agilent Technologies', 'Keysight Technologies', 'Rohde&Schwarz'):
            raise ValueError('Manufacturer not allowlisted')
        if (self.model in ('SMW200A', 'FSW-43')) != (parts[0] == 'Rohde&Schwarz'):
            raise ValueError('Manufacturer/model family mismatch')
        if not parts[2].strip() or not parts[3].strip() or 'DEMO' in self.identity.upper():
            raise ValueError('Real serial/firmware identity required, no demo')
        if self.address.startswith(('mock:', 'synthetic:')) or finite(self.io_timeout_s, 'I/O timeout') <= 0:
            raise ValueError('Explicit real resource and bounded session I/O required')
        if getattr(self.session, 'resource_name', None) != self.address:
            raise ValueError('Session resource does not match configured address')
        # VISA timeout is milliseconds. Never silently change caller's session.
        actual = getattr(self.session, 'timeout', None)
        if not isinstance(actual, (float, int)) or not math.isfinite(actual) or not 0 < actual <= self.io_timeout_s * 1000:
            raise ValueError('Session must already have finite configured VISA timeout')


@dataclass(frozen=True)
class OperationApproval:
    operator: str
    reference: str
    scope: str
    configuration_evidence: str
    calibration_evidence: str

    def validate(self, scope):
        for name in ('operator', 'reference', 'configuration_evidence', 'calibration_evidence'):
            text(getattr(self, name), name)
        if self.scope != scope:
            raise ValueError('Approval scope mismatch; no generic command authorization')


class RestrictedSession:
    """Private fixed command surface, exact identity checked before effects."""
    def __init__(self, binding, queries, writes=()):
        binding.validate({'E3631A', 'E3632A', 'N6705C', 'SMW200A', 'FSW-43'})
        if binding.model in ('E3631A', 'E3632A', 'N6705C'):
            suffixes = {'E3631A':(' P6V',' P25V',' N25V'), 'E3632A':('',),
                        'N6705C':(' (@1)',' (@3)')}[binding.model]
            allowed = {head + suffix for head in ('MEAS:CURR?','MEAS:VOLT?') for suffix in suffixes}
            controls = set()
            if binding.model == 'N6705C':
                allowed |= {'OUTP? (@1)', 'OUTP? (@3)'}
                controls = {'OUTP OFF,(@3)'}
            if set(queries) - allowed - {'*IDN?'} or set(writes) - controls:
                raise ValueError('Power session surface is read-only except designated CH3 OFF')
        self.binding = binding
        self._queries = frozenset(queries) | {'*IDN?'}
        self._writes = frozenset(writes)
        self._events = []

    @property
    def trace(self):
        return deepcopy(self._events)

    def query(self, command):
        if command not in self._queries:
            raise ValueError('Query not on fixed adapter surface')
        self.binding.validate({self.binding.model})
        start = time.monotonic()
        event = dict(kind='query', command=command, started=start)
        try:
            response = self.binding.session.query(command)
            if not isinstance(response, str):
                raise ValueError('Text response required')
            event['response'] = response
            return response.strip()
        except Exception as exc:
            event['error'] = str(exc)
            raise OSError(f'Session query failed: {command}: {exc}') from exc
        finally:
            event['elapsed_s'] = time.monotonic() - start
            self._events.append(event)

    def identity(self):
        if self.query('*IDN?') != self.binding.identity:
            raise ValueError('Exact model/serial/firmware identity mismatch')

    def query_block(self, command, *, expected_bytes):
        if command not in self._queries:
            raise ValueError('Binary query not on fixed adapter surface')
        self.binding.validate({self.binding.model})
        started = time.monotonic()
        event = dict(kind='query_block', command=command, started=started)
        try:
            self.binding.session.write(command)
            raw = self.binding.session.read_raw()
            payload = decode_definite_block(raw, expected_bytes=expected_bytes)
            event.update(response_bytes=len(raw), payload_bytes=len(payload))
            return payload
        except Exception as exc:
            event['error'] = str(exc)
            raise ValueError(f'Invalid binary acquisition: {exc}') from exc
        finally:
            event['elapsed_s'] = time.monotonic() - started
            self._events.append(event)

    def write_block(self, command, payload):
        if command not in self._writes or type(payload) is not bytes:
            raise ValueError('Binary write not on fixed adapter surface')
        self.binding.validate({self.binding.model})
        digits = str(len(payload)).encode('ascii')
        raw = command.encode('ascii') + b'#' + str(len(digits)).encode('ascii') + digits + payload + b'\n'
        start = time.monotonic()
        event = dict(kind='write_block', command=command, payload_bytes=len(payload), started=start)
        try:
            if self.binding.session.write_raw(raw) != len(raw):
                raise OSError('Incomplete waveform binary write')
        except Exception as exc:
            event['error'] = str(exc)
            raise OSError(f'Binary write failed: {exc}') from exc
        finally:
            event['elapsed_s'] = time.monotonic() - start
            self._events.append(event)

    def write(self, command):
        if command not in self._writes:
            raise ValueError('Write not on fixed adapter surface')
        self.binding.validate({self.binding.model})
        event = dict(kind='write', command=command, started=time.monotonic())
        try:
            self.binding.session.write(command)
        except Exception as exc:
            event['error'] = str(exc)
            raise OSError(f'Session write failed: {command}: {exc}') from exc
        finally:
            event['elapsed_s'] = time.monotonic() - event['started']
            self._events.append(event)


class SessionPowerTransport:
    """Existing explicitly supplied VISA-like sessions, read-only plus CH3 OFF.

    Never constructs a resource manager, connects, initializes supply settings,
    changes range/voltage/current, enables outputs or automatically recovers.
    Caller owns session lifecycle. OFF is bound to one PowerMonitor token.
    """
    def __init__(self, policy, bindings, *, approval,
                 e3631_outputs, clock=time.monotonic):
        policy.validate()
        if policy.transport != 'session':
            raise ValueError('Explicit session policy required')
        if type(approval) is not OperationApproval:
            raise ValueError('Scoped operation approval required')
        approval.validate('power-monitor-and-designated-CH3-OFF')

        if set(e3631_outputs) != {'E3631A-Driver', 'E3631A-Peaking'} or any(
                v not in ('P6V', 'P25V', 'N25V') for v in e3631_outputs.values()):
            raise ValueError('Explicit monitored E3631A terminals required')
        devices = {d.config_id: d for d in policy.devices}
        if set(bindings) != set(devices):
            raise ValueError('All five exact session bindings required')
        self.__ports = {}
        for key, device in devices.items():
            binding = bindings[key]
            if type(binding) is not SessionBinding:
                raise ValueError('Explicit SessionBinding required')
            binding.validate({'E3631A', 'E3632A', 'N6705C'})
            if (binding.address, binding.identity, binding.model) != (device.address, device.identity, device.model_label):
                raise ValueError('Policy/session identity/address/model mismatch')
            if binding.io_timeout_s * 24 > policy.response_budget_s:
                raise ValueError('Response budget must cover worst-case 24 serial I/O timeouts')
            if key == 'N6705C':
                queries = [head + suffix for head in ('MEAS:CURR?', 'MEAS:VOLT?')
                           for suffix in (' (@1)', ' (@3)')]
                self.__ports[key] = RestrictedSession(binding,
                    queries + ['OUTP? (@1)', 'OUTP? (@3)'], ['OUTP OFF,(@3)'])
                continue
            if device.model_label == 'E3631A':
                suffixes = [' ' + e3631_outputs[key]]
            else:
                suffixes = ['']
            queries = [head + suffix for suffix in suffixes for head in ('MEAS:CURR?', 'MEAS:VOLT?')]
            self.__ports[key] = RestrictedSession(binding, queries)
        self.__policy = deepcopy(policy)
        self.__clock = clock
        self.__outputs = dict(e3631_outputs)
        self.__lock = threading.Lock()
        self.__authorization = None
        self.__approval = approval

    @property
    def policy(self):
        return deepcopy(self.__policy)

    def monotonic_now(self):
        return finite(self.__clock(), 'session monotonic time')

    @property
    def trace(self):
        with self.__lock:
            return sorted((dict(device_id=k, **event) for k, port in self.__ports.items()
                           for event in port.trace), key=lambda event: event['started'])

    def _bind_control(self, authorization):
        with self.__lock:
            if self.__authorization is not None:
                raise ValueError('Transport already bound')
            self.__authorization = authorization

    def read_all(self):
        with self.__lock:
            result = {}
            for key, port in self.__ports.items():
                sensors = [(key + ':CH1', ' (@1)'), (key + ':CH3', ' (@3)')] if key == 'N6705C' else [
                    (key, ' ' + self.__outputs[key] if key in self.__outputs else '')]
                for sensor, suffix in sensors:
                    start = finite(self.__clock(), 'sample start')
                    reading = dict(identity=port.binding.identity, current=None, voltage=None,
                                   current_units='A', voltage_units='V', timestamp=start, error=None)
                    try:
                        port.identity()
                        reading['current'] = finite(float(port.query('MEAS:CURR?' + suffix)), 'current')
                        reading['voltage'] = finite(float(port.query('MEAS:VOLT?' + suffix)), 'voltage')
                    except Exception as exc:
                        reading['error'] = str(exc)
                    reading['response_s'] = finite(self.__clock(), 'sample completion') - start
                    result[sensor] = reading
            return result

    def output_state(self, channel):
        if channel not in ('CH1', 'CH3'):
            raise ValueError('Only CH1/CH3 readback permitted')
        with self.__lock:
            return self.__output_state(channel)

    def __output_state(self, channel):
        port = self.__ports['N6705C']
        port.identity()
        response = port.query('OUTP? (@' + channel[-1] + ')')
        if response not in ('0', '1'):
            raise ValueError('Explicit binary N6705C output readback required')
        return response == '1'

    def _off_ch3(self, *, expected_identity, now, authorization=None):
        with self.__lock:
            if authorization is None or authorization is not self.__authorization:
                raise ValueError('OFF needs bound monitor authorization')
            port = self.__ports['N6705C']
            if expected_identity != port.binding.identity:
                raise ValueError('OFF target identity mismatch')
            port.identity()
            port.write('OUTP OFF,(@3)')
            return self.__output_state('CH3') is False
