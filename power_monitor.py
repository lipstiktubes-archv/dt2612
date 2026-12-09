"""Stateful mock/default and opt-in session power supervision.

The only automatic action is designated CH3 OFF after a valid E3632A current
trip. UNKNOWN alone never authorizes control. The designated actuator is literal
N6705C CH3; physical identity verification is separate. This is software supervision,
not a hardware protection guarantee; session SCPI lives in hardware_sessions.
"""
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
import math
import threading
import time


def finite(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f'{name} must be finite')
    return float(value)


def text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'Explicit {name} required')
    return value


@dataclass(frozen=True)
class Device:
    config_id: str
    model_label: str
    identity: str
    address: str
    role: str


@dataclass(frozen=True)
class Threshold:
    device_id: str
    current: float
    units: str
    comparator: str


@dataclass(frozen=True)
class PowerPolicy:
    devices: tuple[Device, ...]
    thresholds: tuple[Threshold, ...]
    max_age_s: float
    poll_interval_s: float
    response_budget_s: float
    sensor_failure_policy: str
    model_confirmation: str
    transport: str = 'mock'

    def validate(self):
        if self.transport not in ('mock', 'session'):
            raise ValueError('Explicit mock or session transport required')
        expected = {'E3631A-Driver': 'E3631A', 'E3631A-Peaking': 'E3631A',
                    'E3632A-25V': 'E3632A', 'E3632A-20V': 'E3632A', 'N6705C': 'N6705C'}

        if (not isinstance(self.devices, tuple) or len(self.devices) != 5 or
            not all(isinstance(d, Device) for d in self.devices)):
            raise ValueError('All five explicit device configurations required')
        if {d.config_id: d.model_label for d in self.devices} != expected:
            raise ValueError('Device IDs/model labels must preserve original configuration')
        for d in self.devices:
            for k in ('identity', 'address', 'role'):
                text(getattr(d, k), k)
            if self.transport == 'mock' and (not d.address.startswith('mock://') or not d.identity.startswith('mock:')):
                raise ValueError('Only explicit mock identity/address is executable')
            if self.transport == 'session' and (d.address.startswith('mock://') or d.identity.startswith('mock:')):
                raise ValueError('Real session requires exact non-mock identity/address')
            if self.transport == 'session' and (len(d.identity.split(',')) != 4 or d.identity.split(',')[1] != d.model_label):
                raise ValueError('Session identity must match the literal configured model')
        if len({d.identity for d in self.devices}) != 5 or len({d.address for d in self.devices}) != 5:
            raise ValueError('Distinct device identities and addresses required')
        if (not isinstance(self.thresholds, tuple) or len(self.thresholds) != 2 or
            not all(isinstance(t, Threshold) for t in self.thresholds) or
            {t.device_id for t in self.thresholds} != {'E3632A-25V', 'E3632A-20V'}):
            raise ValueError('Explicit thresholds for both E3632A supplies required')
        for t in self.thresholds:
            if finite(t.current, 'threshold') <= 0 or t.units != 'A' or t.comparator not in ('>', '>='):
                raise ValueError('Explicit positive ampere current threshold and comparator required')
        for name in ('max_age_s', 'poll_interval_s', 'response_budget_s'):
            if finite(getattr(self, name), name) <= 0:
                raise ValueError(f'Positive {name} required')
        if self.poll_interval_s > self.max_age_s:
            raise ValueError('Poll interval must not exceed sample freshness')
        if self.sensor_failure_policy != 'UNKNOWN_block_SG_no_new_control':
            raise ValueError('Only UNKNOWN/block SG/no new automatic action policy implemented')
        text(self.model_confirmation, 'configured model/protocol evidence')


