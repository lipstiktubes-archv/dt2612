"""Pure IQ validation and explicit raw BIN primitives for the PA workbench.

Extracted unchanged from dpd_common; no transports, DPD dispatch or hardware.
"""
from dataclasses import dataclass
from pathlib import Path
import hashlib
import math
import numpy as np


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def positive(value, name):
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, (int, float, np.number)) or not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be finite and positive")


def integer(value, name, minimum=1):
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, (int, np.integer)) or value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}")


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
