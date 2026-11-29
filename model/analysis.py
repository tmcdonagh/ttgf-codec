"""Spectral analysis helpers shared by the codec model tests.

All functions use a 4-term Blackman-Harris window (coherent-gain corrected)
so a tone's power is spread over a few bins and leakage is far
below -100 dB.

`fs` is always the AUDIO sample rate (48 kHz).  Bitstreams are at fs*128
(bit 1 = +1, bit 0 = -1).
"""
import numpy as np
from scipy.signal.windows import blackmanharris

OSR = 128
SIG_HALF_WIDTH = 8      # BH4 main lobe is +-4 bins; +-8 for margin


def _power_spectrum(x):
    """One-sided power spectrum: the sum over all bins equals the mean-square
    of x (Parseval with the window's power normalisation)."""
    n = len(x)
    w = blackmanharris(n, sym=False)
    X = np.fft.rfft(x * w)
    p = 2.0 * np.abs(X) ** 2 / (n * np.sum(w**2))
    p[0] /= 2.0
    return p


def _snr(x, f0, fs_x, band):
    n = len(x)
    x = np.asarray(x, dtype=np.float64)
    x = x - x.mean()
    p = _power_spectrum(x)
    f = np.arange(len(p)) * fs_x / n
    kf = f0 * n / fs_x
    k0 = int(round(kf))
    if abs(kf - k0) > 1e-6:
        raise ValueError(
            f"f0={f0} Hz is not an FFT bin centre for n={n} at fs={fs_x} "
            f"(bin {kf:.6f}); use an integer number of cycles in the record")
    sig = slice(max(k0 - SIG_HALF_WIDTH, 0), k0 + SIG_HALF_WIDTH + 1)
    in_band = (f >= band[0]) & (f <= band[1])
    in_band[0] = False                                   # never count DC
    s = p[sig].sum()
    mask = in_band.copy()
    mask[sig] = False
    return 10 * np.log10(s / p[mask].sum())


def snr_db_pcm(samples, f0, fs, band=(20, 15000)):
    """SNR (dB) of PCM `samples` at rate `fs`.

    REQUIREMENT: f0 must have an integer number of cycles in the record
    (f0*len/fs integer within 1e-6); otherwise ValueError is raised, because
    off-bin tones leak ~-90 dB and would silently cap the result.
    Method: Blackman-Harris windowed FFT.  Signal = power in the +-8 bins
    around f0; noise = all other power within `band` (DC bins excluded).
    Harmonics therefore count as noise (this is SINAD).
    """
    return float(_snr(samples, f0, fs, band))


def snr_db(bits, f0, fs, band=(20, 15000)):
    """SNR (dB) of a 1-bit stream at fs*128 after an ideal brick-wall
    low-pass at band[1] (i.e. only FFT bins inside `band` are counted).

    Same estimator as snr_db_pcm applied to the +-1 stream at rate fs*128.
    """
    x = np.asarray(bits, dtype=np.float64) * 2.0 - 1.0
    return float(_snr(x, f0, fs * OSR, band))


def max_tone_dbfs(bits, fs, band=(20, 15000)):
    """Largest single FFT bin (dBFS, 0 dBFS = unit-amplitude sine in the
    +-1 stream) inside `band`, Blackman-Harris window, DC removed; bins below band[0] Hz excluded (by frequency)."""
    x = np.asarray(bits, dtype=np.float64) * 2.0 - 1.0
    x = x - x.mean()
    n = len(x)
    w = blackmanharris(n, sym=False)
    X = np.abs(np.fft.rfft(x * w)) / (np.sum(w) / 2.0)   # sine amplitude
    f = np.arange(len(X)) * fs * OSR / n
    m = (f >= band[0]) & (f <= band[1])
    m[0] = False                                         # DC bin
    return float(20 * np.log10(X[m].max() + 1e-30))