class MockPowerTransport:
    """In-memory readings and CH3 OFF only. No ON/voltage/current set APIs."""
    def __init__(self, policy):
        if not isinstance(policy, PowerPolicy):
            raise ValueError('PowerPolicy required')
        policy.validate()
        if policy.transport != 'mock':
            raise ValueError('Mock transport cannot impersonate production sensors')
        self.__policy = deepcopy(policy)
        self.__lock = threading.Lock()
        self.__readings = {}
        self.__off_failure = None
        self.__authorization = None
        self.__ch3 = True
        self.__trace = []
        identities = {d.config_id: d.identity for d in policy.devices}
        for sensor in ('E3631A-Driver', 'E3631A-Peaking', 'E3632A-25V', 'E3632A-20V', 'N6705C:CH1', 'N6705C:CH3'):
            self.__readings[sensor] = dict(identity=identities[sensor.split(':')[0]],
                current=.2, current_units='A', voltage=5., voltage_units='V', timestamp=0., error=None)

    @property
    def policy(self):
        return deepcopy(self.__policy)

    @property
    def trace(self):
        with self.__lock:
            return deepcopy(self.__trace)

    def simulate_reading(self, sensor, **fields):
        """Fault fixture injection, NOT a supply setting command."""
        with self.__lock:
            if sensor not in self.__readings or set(fields) - set(self.__readings[sensor]):
                raise ValueError('Unknown sensor/reading field')
            self.__readings[sensor].update(deepcopy(fields))

    def simulate_off_failure(self, failure):
        if failure not in ('write', 'readback', 'identity', None):
            raise ValueError('Unknown mock OFF failure')
        with self.__lock:
            self.__off_failure = failure

    def read_all(self):
        with self.__lock:
            return deepcopy(self.__readings)

    def output_state(self, channel):
        if channel not in ('CH1', 'CH3'):
            raise ValueError('Only configured CH1/CH3 have mock readback')
        with self.__lock:
            if channel == 'CH1':
                return True
            if self.__off_failure == 'readback':
                raise OSError('Mock OFF confirmation failure')
            return self.__ch3

    def _bind_control(self, authorization):
        with self.__lock:
            if self.__authorization is not None:
                raise ValueError('Transport already bound to one control gate')
            self.__authorization = authorization

    def _off_ch3(self, *, expected_identity, now, authorization=None):
        with self.__lock:
            if authorization is None or authorization is not self.__authorization:
                raise ValueError('OFF requires the internally bound monitor gate')
            actual = self.__readings['N6705C:CH3']['identity']
            if actual != expected_identity or self.__off_failure == 'identity':
                raise ValueError('N6705C identity mismatch before OFF')
            self.__trace.append(dict(device_id='N6705C', channel='CH3', action='OFF', time=now))
            if self.__off_failure == 'write':
                raise OSError('Mock OFF write failed')
            self.__ch3 = False
        return self.output_state('CH3') is False


