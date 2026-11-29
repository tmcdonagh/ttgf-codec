#!/usr/bin/env python3
"""SNR and THD+N of a sound-card recording of a sine (Task 10 bench).

    measure.py rec.wav [--band 20 15000] [--channel 0] [--skip 0.5]
                       [--f0 HZ] [--harmonics 9] [--fullscale-dbfs X]

Band: 20 Hz..15 kHz is the chip's band at fs = 48 kHz.  On the FPGA
(fs ~ 24.4 kHz, mod_clk 3.125 MHz) use --band 20 10000.

Why not model.analysis.snr_db_pcm directly: it needs the tone on an exact
FFT bin (it raises otherwise), and a real recording's tone never is (two
clocks: sound card and B7).  This script uses its own estimator, built on
the same Blackman-Harris power spectrum (model.analysis._power_spectrum):

  1. find the tone: Blackman-Harris FFT peak in the band, refined by
     parabolic interpolation of the log magnitude, then Gauss-Newton on a
     least-squares sine fit (IEEE 1057 four-parameter fit) for f0;
  2. least-squares fit DC + the fundamental + harmonics 2..H at the fitted
     f0 (time domain, so any f0 works and nothing leaks);
  3. signal power = fitted fundamental;  THD+N = everything that is left
     after removing DC + fundamental, measured in the band;  SNR = what is
     left after also removing the harmonics, in the band.  "In the band" =
     Blackman-Harris power spectrum of the residual, summed over band bins
     (the residual has no strong tone, so the window only stops
     out-of-band noise, e.g. a DAC's shaped noise, leaking in).

Reported: tone frequency and level (dBFS, 0 dBFS = full-scale sine of the
WAV), SNR (dB), THD+N (dB, as a positive ratio, i.e. SINAD), in-band noise
level (dBFS) and, with --fullscale-dbfs X (the recorded level of a codec
full-scale sine), dynamic range = X - noise_dBFS.  The AES17 way is to
record a -60 dBFS tone and read "DR (AES17)" = SNR + 60 re the codec's full
scale, which this prints when the tone is below -40 dBFS re that full scale.
"""
import argparse
import math
import os
import sys

import numpy as np
from scipy.io import wavfile
from scipy.signal.windows import blackmanharris

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                ".."))
from model.analysis import _power_spectrum  # noqa: E402


def read_wav(path, channel=0):
    """-> (float64 samples, full scale = 1.0;  sample rate)."""
    fs, x = wavfile.read(path)
    if x.ndim == 2:
        x = x[:, channel]
    if x.dtype == np.int16:
        x = x / 32768.0
    elif x.dtype == np.int32:
        x = x / 2147483648.0
    elif x.dtype == np.uint8:
        x = (x.astype(np.float64) - 128.0) / 128.0
    else:
        x = x.astype(np.float64)
    return np.asarray(x, dtype=np.float64), float(fs)


def _design(t, f0, nh):
    cols = [np.ones_like(t)]
    for k in range(1, nh + 1):
        w = 2 * np.pi * k * f0 * t
        cols += [np.cos(w), np.sin(w)]
    return np.stack(cols, axis=1)


def find_tone(x, fs, band, f0_hint=None):
    """Tone frequency (Hz): BH FFT peak (or near the hint) + parabolic
    interpolation, then Gauss-Newton on the 4-parameter sine fit."""
    n = len(x)
    w = blackmanharris(n, sym=False)
    mag = np.abs(np.fft.rfft((x - x.mean()) * w))
    f = np.arange(len(mag)) * fs / n
    m = (f >= band[0]) & (f <= band[1])
    if f0_hint:
        m &= np.abs(f - f0_hint) < max(0.05 * f0_hint, 10 * fs / n)
    k = int(np.flatnonzero(m)[np.argmax(mag[m])])
    if 0 < k < len(mag) - 1:
        a, b, c = np.log(mag[k - 1:k + 2] + 1e-300)
        k = k + 0.5 * (a - c) / (a - 2 * b + c)
    f0 = k * fs / n
    t = np.arange(n) / fs
    for _ in range(8):                         # Gauss-Newton on f0
        A = _design(t, f0, 1)
        coef, *_ = np.linalg.lstsq(A, x, rcond=None)
        _, ca, sa = coef
        wt = 2 * np.pi * f0 * t
        # d/df of ca cos + sa sin
        J = np.stack([A[:, 0], A[:, 1], A[:, 2],
                      2 * np.pi * t * (-ca * np.sin(wt) + sa * np.cos(wt))],
                     axis=1)
        r = x - A @ coef
        step, *_ = np.linalg.lstsq(J, r, rcond=None)
        f0 += step[3]
        if abs(step[3]) < 1e-9 * fs:
            break
    return float(f0)


