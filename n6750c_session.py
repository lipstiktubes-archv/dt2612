"""Literal N6750C CH3 contract, NOT an implementation of its wire protocol.

No N6705C SCPI is reused here. A separately verified model-specific backend
must supply these bounded semantic operations and evidence. No backend,
commands, evidence, connections or production-ready defaults are provided.
"""
from abc import ABC, abstractmethod
from copy import deepcopy
from dataclasses import dataclass
import time
from power_monitor import finite, text


@dataclass(frozen=True)
class N6750CProtocolEvidence:
    model: str
    identity: str
    address: str
    primary_source: str
    validation_record: str
    io_timeout_s: float

    def validate(self, binding):
        if (self.model, self.identity, self.address) != ('N6750C', binding.identity, binding.address):
            raise ValueError('N6750C protocol evidence must bind exact model/identity/resource')
        text(self.primary_source, 'N6750C primary protocol source')
        text(self.validation_record, 'model-specific protocol validation record')
        if finite(self.io_timeout_s, 'verified I/O bound') != binding.io_timeout_s:
            raise ValueError('Protocol verification must bind configured I/O timeout')


class N6750CBoundedSession(ABC):
    """External verified backend interface, with no arbitrary query/write API.

    resource_name and timeout (VISA milliseconds) must match SessionBinding.
    Evidence is an explicit integration input, not a claim that arbitrary
    caller-supplied text proves a manufacturer protocol. Concrete backend and
    primary-source verification remain required before physical operation.
    """
    @property
    @abstractmethod
    def protocol_evidence(self):
        pass

    @abstractmethod
    def read_identity(self):
        pass

    @abstractmethod
    def read_current_a(self, channel):
        pass

    @abstractmethod
    def read_voltage_v(self, channel):
        pass

    @abstractmethod
    def read_output_enabled(self, channel):
        pass

    @abstractmethod
    def off_ch3(self):
        pass


class N6750CContractPort:
    """Checks exact identity/bounds and exposes only CH1/CH3 reads + CH3 OFF."""
    def __init__(self, binding):
        binding.validate({'N6750C'})
        if not isinstance(binding.session, N6750CBoundedSession):
            raise ValueError('N6750C requires verified bounded semantic session; no built-in SCPI protocol')
        evidence = binding.session.protocol_evidence
        if type(evidence) is not N6750CProtocolEvidence:
            raise ValueError('Explicit N6750C protocol evidence required')
        evidence.validate(binding)
        self.binding = binding
        self.__evidence = evidence
        self.__trace = []

    @property
    def trace(self):
        return deepcopy(self.__trace)

    def __call(self, operation, channel=None):
        self.binding.validate({'N6750C'})
        evidence = self.binding.session.protocol_evidence
        if evidence != self.__evidence:
            raise ValueError('N6750C protocol verification changed during operation')
        evidence.validate(self.binding)
        if operation not in ('read_identity', 'read_current_a', 'read_voltage_v', 'read_output_enabled', 'off_ch3'):
            raise ValueError('Operation not on N6750C bounded surface')
        if channel is not None and channel not in (1, 3):
            raise ValueError('Only designated CH1/CH3 reads allowed')
        started = time.monotonic()
        event = dict(kind='bounded_contract', operation=operation, channel=channel, started=started)
        try:
            method = getattr(self.binding.session, operation)
            result = method() if channel is None else method(channel)
            event['response'] = result
            if time.monotonic() - started > self.binding.io_timeout_s:
                raise TimeoutError('N6750C bounded operation exceeded verified timeout')
            return result
        except Exception as exc:
            event['error'] = str(exc)
            raise OSError(f'N6750C {operation} failed: {exc}') from exc
        finally:
            event['elapsed_s'] = time.monotonic() - started
            self.__trace.append(event)

    def identity(self):
        if self.__call('read_identity') != self.binding.identity:
            raise ValueError('Exact N6750C model/serial/firmware identity mismatch')

    def read_current_a(self, channel):
        return finite(self.__call('read_current_a', channel), 'N6750C current A')

    def read_voltage_v(self, channel):
        return finite(self.__call('read_voltage_v', channel), 'N6750C voltage V')

    def output_state(self, channel):
        self.identity()
        state = self.__call('read_output_enabled', channel)
        if type(state) is not bool:
            raise ValueError('Explicit boolean N6750C output readback required')
        return state

    def off_ch3(self):
        self.identity()
        self.__call('off_ch3')
        return self.output_state(3) is False
