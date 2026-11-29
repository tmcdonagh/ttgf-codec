"""Behavioural (float) model of the codec ADC modulator, with analog noise.

Architecture: 2nd-order CIFB (Boser-Wooley), 1-bit, at fs*128 = 6.144 MHz
(MCLK/4), fs = 48 kHz.  Input `x` is in VOLTS relative to mid-rail
(full scale = +-swing, default 1.4 V peak at a 3.3 V supply).  Output: uint8
bits, bit 1 = +full-scale feedback, bit 0 = -full-scale (project convention),
ready for model.decimator.decimate.

Loop, in physical volts (integrator output swings, so clipping is real):

    v[n]    = +1 if V2 >= comp_offset - v[n-1]*comp_hyst/2 else -1
    V1     += 0.25  * (x + n_in - v*Vfb)          Cs1/Ci1 = Cdac1/Ci1 = 1/4
    V2     += 0.25  * V1_old - 0.125 * v*Vfb     Cs2/Ci2 = 1/4, Cdac2/Ci2 = 1/8
    V1, V2 clipped to +-V_CLIP (op-amp output swing)
    Vfb     = swing + n_ref                        (reference noise)

which is the classic i1 += 0.5(u - v), i2 += 0.5(i1_old - v) loop with
V1 = 0.5*swing*i1 and V2 = 0.25*swing*i2.  With that scaling the integrators
peak below ~1 V for inputs up to about -1 dBFS; V_CLIP = 1.15 V comes from
the reference OTA's 0.5..3.0 V output swing about a 1.65 V mid-rail
(docs/study.md).

Noise sources (NoiseParams, SI units), all referred to the modulator input
and generated up front (vectorized) from `seed`:
  - c_samp: kT/C of the first integrator, variance 2kT/C per modulator
    sample (sampling + integrating phase).  inf = noiseless.
  - opamp_vn, opamp_fc: first-integrator op-amp input noise, one-sided PSD
    vn^2 * (1 + fc/f), added at the input as a continuous-time density.
    (For a switched-capacitor integrator the caller should pass an
    effective vn that includes noise folding; docs/study.md does this.)
  - jitter_rms: input-sampling clock jitter, error = dx/dt * dt (SC
    sampling).  A CT modulator's feedback-DAC jitter is much worse.
  - vref_noise: reference noise, V rms inside 20 Hz..15 kHz, band-limited,
    multiplying the feedback (so it scales with signal; none at idle).
  - comp_offset, comp_hyst: comparator threshold offset / total hysteresis
    in volts at V2 (suppressed by the loop gain of two integrators).
Second-integrator noise is first-order shaped and neglected.
"""
from dataclasses import dataclass
import math

import numpy as np

FS = 48000
OSR = 128
FS_MOD = FS * OSR                 # 6.144 MHz
K_B = 1.380649e-23
V_CLIP = 1.15                     # integrator output limit, V about mid-rail
BAND = (20.0, 15000.0)


@dataclass
class NoiseParams:
    c_samp: float = math.inf      # F; inf = no kT/C noise
    opamp_vn: float = 0.0         # V/sqrt(Hz), white
    opamp_fc: float = 0.0         # Hz, flicker corner
    comp_offset: float = 0.0      # V
    comp_hyst: float = 0.0        # V (total width)
    jitter_rms: float = 0.0       # s
    vref_noise: float = 0.0       # V rms in band
    swing: float = 1.4            # V peak full scale
    T: float = 300.0              # K


def _shaped_noise(rng, n, psd):
    """Real Gaussian noise, length n at FS_MOD, one-sided PSD psd(f) V^2/Hz."""
    w = rng.standard_normal(n)
    f = np.fft.rfftfreq(n, 1.0 / FS_MOD)
    h = np.zeros_like(f)
    h[1:] = np.sqrt(psd(f[1:]) * FS_MOD / 2.0)   # unit white PSD = 2/fs
    return np.fft.irfft(np.fft.rfft(w) * h, n=n)


def input_noise(n, p, x=None, seed=0):
    """Input-referred noise (V) and reference noise (V), each length n."""
    rng = np.random.default_rng(seed)
    n_in = np.zeros(n)
    if math.isfinite(p.c_samp) and p.c_samp > 0:
        n_in += rng.standard_normal(n) * math.sqrt(2 * K_B * p.T / p.c_samp)
    if p.opamp_vn > 0:
        vn2, fc = p.opamp_vn ** 2, p.opamp_fc
        n_in += _shaped_noise(rng, n, lambda f: vn2 * (1.0 + fc / f))
    if p.jitter_rms > 0 and x is not None:
        n_in += np.gradient(x) * FS_MOD * rng.standard_normal(n) * p.jitter_rms
    n_ref = np.zeros(n)
    if p.vref_noise > 0:
        lo, hi = BAND
        dens = p.vref_noise ** 2 / (hi - lo)
        n_ref = _shaped_noise(
            rng, n, lambda f: np.where((f >= lo) & (f <= hi), dens, 0.0))
    return n_in, n_ref


def adc_modulate(x, p, seed=0):
    """x: volts about mid-rail at FS_MOD.  Returns uint8 bitstream."""
    x = np.asarray(x, dtype=np.float64)
    n = len(x)
    n_in, n_ref = input_noise(n, p, x, seed)
    xin = (x + n_in).tolist()
    vfb = (p.swing + n_ref).tolist()
    out = np.empty(n, dtype=np.uint8)
    thr0, h = p.comp_offset, p.comp_hyst / 2.0
    lim = V_CLIP
    v1 = v2 = 0.0
    vp = 1.0
    for k in range(n):
        v = 1.0 if v2 >= thr0 - vp * h else -1.0
        out[k] = v > 0
        fb = v * vfb[k]
        v2 += 0.25 * v1 - 0.125 * fb
        v1 += 0.25 * (xin[k] - fb)
        if v1 > lim:
            v1 = lim
        elif v1 < -lim:
            v1 = -lim
        if v2 > lim:
            v2 = lim
        elif v2 < -lim:
            v2 = -lim
        vp = v
    return out
