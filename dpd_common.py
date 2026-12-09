"""Mock-only common foundation. No equipment drivers or implicit scaling."""
from dataclasses import dataclass
from pathlib import Path
import math
import numpy as np


def positive(value, name):
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, (int, float, np.number)) or not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be finite and positive")


def integer(value, name, minimum=1):
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, (int, np.integer)) or value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}")


@dataclass(frozen=True)
class ExperimentConfig:
    tx_samples: int
    tx_sample_rate_hz: float
    acquisition_samples: int
    acquisition_sample_rate_hz: float
    seed: int
    transport: str = "mock"
    synthetic: bool = True

    def __post_init__(self):
        integer(self.tx_samples, "tx_samples")
        integer(self.acquisition_samples, "acquisition_samples")
        positive(self.tx_sample_rate_hz, "tx_sample_rate_hz")
        positive(self.acquisition_sample_rate_hz, "acquisition_sample_rate_hz")
        integer(self.seed, "seed", 0)
        if self.transport != "mock":
            raise ValueError("Only mock transport is implemented; real equipment is forbidden")
        if not isinstance(self.synthetic, bool):
            raise ValueError("synthetic must be boolean")


def validate_iq(iq):
    x = np.asarray(iq)
    if x.ndim != 1 or x.size == 0 or not np.iscomplexobj(x):
        raise ValueError("IQ must be a nonempty one-dimensional complex array")
    if not np.all(np.isfinite(x)):
        raise ValueError("IQ contains nonfinite values")
    return x


@dataclass(frozen=True)
class BinFormat:
    """Raw floating point components only; no headers, offsets or scale factors."""
    dtype: str
    endian: str
    interleave: str

    def __post_init__(self):
        if self.dtype not in ("float32", "float64"):
            raise ValueError("Only explicitly selected float32/float64 components are supported")
        if self.endian not in ("little", "big"):
            raise ValueError("endian must be little or big")
        if self.interleave not in ("IQ", "QI", "planar_IQ", "planar_QI"):
            raise ValueError("Specify IQ, QI, planar_IQ or planar_QI")

    @property
    def numpy_dtype(self):
        return np.dtype(("<" if self.endian == "little" else ">") + ("f4" if self.dtype == "float32" else "f8"))


def write_bin(path, iq, *, fmt):
    if not isinstance(fmt, BinFormat):
        raise ValueError("Explicit BinFormat is required")
    x = validate_iq(iq)
    first, second = (x.imag, x.real) if fmt.interleave.endswith("QI") else (x.real, x.imag)
    components = np.concatenate((first, second)) if fmt.interleave.startswith("planar") else np.column_stack((first, second)).ravel()
    with np.errstate(over="ignore", invalid="ignore"):
        encoded = components.astype(fmt.numpy_dtype)
    if not np.all(np.isfinite(encoded)):
        raise ValueError("Component conversion overflow; no scaling performed")
    Path(path).write_bytes(encoded.tobytes())
    return Path(path)


def read_bin(path, *, fmt, expected_samples):
    if not isinstance(fmt, BinFormat):
        raise ValueError("Explicit BinFormat is required")
    integer(expected_samples, "expected_samples")
    raw = Path(path).read_bytes()
    if len(raw) != expected_samples * 2 * fmt.numpy_dtype.itemsize:
        raise ValueError("Byte length does not match explicit format and expected sample count")
    components = np.frombuffer(raw, dtype=fmt.numpy_dtype).astype(np.float64)
    if fmt.interleave.startswith("planar"):
        first, second = np.split(components, 2)
    else:
        first, second = components[0::2], components[1::2]
    i, q = (second, first) if fmt.interleave.endswith("QI") else (first, second)
    return validate_iq(i + 1j * q)


def read_waveform(path, **kwargs):
    if Path(path).suffix.lower() != ".bin":
        raise NotImplementedError("MAT variable/version and WV layout need verified samples/specifications")
    return read_bin(path, **kwargs)


@dataclass(frozen=True)
class DigitalLimits:
    """Complex-envelope amplitude in arbitrary digital units, NOT volts, watts or dBm.

    Does not validate RF/PA operating points; hardware remains unavailable.
    """
    peak: float | None = None
    rms: float | None = None

    def validate(self):
        if self.peak is None or self.rms is None:
            raise ValueError("Transmission blocked: both peak and RMS limits are required")
        positive(self.peak, "peak limit")
        positive(self.rms, "RMS limit")
        if self.rms > self.peak:
            raise ValueError("RMS limit cannot exceed peak limit")


def check_limits(iq, limits):
    if not isinstance(limits, DigitalLimits):
        raise ValueError("Transmission blocked: explicit limits required")
    limits.validate()
    x = validate_iq(iq)
    # Stable computation avoids overflow from squaring large IQ values.
    amplitude = np.abs(x)
    peak = float(np.max(amplitude))
    rms = 0.0 if peak == 0 else peak * float(np.sqrt(np.mean((amplitude / peak) ** 2)))
    if not math.isfinite(peak) or not math.isfinite(rms) or peak > limits.peak or rms > limits.rms:
        raise ValueError("Transmission blocked: peak or RMS limit exceeded")
    return {"peak_digital": peak, "rms_digital": rms,
            "papr_db": None if rms == 0 else 20 * math.log10(peak / rms)}