class PowerMonitor:
    def __init__(self, transport, policy):
        from hardware_sessions import SessionPowerTransport
        if type(transport) not in (MockPowerTransport, SessionPowerTransport) or not isinstance(policy, PowerPolicy):
            raise ValueError('Concrete restricted transport and complete PowerPolicy required')
        policy.validate()
        if transport.policy != policy:
            raise ValueError('Transport identity/policy mismatch')
        self.__transport = transport
        self.__policy = deepcopy(policy)
        self.__authorization = object()
        transport._bind_control(self.__authorization)
        self._entry = threading.Lock()
        self.__last_now = None
        self.__state = dict(status='UNKNOWN', reason='Not polled', latched=False,
            readings={}, trip_time=None, off_attempts=0, off_verified=False, off_error=None,
            poll_count=0, history=[])

    @property
    def transport(self):
        return self.__transport

    @property
    def policy(self):
        return deepcopy(self.__policy)

    @property
    def snapshot(self):
        with self._exclusive():
            return self.__snapshot()

    def __snapshot(self):
        return deepcopy(self.__state)

    @property
    def control_trace(self):
        return self.__transport.trace

    @contextmanager
    def _exclusive(self):
        if not self._entry.acquire(blocking=False):
            raise RuntimeError('Concurrent/reentrant monitor entry forbidden')
        try:
            yield
        finally:
            self._entry.release()

    def __time(self, now):
        try:
            now = finite(now, 'monotonic now')
            if now < 0 or (self.__last_now is not None and now < self.__last_now):
                raise ValueError('Mock monotonic time cannot move backwards')
        except ValueError:
            if not self.__state['latched']:
                self.__state.update(status='UNKNOWN', reason='Invalid mock monotonic time')
            raise
        self.__last_now = now
        return now

    def __read(self, now):
        errors, trips = [], []
        try:
            readings = deepcopy(self.__transport.read_all())
        except (OSError, ValueError, TimeoutError) as exc:
            return {}, [f'Power communication failure: {exc}'], []
        if self.__policy.transport == 'session':
            now = self.__transport.monotonic_now()
        expected = {'E3631A-Driver', 'E3631A-Peaking', 'E3632A-25V', 'E3632A-20V',
                    'N6705C:CH1', 'N6705C:CH3'}
        if not isinstance(readings, dict):
            return {}, ['Invalid sensor collection'], []
        if set(readings) != expected:
            errors.append('Missing/unexpected configured sensors')
        identities = {d.config_id: d.identity for d in self.__policy.devices}
        thresholds = {t.device_id: t for t in self.__policy.thresholds}
        for sensor, r in readings.items():
            try:
                if r['identity'] != identities[sensor.split(':')[0]] or r['error'] is not None:
                    raise ValueError('identity/communication failure')
                if r['current_units'] != 'A' or r['voltage_units'] != 'V':
                    raise ValueError('Unexpected sensor units')
                current = finite(r['current'], 'current')
                finite(r['voltage'], 'voltage')
                age = now - finite(r['timestamp'], 'timestamp')
                if age < 0 or age > self.__policy.max_age_s:
                    raise ValueError('Stale/future sensor timestamp')
                if sensor in thresholds:
                    t = thresholds[sensor]
                    if (current > t.current if t.comparator == '>' else current >= t.current):
                        trips.append(f'{sensor} current {current} A {t.comparator} {t.current} A')
            except (ValueError, KeyError, TypeError) as exc:
                errors.append(f'{sensor}: {exc}')
        return readings, errors, trips

    def __poll(self, now):
        now = self.__time(now)
        started = time.monotonic()
        s = self.__state
        s['poll_count'] += 1
        readings, errors, trips = self.__read(now)
        s['readings'] = readings
        s['sensor_errors'] = errors
        if s['latched']:
            return self.__snapshot()
        if trips:
            detected_at = self.__transport.monotonic_now() if self.__policy.transport == 'session' else now
            s.update(status='TRIPPED', latched=True, reason='; '.join(trips), trip_time=detected_at,
                     off_attempts=1, off_attempt_time=detected_at, off_verified=False, off_error=None)
            # Known valid E3632A overcurrent is the sole authority, even when an
            # unrelated sensor is UNKNOWN. Identity still gates the CH3 command.
            identity = next(d.identity for d in self.__policy.devices if d.config_id == 'N6705C')
            try:
                s['off_verified'] = self.__transport._off_ch3(expected_identity=identity, now=now,
                    authorization=self.__authorization)
                if not s['off_verified']:
                    raise ValueError('CH3 OFF not confirmed')
                s['off_confirm_time'] = (self.__transport.monotonic_now()
                    if self.__policy.transport == 'session' else now)
            except (ValueError, OSError) as exc:
                s['off_error'] = str(exc)
        elif errors:
            s.update(status='UNKNOWN', reason='; '.join(errors))
        else:
            s.update(status='CLEAR', reason=None)
        s['response_elapsed_s'] = time.monotonic() - started
        s['response_budget_s'] = self.__policy.response_budget_s
        s['response_budget_exceeded'] = s['response_elapsed_s'] > self.__policy.response_budget_s
        if s['response_budget_exceeded'] and not s['latched']:
            s.update(status='UNKNOWN', reason='Polling response budget exceeded')
        return self.__snapshot()

    def poll(self, *, now):
        """Query all sensors; only valid current trips can authorize CH3 OFF."""
        with self._exclusive():
            return self.__poll(now)

    def require_clear(self, *, now):
        with self._permit(now=now) as snapshot:
            return snapshot

    def query(self):
        """Side-effect-free sensor snapshot; does not evaluate or actuate OFF."""
        return self.__transport.read_all()

    @contextmanager
    def _permit(self, *, now):
        """Internal transaction gate shared with SG through trigger commit.

        No user callback is executed under this gate. Concurrent/reentrant entry
        is rejected, not silently allowed by an RLock. A new process/new object
        does NOT recover a previous latch automatically.
        """
        with self._exclusive():
            self.__poll(now)
            if self.__state['latched'] or self.__state['status'] != 'CLEAR':
                raise ValueError(f"PowerGate blocked: {self.__state['reason']}")
            yield self.__snapshot()

    def stop(self, reason, *, now):
        with self._exclusive():
            now = self.__time(now)
            text(reason, 'stop reason')
            if not self.__state['latched']:
                self.__state.update(status='TRIPPED', latched=True, reason=reason, trip_time=now)
            # Interruption is a software gate only, never a new power action.
            return self.__snapshot()

    def manual_reset(self, *, operator, reason, now):
        with self._exclusive():
            text(operator, 'operator'); text(reason, 'reset reason')
            now = self.__time(now)
            s = self.__state
            readings, errors, trips = self.__read(now)
            if not s['latched'] or errors or trips:
                raise ValueError('Manual reset needs existing latch and fresh healthy sensors')
            if s['off_attempts'] and (not s['off_verified'] or self.__transport.output_state('CH3') is not False):
                raise ValueError('Unverified OFF requires separate investigation; reset refused')
            old = {k: deepcopy(v) for k, v in s.items() if k != 'history'}
            old.update(reset_operator=operator, reset_reason=reason, reset_time=now)
            s['history'].append(old)
            s.update(status='CLEAR', reason=None, latched=False, readings=readings,
                     trip_time=None, off_attempts=0, off_verified=False, off_error=None,
                     off_attempt_time=None, off_confirm_time=None, sensor_errors=[])
            return self.__snapshot()


def demo_monitor(*, now):
    """FICTIONAL thresholds, identities and timing; not actual operating limits."""
    labels = [('E3631A-Driver', 'E3631A', 'Driver Amp'),
              ('E3631A-Peaking', 'E3631A', 'Peaking Amp'),
              ('E3632A-25V', 'E3632A', '25V part of user 45V supply'),
              ('E3632A-20V', 'E3632A', '20V part of user 45V supply'),
              ('N6705C', 'N6705C', 'CH1 Carrier Amp; CH3 external drive Amp')]
    devices = tuple(Device(k, model, 'mock:' + k, 'mock://' + k, role) for k, model, role in labels)
    policy = PowerPolicy(devices, tuple(Threshold(k, 2., 'A', '>') for k in ('E3632A-25V', 'E3632A-20V')),
                         1., .1, .2, 'UNKNOWN_block_SG_no_new_control',
                         'MOCK ONLY; designated N6705C CH3; physical identity/firmware not verified')
    transport = MockPowerTransport(policy)
    for sensor in transport.read_all():
        transport.simulate_reading(sensor, timestamp=finite(now, 'now'))
    return PowerMonitor(transport, policy)