def band_power(r, fs, band):
    p = _power_spectrum(r)
    f = np.arange(len(p)) * fs / len(r)
    m = (f >= band[0]) & (f <= band[1])
    m[0] = False
    return float(p[m].sum())


def measure(x, fs, band=(20.0, 15000.0), harmonics=9, f0=None):
    """dict: f0, level_dbfs, snr_db, thdn_db, noise_dbfs, thd_db."""
    x = np.asarray(x, dtype=np.float64)
    f0 = find_tone(x, fs, band, f0)
    t = np.arange(len(x)) / fs
    nh = max(1, min(harmonics, int((fs / 2) // f0)))
    A = _design(t, f0, nh)
    coef, *_ = np.linalg.lstsq(A, x, rcond=None)
    sig = 0.5 * (coef[1] ** 2 + coef[2] ** 2)          # fundamental power
    r_thdn = x - A[:, :3] @ coef[:3]                  # minus DC + fund.
    r_snr = x - A @ coef                              # minus harmonics too
    hb = [k for k in range(2, nh + 1) if band[0] <= k * f0 <= band[1]]
    harm = sum(0.5 * (coef[2 * k - 1] ** 2 + coef[2 * k] ** 2) for k in hb)
    n_thdn = band_power(r_thdn, fs, band)
    n_snr = band_power(r_snr, fs, band)
    return {
        "f0": f0,
        "level_dbfs": 10 * math.log10(sig / 0.5),
        "snr_db": 10 * math.log10(sig / n_snr),
        "thdn_db": 10 * math.log10(sig / n_thdn),
        "thd_db": 10 * math.log10(sig / harm) if harm > 0 else math.inf,
        "noise_dbfs": 10 * math.log10(n_snr / 0.5),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("wav")
    ap.add_argument("--band", nargs=2, type=float, default=(20.0, 15000.0),
                    metavar=("LO", "HI"),
                    help="Hz (default 20 15000; FPGA bench: 20 10000)")
    ap.add_argument("--channel", type=int, default=0)
    ap.add_argument("--skip", type=float, default=0.5,
                    help="seconds dropped from each end (default 0.5)")
    ap.add_argument("--f0", type=float, default=None, help="tone hint, Hz")
    ap.add_argument("--harmonics", type=int, default=9)
    ap.add_argument("--fullscale-dbfs", type=float, default=None,
                    help="recorded level (dBFS) of a codec full-scale sine")
    a = ap.parse_args(argv)
    x, fs = read_wav(a.wav, a.channel)
    s = int(a.skip * fs)
    if s and len(x) > 4 * s:
        x = x[s:len(x) - s]
    r = measure(x, fs, tuple(a.band), a.harmonics, a.f0)
    print(f"file      {a.wav}  ({len(x)} samples at {fs:.0f} Hz, "
          f"band {a.band[0]:.0f}..{a.band[1]:.0f} Hz)")
    print(f"tone      {r['f0']:.3f} Hz at {r['level_dbfs']:.2f} dBFS")
    print(f"SNR       {r['snr_db']:.2f} dB   (harmonics removed)")
    print(f"THD+N     {r['thdn_db']:.2f} dB   (= SINAD; THD alone "
          f"{r['thd_db']:.1f} dB)")
    print(f"noise     {r['noise_dbfs']:.2f} dBFS in band")
    if a.fullscale_dbfs is not None:
        fsl = a.fullscale_dbfs
        print(f"DR        {fsl - r['noise_dbfs']:.2f} dB   (noise re codec "
              f"full scale at {fsl:.2f} dBFS)")
        rel = r["level_dbfs"] - fsl
        if rel < -40:
            print(f"DR AES17  {r['thdn_db'] - rel:.2f} dB   (THD+N at "
                  f"{rel:.1f} dB re full scale, + {-rel:.1f} dB)")
    return r


if __name__ == "__main__":
    main()
