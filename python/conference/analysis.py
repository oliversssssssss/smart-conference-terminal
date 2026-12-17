"""Measurements from actual PCM and direction estimates, including silent channels."""

import numpy as np


def pcm_statistics(pcm):
    if pcm.ndim != 2 or pcm.shape[1] != 8 or pcm.dtype != np.int16 or not len(pcm):
        raise ValueError("Expected nonempty 8-channel PCM16")
    signal = pcm.astype(float) / 32768
    centered = signal - signal.mean(axis=0)
    nonconstant = np.flatnonzero(np.linalg.norm(centered, axis=0) > 1e-12)
    correlation = [[None] * 8 for _ in range(8)]
    if len(nonconstant):
        sub = np.atleast_2d(np.corrcoef(centered[:, nonconstant], rowvar=False))
        for i, row in enumerate(nonconstant):
            for j, column in enumerate(nonconstant):
                correlation[row][column] = round(float(sub[i, j]), 6)
    return {"frames": len(pcm), "channels": 8, "rate": 48000, "dtype": "int16",
            "rms": np.sqrt(np.mean(signal**2, axis=0)).tolist(),
            "ac_rms": np.sqrt(np.mean(centered**2, axis=0)).tolist(),
            "peak": abs(signal).max(axis=0).tolist(), "all_zero": np.all(pcm == 0, axis=0).tolist(),
            "clipped": np.sum((pcm == -32768) | (pcm == 32767), axis=0).tolist(),
            "correlation": correlation,
            "identical_channel_pairs": [[i, j] for i in range(8) for j in range(i+1, 8)
                                        if np.array_equal(pcm[:, i], pcm[:, j])]}


TRACE_FIELDS = ["seconds", "angle_deg", "confidence", "pairs", "speech", "basis_u", "basis_v"] + [f"rms_ch{i}" for i in range(8)]


def direction_row(direction, seconds):
    return {"seconds": seconds, "angle_deg": direction.angle, "confidence": direction.confidence,
            "pairs": direction.pairs, "speech": direction.speech,
            "basis_u": direction.uv[0] if direction.uv is not None else None,
            "basis_v": direction.uv[1] if direction.uv is not None else None,
            **{f"rms_ch{i}": level for i, level in enumerate(direction.levels)}}
