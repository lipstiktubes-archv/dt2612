"""Shared polling/iteration/TX interlock; software supervision, not hardware protection."""
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
import threading
import time
from power_monitor import PowerMonitor, finite, text


@dataclass(frozen=True)
class GateDecision:
    allowed: bool
    reason: str
    status: str
    latched: bool
    off_verified: bool
    off_error: str | None


class ProtectionGate:
    def __init__(self, monitor, clock=time.monotonic):
        if type(monitor) is not PowerMonitor:
            raise ValueError('Concrete PowerMonitor required')
        self.monitor = monitor
        self.clock = clock
        self._lock = threading.Lock()
        self._owner = None
        self._halt = threading.Event()
        self._wake = threading.Event()
        self._thread = None
        self._armed = False
        self._reason = None
        self._audit = []
        self._closed = False
        self._approval = None
        self._pending_reason = None

    @contextmanager
    def _exclusive(self):
        ident = threading.get_ident()
        if self._owner == ident:
            if self._pending_reason is None:
                self._pending_reason = 'Reentrant protection entry forbidden'
            self._halt.set()
            raise RuntimeError('Reentrant protection entry forbidden')
        with self._lock:
            self._owner = ident
            try:
                yield
            finally:
                self._owner = None

    def _now(self, now):
        return finite(self.clock() if now is None else now, 'monotonic time')

    def _latch(self, reason, now):
        if self._reason is None:
            self._reason = str(reason)
        self._halt.set()
        self._armed = False
        self.monitor.stop(self._reason, now=now)

    def _poll(self, now):
        started = time.monotonic()
        try:
            state = self.monitor.poll(now=now)
            if state['status'] != 'CLEAR' or state['latched']:
                if self._armed or state['latched']:
                    self._latch(state['reason'], now)
            if self._halt.is_set() and self._reason is None:
                self._latch(self._pending_reason or 'Stop requested', now)
        except Exception as exc:
            self._latch(f'Polling failure: {exc}', now)
            state = self.monitor.snapshot
        elapsed = time.monotonic() - started
        if elapsed > self.monitor.policy.response_budget_s:
            self._latch('Polling response budget exceeded', now)
        self._audit.append(dict(time=now, started_monotonic=started, elapsed_s=elapsed,
            scheduled_interval_s=self.monitor.policy.poll_interval_s,
            response_budget_s=self.monitor.policy.response_budget_s,
            budget_exceeded=elapsed > self.monitor.policy.response_budget_s,
            state=deepcopy(state)))
        return self._snapshot()

    def _snapshot(self):
        return dict(**self.monitor.snapshot, armed=self._armed,
                    gate_reason=self._reason, stopped=self._halt.is_set(),
                    closed=self._closed, approval=deepcopy(self._approval))

    @property
    def snapshot(self):
        with self._exclusive():
            return self._snapshot()

    @property
    def audit(self):
        with self._exclusive():
            return deepcopy(self._audit)

    def arm(self, *, operator, approval_reference, now=None):
        """Explicit operator/reference + fresh CLEAR poll -> armed snapshot.

        now is monotonic seconds (None uses caller clock). Polling may exercise
        the policy's authorized overcurrent CH3 OFF/readback, never ON. Arm is
        not automatic reset, connection or RF enable; stopped gates refuse.
        실장비에서는 사용자 운전승인·session policy 검증을 먼저 완료해야 함.
        """
        text(operator, 'operator'); text(approval_reference, 'operation approval reference')
        with self._exclusive():
            if self._closed or self._halt.is_set() or self._reason is not None:
                raise ValueError('Closed/stopped/latched gate needs explicit manual reset')
            now = self._now(now)
            state = self._poll(now)
            if state['status'] != 'CLEAR' or state['latched']:
                raise ValueError(f"Protection arm refused: {state['reason']}")
            if self._halt.is_set():
                raise ValueError('Stop requested during arm')
            self._approval = dict(operator=operator, reference=approval_reference, time=now)
            self._armed = True
            return self._snapshot()

    def poll(self, *, now=None):
        with self._exclusive():
            return self._poll(self._now(now))

    def validate_commit(self):
        """Called under _permit immediately before SG effect, after all I/O callbacks."""
        if self._owner != threading.get_ident():
            raise RuntimeError('Commit check requires held protection permit')
        if not self._armed or self._halt.is_set() or self._reason is not None or self._closed:
            raise ValueError(f'ProtectionGate blocked: {self._reason or "not armed/stopped"}')

    @contextmanager
    def _permit(self, *, now=None):
        with self._exclusive():
            self._poll(self._now(now))
            self.validate_commit()
            yield self._snapshot()

    def require_clear(self, *, now=None):
        with self._permit(now=now) as state:
            return state

    def check(self, *, stage, drive_id, acquisition_id=None):
        """Immutable public ILC boundary decision, sharing the SG/poll latch.

        IDs only, no mutable IQ enters. Returns GateDecision, not permission to
        skip the SG's final permit. A fresh poll uses seconds/A policy limits;
        UNKNOWN/stale/stop/unconfirmed OFF fails closed before learning/TX.
        """
        if stage not in ('pre_transmit', 'post_measurement', 'pre_update'):
            raise ValueError('Unknown protection boundary')
        text(drive_id, 'drive_id')
        if acquisition_id is not None:
            text(acquisition_id, 'acquisition_id')
        try:
            with self._permit() as state:
                return GateDecision(True, 'CLEAR', state['status'], state['latched'],
                                    state['off_verified'], state['off_error'])
        except (ValueError, RuntimeError) as exc:
            state = self.snapshot
            return GateDecision(False, str(state['gate_reason'] or state['reason'] or exc),
                                state['status'], state['latched'],
                                state['off_verified'], state['off_error'])

    def stop(self, reason, *, now=None):
        text(reason, 'stop reason')
        # Visible to a currently held TX permit before waiting on its lock.
        if self._pending_reason is None:
            self._pending_reason = reason
        self._halt.set()
        self._wake.set()
        with self._exclusive():
            self._latch(reason, self._now(now))
            return self._snapshot()

    def manual_reset(self, *, operator, reason, now=None):
        with self._exclusive():
            if self._thread is not None and self._thread.is_alive():
                raise ValueError('Stop polling thread before manual reset')
            if self._closed:
                raise ValueError('Closed gate cannot reset')
            self.monitor.manual_reset(operator=operator, reason=reason, now=self._now(now))
            self._reason = None
            self._halt.clear()
            self._wake.clear()
            self._armed = False  # reset never enables TX or switches any supply ON
            self._approval = None
            self._pending_reason = None
            return self._snapshot()

    def start(self):
        with self._exclusive():
            if self._closed or self._halt.is_set():
                raise ValueError('Stopped/closed gate cannot start')
            if self._thread is not None and self._thread.is_alive():
                raise ValueError('Polling already running')
            self._wake.clear()
            self._thread = threading.Thread(target=self._run, name='power-poll-guard', daemon=True)
            self._thread.start()
        return self

    def _run(self):
        try:
            while not self._wake.is_set():
                due = time.monotonic() + self.monitor.policy.poll_interval_s
                self.poll()
                if self._halt.is_set():
                    break
                self._wake.wait(max(0., due - time.monotonic()))
        except Exception as exc:
            self.stop(f'Polling thread failure: {exc}')

    def stop_polling(self, reason='Polling stopped', *, timeout=2., now=None):
        self.stop(reason, now=now)
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout)
            if thread.is_alive():
                raise TimeoutError('Polling I/O has not stopped; TX remains blocked')

    def close(self, *, timeout=2., now=None):
        self.stop_polling('Protection closed', timeout=timeout, now=now)
        with self._exclusive():
            self._closed = True

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.close()
