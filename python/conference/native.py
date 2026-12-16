"""Optional C++17 SRP-PHAT backend. Python retains the same capture and fusion APIs."""

import ctypes as ct
from pathlib import Path

import numpy as np


class NativeSRP:
    def __init__(self, path):
        self.library = ct.CDLL(str(Path(path).resolve()))
        self.calculate = self.library.ee401_srp
        double_vector = np.ctypeslib.ndpointer(dtype=np.float64, flags="C_CONTIGUOUS")
        int_vector = np.ctypeslib.ndpointer(dtype=np.intc, flags="C_CONTIGUOUS")
        self.calculate.argtypes = [double_vector, int_vector, int_vector, double_vector,
                                   ct.c_int, ct.c_int, double_vector]
        self.calculate.restype = ct.c_int

    def score(self, balanced, pairs, angle_count):
        signal = np.ascontiguousarray(balanced, dtype=np.float64)
        if signal.shape != (2048, 8) or not pairs or angle_count < 1:
            raise ValueError("Expected interleaved [2048,8] audio and at least one pair and angle")
        indices = np.array([(i, j) for i, j, _, _ in pairs], dtype=np.intc)
        bounds = np.array([lags[-1] for _, _, lags, _ in pairs], dtype=np.intc)
        expected = np.array([lags for _, _, _, lags in pairs], dtype=np.float64)
        if expected.shape != (len(pairs), angle_count):
            raise ValueError("Expected a delay per pair and angle")
        scores = np.empty(angle_count, dtype=np.float64)
        result = self.calculate(signal, indices, bounds, expected, len(pairs), angle_count, scores)
        if result:
            raise RuntimeError(f"Native SRP-PHAT error {result}")
        return scores
