"""Shared signal functions: levels, energy VAD, GCC-PHAT, resampling, file reading."""
import subprocess

import numpy as np

DB_POWER = 10.0
DB_AMPL = 20.0


def db(power, eps):
    return DB_POWER * np.log10(np.asarray(power) + eps)


def frame_power(x, n):
    """Mean power per frame of n samples (mono x)."""
    m = len(x) // n * n
    return np.mean(x[:m].reshape(-1, n) ** 2, axis=1)


def resample(x, src, dst):
    from math import gcd
    from scipy.signal import resample_poly
    g = gcd(int(src), int(dst))
    return resample_poly(x, int(dst) // g, int(src) // g).astype(np.float32)


def read_audio(path, rate):
    """Decode any audio file to mono float32 at sample rate 'rate' (with ffmpeg)."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(rate),
                        "-f", "f32le", "-"], capture_output=True, check=True)
    return np.frombuffer(r.stdout, np.float32).copy()


def bandpass(x, band, fs, order):
    from scipy.signal import butter, sosfiltfilt
    sos = butter(order, band, btype="band", fs=fs, output="sos")
    return sosfiltfilt(sos, x, axis=0)


def gcc_phat(x, fs, frames, nfft, up, max_lag_s, eps):
    """Delays (s) of all pairs i<j over the given frames (start indices).
    Returns dict {(i,j): (delay, peak quality)}; delay > 0 if j arrives after i."""
    nch = x.shape[1]
    win = np.hanning(nfft)[:, None]
    acc = {}
    for s in frames:
        X = np.fft.rfft(x[s:s + nfft] * win, axis=0)
        for i in range(nch):
            for j in range(i + 1, nch):
                c = X[:, i] * np.conj(X[:, j])
                acc[(i, j)] = acc.get((i, j), 0) + c / (np.abs(c) + eps)
    m = int(max_lag_s * fs * up)
    out = {}
    for k, a in acc.items():
        r = np.fft.irfft(a, nfft * up)
        seg = np.concatenate([r[-m:], r[:m + 1]])
        p = int(np.argmax(seg))
        # c = Xi Xj* -> peak at lag = tau_i - tau_j; we want tau_j - tau_i
        out[k] = (-(p - m) / (fs * up), float(seg[p] / (np.mean(np.abs(seg)) + eps)))
    return out