class MockTransport:
    """In-memory mock only. No addresses, sockets, SCPI, RF or power controls."""
    def __init__(self):
        self._settings = None
        self.events = []
        self._last = None

    def setup(self, config, limits):
        if not isinstance(config, ExperimentConfig):
            raise ValueError("Explicit ExperimentConfig required")
        if not isinstance(limits, DigitalLimits):
            raise ValueError("Explicit DigitalLimits required")
        limits.validate()
        self._settings = (config, limits)
        self.events.append("mock_setup")
        if self.readback() != (config, limits):
            self._settings = None
            raise RuntimeError("Mock setup readback mismatch")

    def readback(self):
        return self._settings

    def transmit(self, iq, config, limits):
        if self.readback() != (config, limits) or self._settings is None:
            raise ValueError("Transmission blocked: settings not configured or readback mismatch")
        x = validate_iq(iq).copy()
        if x.size != config.tx_samples:
            raise ValueError("TX length differs from configuration")
        metrics = check_limits(x, limits)  # Recheck immediately before mock send.
        self._last = x
        self.events.append("mock_transmit")
        return {"mode": "mock", "synthetic": config.synthetic, "samples": x.size, **metrics}

    def acquire(self):
        if self._last is None:
            raise ValueError("No mock transmission to acquire")
        config, _ = self._settings
        if config.tx_sample_rate_hz != config.acquisition_sample_rate_hz or config.acquisition_samples != self._last.size:
            raise NotImplementedError("Mock echo requires matching rates and lengths; no implicit resampling")
        return {"mode": "mock_echo_not_measurement", "iq": self._last.copy(),
                "sample_rate_hz": config.acquisition_sample_rate_hz, "aclr_db": None}


def split_indices(n, *, seed, train=0.6, validation=0.2, mode="contiguous", guard=0):
    """Disjoint splits. Contiguous default with explicit guard for memory leakage.

    guard must be chosen against later model memory; no universal leakage guarantee.
    iid mode is opt-in and not suitable for overlapping temporal windows.
    """
    integer(n, "n")
    integer(seed, "seed", 0)
    integer(guard, "guard", 0)
    positive(train, "train")
    positive(validation, "validation")
    if train + validation >= 1 or mode not in ("contiguous", "iid"):
        raise ValueError("Invalid split fractions or mode")
    if mode == "iid" and guard:
        raise ValueError("guard is only defined for contiguous splits")
    usable = n - 2 * guard
    a, b = int(usable * train), int(usable * validation)
    if min(a, b, usable - a - b) < 1:
        raise ValueError("Too few samples for nonempty splits and guards")
    if mode == "iid":
        indices = np.random.default_rng(seed).permutation(n)
        return dict(train=indices[:a], validation=indices[a:a+b], test=indices[a+b:])
    return dict(train=np.arange(a), validation=np.arange(a+guard, a+guard+b),
                test=np.arange(a+b+2*guard, n))


MODEL_STATUS = {
    "i": "GMP + DVR", "ii": "GMP -> NN", "iii": "DVR -> NN",
    "iv": "GMP + DVR -> NN", "v": "반송파별 GMP -> NN",
    "vi": "GMP + DVR + 반송파별 GMP", "vii": "GMP + DVR + 반송파별 GMP -> NN",
    "viii": "GMP와 NN 계수를 같이 계산하는 비반복형 NN",
    "ix": "반송파별 NN", "x": "DVR 구간별 NN",
}
MODEL_DEFINITIONS = {
    'GMP+DVR': '사용자 확정: 통합 모델·공동 추정 방향; DVR 기저 원정의는 별도 필요',
    '->': '사용자 확정: 잔차 보정; 기준면·학습 목표·NN 입력은 미확정',
    'viii': 'item 21 e573: Model A GMP+고정 ELM joint LS 우선; C 후속 후보, B 보류',
}
UNRESOLVED = ('DVR 원정의/분할 규칙', '잔차 기준면/학습 목표/NN 입력',
              '반송파 분리/재결합', '실제 ILC target 및 기존 baseline 데이터/코드',
              'ILC 갱신식/정렬/종료조건/안전 동작점')


def run_model(model_id, *args, **kwargs):
    if model_id not in MODEL_STATUS:
        raise ValueError("Unknown model ID")
    if model_id == 'viii':
        raise NotImplementedError('통합 비교 dispatcher 미구현: Model A 프로토타입은 model_a.basis/fit/apply로 명시 호출')
    raise NotImplementedError(f'{MODEL_STATUS[model_id]} 실행 차단: DVR/잔차 세부 설계/반송파 처리 등의 필요한 규약 미확정')
