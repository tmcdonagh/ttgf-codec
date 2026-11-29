"""Continuous-time model of the Task 10 bench ADC loop (external fallback).

The bench replaces the on-chip switched-capacitor loop (model/adc_behav.py)
with two continuous-time RC/op-amp integrators on a 3.3 V single supply, the
codec pin ui[3] as the comparator, and the codec's feedback bit uo[1]
reclocked by a 74HC74 on a clean 3.3 V rail.  It answers ruling R22a (is the
op-amp fast enough at mod_clk = 3.125 MHz on the FPGA / 6.144 MHz on the
chip?) and shows what else limits a discrete CT loop (feedback-edge ISI,
clock jitter, pin hysteresis).

Topology (CIFB, both integrators inverting, + inputs at mid-rail):

    u (buffer out) --Rin--+                  Vo1 --R2--+
    /Q (74HC74)  --Rf1----+-- int1 (C1) --> Vo1        +-- int2 (C2+Rz2) --> Vo2 --> ui[3]
                                             Q (74HC74) --Rf2-+

Why both Q and /Q: with two inverting integrators the double-integral path
(fb -> int1 -> int2) has two sign flips and the single-integral path
(fb -> int2) has one, so the two taps need opposite polarity, and the whole
loop needs one more inversion because the pin comparator is non-inverting
(bit 1 = Vo2 above threshold).  /Q into int1 and Q into int2 does both.
Sign check: bit 1 -> /Q low -> Vo1 rises -> Vo2 falls; bit 1 -> Q high ->
Vo2 falls.  A positive input pushes Vo2 up -> more 1s, so the project
convention holds (bit 1 = +full-scale feedback).

Loop filter, time normalized to the modulator period T, from v = +-1 to Vo2:
    -(b/s^2 + a/s + c),  b = g1 g2,  a = g1 Rz2/R2 + A T/(C2 Rf2),  c = A Rz2/Rf2
(A = VDD/2, g1 = A T/(Rf1 C1) = int1 ramp per T, g2 = T/(R2 C2)).  For a
feedback pulse on [alpha, beta] T (width w, centre m) the sampled loop
equals the DT loop L(z) = 2/(z-1) + 1/(z-1)^2 (NTF = (1-z^-1)^2, the
adc_behav loop) when a/b = 1 + m and c/b = 2w - (a/b) r1 - s1 (r1, s1 =
the 1/s, 1/s^2 responses at t = T; see pulse_coeffs).  NRZ with delay d:
a/b = 1.5 + d.  The 1-bit quantizer is scale-invariant, so only the ratios
matter; g1 and g2 set the volts (kept inside slew and swing).

Feedback codes (Bench.coding):
  "nrz": Q = the bit for one period (what uo[1] is today).  A flip-flop's
         rising and falling edges differ (tPLH != tPHL, rise != fall), so
         each rise/fall pair leaves an area error and the error count
         follows the transition density: data-dependent ISI.
  "qrz": Q high at the start of every period and low at T/4 (bit 0) or 3T/4
         (bit 1): one rise and one fall per bit whatever the data, so the
         edge error is the same every period (a DC offset, no ISI).  Needs
         a code the RTL does not emit today (see docs/bench-fallback.md).

Non-idealities: op-amp single pole (unity-gain frequency GBW), slew rate,
output swing, flip-flop delay, rise/fall-delay mismatch (dpd) and edge
ramps, white clock jitter on every feedback edge, pin threshold offset /
hysteresis / noise, input-referred white noise.  Not modelled: op-amp DC
gain (~100 dB), 1/f noise, metastability, noise on the clean rail.

Timing: the codec samples ui[3] and changes uo[1] on the same clk edge
(mod_ce; zero added loop delay in RTL).  The 74HC74 clocked by the same
MCLK captures uo[1] one clk later, so tau = T/4 + t_pd(FF) at both rates.

Kernel: model/ct_loop_kernel.c, built automatically with `cc` into
model/__pycache__/ (gitignored); if that fails, the pure-Python reference
_run_py is used (same arithmetic, ~100x slower).
Run `python -m model.ct_loop` for the tables in docs/bench-fallback.md.
"""
from dataclasses import dataclass
import ctypes
import hashlib
import math
import os
import subprocess
import warnings

import numpy as np
from scipy.signal import resample_poly

from model.analysis import snr_db_pcm
from model.decimator import decimate

OSR = 128
VDD = 3.3
VMID = VDD / 2
A_FB = VDD / 2               # feedback amplitude about mid-rail
_E12 = (1.0, 1.2, 1.5, 1.8, 2.2, 2.7, 3.3, 3.9, 4.7, 5.6, 6.8, 8.2)
_E24 = (1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0, 3.3, 3.6,
        3.9, 4.3, 4.7, 5.1, 5.6, 6.2, 6.8, 7.5, 8.2, 9.1)


def e_round(x, series=_E24):
    k = math.floor(math.log10(x))
    m = x / 10 ** k
    best = min(list(series) + [10.0], key=lambda s: abs(math.log(m / s)))
    return best * 10 ** k


@dataclass(frozen=True)
class OpAmp:
    name: str
    gbw: float               # Hz
    sr: float                # V/s
    swing: float = 0.05      # V from each rail (light load)
    en: float = 10e-9        # V/sqrt(Hz), white


# Datasheet typicals FROM MEMORY (no datasheet fetched): verify each.
MCP6004 = OpAmp("MCP6004", 1.0e6, 0.6e6, 0.025, 28e-9)
TLV2374 = OpAmp("TLV2374", 3.0e6, 2.4e6, 0.05, 39e-9)
MCP6024 = OpAmp("MCP6024", 10e6, 7.0e6, 0.035, 8.7e-9)
IDEAL = OpAmp("ideal", 1e12, 1e12, 0.0, 0.0)
CANDIDATES = (MCP6004, TLV2374, MCP6024)

T_FPGA = 4 / 12.5e6          # mod_clk 3.125 MHz
T_CHIP = 4 / 24.576e6        # mod_clk 6.144 MHz
T_PD_HC74 = 18e-9            # 74HC74 CLK->Q at 3.3 V (verify)
T_PD_AC74 = 6e-9             # 74AC74 at 3.3 V (verify)


@dataclass(frozen=True)
class Bench:
    """Everything the kernel needs.  SI units."""
    T: float                 # modulator period, s
    opamp: OpAmp
    rin: float
    rf1: float
    c1: float
    r2: float
    rf2: float
    c2: float
    rz1: float = 0.0
    rz2: float = 0.0
    tau: float = 0.0         # feedback edge delay after the sampling edge
    tr: float = 3e-9         # FF output ramp, rising (full linear ramp), s
    tf: float = 3e-9
    dpd: float = 0.0         # tPLH - tPHL of the FF outputs, s
    jitter: float = 0.0      # s rms, white, per feedback edge
    vth: float = VMID - 0.2  # pin threshold (iCE40 LVCMOS33 ~1.4-1.5 V)
    hyst: float = 0.0        # V, total
    cnoise: float = 1e-3     # V rms at the pin, per decision
    en: float | None = None  # input-referred V/sqrt(Hz); None = 2 x op-amp en
    coding: str = "nrz"      # "nrz" or "qrz"
    m: int = 16              # substeps per T


def pulse(coding, d):
    """b-dependent feedback pulse [alpha, beta] in units of T."""
    if coding == "nrz":
        return d, 1.0 + d
    if coding == "qrz":
        return d + 0.25, d + 0.75
    raise ValueError(coding)


def _ramp_int(t, te, dur):
    """integral of clip((t'-te)/dur, 0, 1) dt' from te to t."""
    if t <= te:
        return 0.0
    if t >= te + dur:
        return t - te - 0.5 * dur
    return (t - te) * (t - te) / (2.0 * dur)


def pulse_coeffs(alpha, beta):
    """(a/b, c/b) matching the DT loop for a unit pulse on [alpha, beta]."""
    w = beta - alpha
    m = 0.5 * (alpha + beta)
    a = 1.0 + m
    r1 = min(max(1.0 - alpha, 0.0), w)
    s1 = w * _ramp_int(1.0, alpha, w)
    c = 2.0 * w - a * r1 - s1
    if not alpha < 1.0 < beta:
        c = 0.0                  # the direct path cannot see this pulse at t=1
    return a, c


def design(T, opamp, d, coding="nrz", g1=0.08, g2=0.5, rf1=22e3, r2=22e3,
           ccomp=True, tau=None, cseries=_E24, **kw):
    """Component values (E24) for the delay d (in T) the coefficients
    compensate: the reclock + gate delay, plus ~1/(2 pi GBW) for the
    op-amp's lag.  tau is the physical edge delay (default d*T).
    ccomp adds the direct path c through Rz2 in series with C2:
    with Y = A R2/(g1 Rf2):  Y^2 - a_t Y + c_t = 0 (larger root, so the Rz2
    step at Vo2 stays small) and Rz2 = c_t g2 R2 / Y.
    Full scale is +-VDD/2 at u: Rin = Rf1 / w (w = pulse width)."""
    alpha, beta = pulse(coding, d)
    w = beta - alpha
    rf1 = e_round(rf1)
    rin = e_round(rf1 / w)
    c1 = e_round(A_FB * T / (rf1 * g1), cseries)
    r2 = e_round(r2)
    c2 = e_round(T / (r2 * g2), cseries)
    g1r = A_FB * T / (rf1 * c1)
    g2r = T / (r2 * c2)
    a_t, c_t = pulse_coeffs(alpha, beta)
    if not ccomp:
        c_t = 0.0
    disc = a_t * a_t - 4 * c_t
    if disc < 0 or d >= 1.0:
        raise ValueError(f"delay d={d:.2f} T cannot be compensated "
                         "(needs d < 1 and a^2 >= 4c)")
    y = 0.5 * (a_t + math.sqrt(disc))
    rf2 = e_round(A_FB * r2 / (g1r * y))
    rz2 = e_round(c_t * g2r * r2 / y) if c_t > 0 else 0.0
    return Bench(T=T, opamp=opamp, rin=rin, rf1=rf1, c1=c1, r2=r2, rf2=rf2,
                 c2=c2, rz2=rz2, tau=d * T if tau is None else tau,
                 coding=coding, **kw)


def coeffs(bn):
    """Realised (g1, g2, a/b, c/b) of a Bench."""
    g1 = A_FB * bn.T / (bn.rf1 * bn.c1)
    g2 = bn.T / (bn.r2 * bn.c2)
    b = g1 * g2
    a = g1 * bn.rz2 / bn.r2 + A_FB * bn.T / (bn.c2 * bn.rf2)
    c = A_FB * bn.rz2 / bn.rf2
    return g1, g2, a / b, c / b


def bench_for(opamp, T, t_pd=T_PD_HC74, comp_gbw=True, coding="nrz", **kw):
    """Recommended design: reclock delay T/4 + t_pd; with comp_gbw the
    coefficients also absorb the op-amp's ~1/(2 pi GBW) lag.  Falls back to
    no direct path if the delay is too long to compensate."""
    tau = T / 4 + t_pd
    lag = 1 / (2 * math.pi * opamp.gbw) if comp_gbw else 0.0
    d = (tau + lag) / T
    try:
        return design(T, opamp, d, coding=coding, tau=tau, **kw)
    except ValueError:
        return design(T, opamp, min(d, 0.95), coding=coding, tau=tau,
                      ccomp=False, **kw)


# ---------------------------------------------------------------- kernel
_HERE = os.path.dirname(os.path.abspath(__file__))
_SRC = os.path.join(_HERE, "ct_loop_kernel.c")
_lib = None
# no FMA contraction, so the C kernel rounds exactly like _run_py
_CFLAGS = ("-O2", "-ffp-contract=off", "-shared", "-fPIC")


def have_c():
    """True if the C kernel builds and loads (else run() uses Python)."""
    return _load() is not None


def _load():
    """Build (once per source hash) and load the C kernel; None if no cc."""
    global _lib
    if _lib is not None:
        return _lib or None
    try:
        src = open(_SRC, "rb").read()
        tag = hashlib.sha1(src + " ".join(_CFLAGS).encode()).hexdigest()[:12]
        bdir = os.path.join(_HERE, "__pycache__")
        os.makedirs(bdir, exist_ok=True)
        so = os.path.join(bdir, f"ct_loop_kernel_{tag}.so")
        if not os.path.exists(so):
            tmp = f"{so}.{os.getpid()}.tmp"
            subprocess.run(["cc", *_CFLAGS, "-o", tmp, _SRC, "-lm"],
                           check=True, capture_output=True)
            os.replace(tmp, so)
        lib = ctypes.CDLL(so)
    except (OSError, subprocess.CalledProcessError) as e:
        warnings.warn(f"ct_loop: C kernel unavailable ({e}); using Python")
        _lib = False
        return None
    dp = ctypes.POINTER(ctypes.c_double)
    lib.ct_run.argtypes = [ctypes.c_int, dp, dp, dp, dp,
                           ctypes.POINTER(ctypes.c_uint8), dp]
    lib.ct_run.restype = ctypes.c_int
    _lib = lib
    return lib


def _params(bn):
    oa = bn.opamp
    return np.array([bn.T, VDD, VMID, bn.vth, bn.hyst, bn.tau, bn.tr, bn.tf,
                     bn.rin, bn.rf1, bn.c1, bn.rz1, bn.r2, bn.rf2, bn.c2,
                     bn.rz2, 2 * math.pi * oa.gbw, oa.sr, oa.swing,
                     VDD - oa.swing, float(bn.m),
                     {"nrz": 0.0, "qrz": 1.0}[bn.coding], bn.dpd],
                    dtype=np.float64)


def _noise(bn, n, seed):
    rng = np.random.default_rng(seed)
    en = 2 * bn.opamp.en if bn.en is None else bn.en
    un = rng.standard_normal(n) * en * math.sqrt(1.0 / bn.T / 2)
    jit = rng.standard_normal(2 * n) * bn.jitter
    cn = rng.standard_normal(n) * bn.cnoise
    return un, jit, cn


def run(bn, u, seed=0, use_c=True):
    """u: input volts about mid-rail, one value per modulator period.
    Returns (bits uint8, stats dict)."""
    u = np.asarray(u, dtype=np.float64)
    n = len(u)
    un, jit, cn = _noise(bn, n, seed)
    uu = np.ascontiguousarray(u + un)
    p = _params(bn)
    lib = _load() if use_c else None
    if lib is None:
        return _run_py(n, p, uu, jit, cn)
    out = np.zeros(n, dtype=np.uint8)
    st = np.zeros(8)
    dp = ctypes.POINTER(ctypes.c_double)
    rc = lib.ct_run(n, p.ctypes.data_as(dp), uu.ctypes.data_as(dp),
                    jit.ctypes.data_as(dp), cn.ctypes.data_as(dp),
                    out.ctypes.data_as(ctypes.POINTER(ctypes.c_uint8)),
                    st.ctypes.data_as(dp))
    if rc != 0:
        raise RuntimeError("ct_run: edge queue overflow (edges too slow)")
    return out, _stats(st)


def _stats(st):
    return {"v1_peak": float(st[0]), "v2_peak": float(st[1]),
            "slew1": float(st[2]), "slew2": float(st[3]),
            "v1_range": (float(st[4]), float(st[5])),
            "v2_range": (float(st[6]), float(st[7]))}


def _run_py(n, p, u, jit, cn):
    """Pure-Python reference of ct_run (same arithmetic, slow)."""
    (T, vdd, vmid, vth, hyst, tau, tr, tf, rin, rf1, c1, rz1, r2, rf2, c2,
     rz2, wt, sr, vlo, vhi, M, coding, dpd) = p.tolist()
    M, coding = int(M), int(coding)
    h = T / M
    g1 = 1 / rin + 1 / rf1
    g2 = 1 / r2 + 1 / rf2
    ri = _ramp_int

    def integ(vo, vc, g, vs, rz, c):
        grz = g * rz
        beta = 1.0 / (1.0 + grz)
        vstar = vmid * (1.0 + grz) - vc - grz * vs
        vnew = vstar + (vo - vstar) * math.exp(-wt * beta * h)
        dv, lim = vnew - vo, sr * h
        sl = 0
        if dv > lim:
            vnew, sl = vo + lim, 1
        elif dv < -lim:
            vnew, sl = vo - lim, 1
        vnew = min(max(vnew, vlo), vhi)
        vn = (vnew + vc + grz * vs) * beta
        i = g * (vs - vn)
        return vnew, vc + i * h / c, sl

    vo1, vc1, vo2, vc2 = vmid, 0.0, vmid, 0.0
    bprev, s1, s2 = 0, 0, 0
    qbase, qlast = 0.0, 0.0
    edges = []                                   # [start, +-1]
    v1lo = v2lo = 1e9
    v1hi = v2hi = -1e9
    out = np.zeros(n, dtype=np.uint8)
    for k in range(n):
        thr = vth + (-0.5 if bprev else 0.5) * hyst
        b = 1 if (vo2 + cn[k]) > thr else 0
        out[k] = b
        bprev = b
        t0n = k * T + tau + jit[2 * k]
        if coding == 0:
            lv = 1.0 if b else 0.0
            if lv != qlast:
                edges.append([t0n + (0.5 if lv > qlast else -0.5) * dpd,
                              lv - qlast])
                qlast = lv
        else:
            edges.append([t0n + 0.5 * dpd, 1.0])
            edges.append([k * T + tau + (0.75 if b else 0.25) * T
                          + jit[2 * k + 1] - 0.5 * dpd, -1.0])
        uin = vmid + u[k]
        for m in range(M):
            t0 = k * T + m * h
            t1 = t0 + h
            while edges and t0 >= edges[0][0] + abs(dpd) + max(tr, tf):
                qbase += edges.pop(0)[1]
            q, qn = qbase, 1.0 - qbase
            for te, de in edges:
                dq, dn = (tr, tf) if de > 0 else (tf, tr)
                tn = te - (dpd if de > 0 else -dpd)
                q += de * (ri(t1, te, dq) - ri(t0, te, dq)) / h
                qn -= de * (ri(t1, tn, dn) - ri(t0, tn, dn)) / h
            q *= vdd
            qn *= vdd
            vs1 = (uin / rin + qn / rf1) / g1
            v1old = vo1
            vo1, vc1, sl = integ(vo1, vc1, g1, vs1, rz1, c1)
            s1 += sl
            vs2 = (0.5 * (v1old + vo1) / r2 + q / rf2) / g2
            vo2, vc2, sl = integ(vo2, vc2, g2, vs2, rz2, c2)
            s2 += sl
            v1lo, v1hi = min(v1lo, vo1), max(v1hi, vo1)
            v2lo, v2hi = min(v2lo, vo2), max(v2hi, vo2)
        if coding == 1:
            qlast = 0.0
    st = [max(v1hi - vmid, vmid - v1lo), max(v2hi - vmid, vmid - v2lo),
          s1 / (n * M), s2 / (n * M), v1lo, v1hi, v2lo, v2hi]
    return out, _stats(np.array(st))


# ---------------------------------------------------------------- measure
def band_for(T):
    """(fs, band): FPGA 3.125 MHz -> fs ~24.4 kHz, 20 Hz..10 kHz (the Task
    10 brief); chip 6.144 MHz -> fs = 48 kHz, 20 Hz..15 kHz."""
    fs = 1.0 / (T * OSR)
    return fs, ((20.0, 15000.0) if fs > 40e3 else (20.0, 10000.0))


def snr(bn, amp_dbfs=-6.0, n_pcm=2048, lead=256, k=41, seed=0, band=None,
        use_c=True):
    """SINAD (dB, in band) of the decimated ADC output for a sine at
    amp_dbfs re +-VDD/2 on FFT bin k (k cycles in n_pcm)."""
    fs, bd = band_for(bn.T)
    f0 = k * fs / n_pcm
    t = (np.arange((lead + n_pcm) * OSR) + 0.5) * bn.T
    u = A_FB * 10 ** (amp_dbfs / 20) * np.sin(2 * np.pi * f0 * t + 0.3)
    bits, st = run(bn, u, seed=seed, use_c=use_c)
    y = decimate(bits)
    return snr_db_pcm(y[lead:lead + n_pcm], f0, fs, band or bd), st


def dr(bn, seed=0, n_pcm=4096, band=None):
    """Dynamic range, AES17 style: SNR at -60 dBFS + 60 dB."""
    return snr(bn, -60.0, n_pcm=n_pcm, k=83, seed=seed, band=band)[0] + 60.0


# ---------------------------------------------------------------- DAC
def dac_snr(T, amp_dbfs=-6.0, coding="nrz", dpd=0.0, jitter=0.0,
            vdd_noise=0.0, n_pcm=2048, lead=256, k=41, seed=0,
            load_r=None, load_fc=34e3, rail_z=0.0, rail_fc=20e3):
    """SINAD of the bench DAC: model.dac_dsm bits -> 0/VDD waveform with
    per-edge timing error (rise/fall mismatch dpd, white jitter) and white
    noise on the high level (vdd_noise V rms, full band; that is the pin's
    supply when not reclocked) -> per-period area -> ideal low-pass and
    resample to fs (scipy resample_poly) -> snr_db_pcm in band.
    `coding` "qrz" applies the same one-rise-one-fall code as the ADC.

    Rail load (load_r, rail_z): the FF output drives the filter's first
    resistor load_r into a node that follows the output low-passed at
    load_fc; while Q is high that current comes from the rail, whose
    impedance rail_z (ohm, flat) is seen through a one-pole at rail_fc (the
    local 100 nF supplies the edges).  The rail drop lowers the high level:
    a signal-correlated level modulation (HD2)."""
    from model.dac_dsm import dac_modulate
    fs, band = band_for(T)
    f0 = k * fs / n_pcm
    nn = np.arange(lead + n_pcm)
    pcm = np.round(32767 * 10 ** (amp_dbfs / 20)
                   * np.sin(2 * np.pi * f0 * nn / fs + 0.3)).astype(np.int16)
    b = dac_modulate(pcm).astype(np.float64)
    rng = np.random.default_rng(seed)
    n = len(b)
    hi = 1.0 + rng.standard_normal(n) * vdd_noise / VDD
    if load_r is not None and rail_z > 0:
        from scipy.signal import lfilter
        a_n = 1.0 - math.exp(-2 * math.pi * load_fc * T)
        vnode = lfilter([a_n], [1.0, a_n - 1.0], b * VDD)
        i_rail = b * (VDD - vnode) / load_r
        a_r = 1.0 - math.exp(-2 * math.pi * rail_fc * T)
        drop = rail_z * lfilter([a_r], [1.0, a_r - 1.0], i_rail)
        hi = hi - drop / VDD
    if coding == "nrz":
        # an edge of size D at offset e (fraction of T) inside a period
        # leaves area D * e short of the ideal step; rising edges late by
        # dpd/2, falling early by dpd/2
        prev = np.concatenate(([0.0], b[:-1]))
        dlt = b - prev
        e = (np.sign(dlt) * 0.5 * dpd + rng.standard_normal(n) * jitter) / T
        y = b * hi - dlt * e
    else:
        # high from (0 + dpd/2 + j1) to (1/4 or 3/4) - dpd/2 + j2
        j1 = rng.standard_normal(n) * jitter / T
        j2 = rng.standard_normal(n) * jitter / T
        width = np.where(b > 0, 0.75, 0.25) - dpd / T + j2 - j1
        y = width * hi
    x = resample_poly(y - y.mean(), 1, OSR, window=("kaiser", 12.0))
    return snr_db_pcm(x[lead:lead + n_pcm], f0, fs, band)


def table(seed=0):
    """Candidate op-amps at both rates (ideal FF edges, no jitter): rows of
    (rate, op-amp, SINAD -6, SINAD -3, DR, stats)."""
    rows = []
    for T, name in ((T_FPGA, "3.125 MHz"), (T_CHIP, "6.144 MHz")):
        for oa in CANDIDATES + (IDEAL,):
            bn = bench_candidate(oa, T)
            s6, st = snr(bn, -6.0, seed=seed)
            s3, _ = snr(bn, -3.0, seed=seed)
            rows.append((name, oa.name, s6, s3, dr(bn, seed=seed), st))
    return rows


SWEEP = (("as designed", {}),
         ("FF tPLH-tPHL 0.1 ns", {"dpd": 0.1e-9}),
         ("FF tPLH-tPHL 0.25 ns", {"dpd": 0.25e-9}),
         ("FF tPLH-tPHL 1 ns", {"dpd": 1e-9}),
         ("jitter 20 ps rms", {"jitter": 20e-12}),
         ("jitter 50 ps rms", {"jitter": 50e-12}),
         ("jitter 100 ps rms", {"jitter": 100e-12}),
         ("pin hysteresis 50 mV", {"hyst": 0.05}),
         ("pin noise 20 mV rms", {"cnoise": 0.02}),
         ("pin threshold mid-0.4 V", {"vth": VMID - 0.4}),
         ("pin threshold mid+0.2 V", {"vth": VMID + 0.2}))


def bench_candidate(opamp, T, coding="nrz"):
    """The bench of docs/bench-fallback.md for an op-amp: 74HC74 reclock,
    E12 C0G capacitors, impedances low enough that C2 is >= 33 pF (so
    board stray capacitance of a few pF does not move the coefficients)."""
    rf1 = 4.7e3 if coding == "qrz" else 10e3          # Rin = Rf1 / w = 10k
    return bench_for(opamp, T, coding=coding, rf1=rf1, r2=4.7e3, g2=1.0,
                     cseries=_E12)


def bench_mcp6024(T, coding="nrz"):
    """The recommended bench: MCP6024."""
    return bench_candidate(MCP6024, T, coding)


def report(seed=0):
    from dataclasses import replace
    print("== op-amp candidates (NRZ, ideal FF edges, no jitter) ==")
    for name, oa, s6, s3, d, st in table(seed):
        print(f"{name:10s} {oa:8s} SINAD-6={s6:6.1f} SINAD-3={s3:6.1f} "
              f"DR={d:6.1f}  v1pk={st['v1_peak']:.3f} v2pk={st['v2_peak']:.3f}"
              f" slew={st['slew1']:.3f}/{st['slew2']:.3f}")
    for T, name in ((T_FPGA, "3.125 MHz"), (T_CHIP, "6.144 MHz")):
        for coding in ("nrz", "qrz"):
            bn = bench_mcp6024(T, coding)
            g1, g2, ab, cb = coeffs(bn)
            print(f"== ADC MCP6024 {name} {coding}: Rin={bn.rin:.0f} "
                  f"Rf1={bn.rf1:.0f} C1={bn.c1 * 1e12:.0f}p R2={bn.r2:.0f} "
                  f"C2={bn.c2 * 1e12:.0f}p Rz2={bn.rz2:.0f} Rf2={bn.rf2:.0f}"
                  f"  g1={g1:.3f} g2={g2:.3f} a/b={ab:.3f} c/b={cb:.3f} ==")
            for lbl, kw in SWEEP:
                b2 = replace(bn, **kw)
                s6, _ = snr(b2, -6.0, seed=seed)
                s1, _ = snr(b2, -1.5, seed=seed)
                print(f"  {lbl:26s} SINAD-6={s6:6.1f} SINAD-1.5={s1:6.1f} "
                      f"DR={dr(b2, seed=seed):6.1f}")
    for T, name in ((T_FPGA, "3.125 MHz"), (T_CHIP, "6.144 MHz")):
        for coding in ("nrz", "qrz"):
            print(f"== DAC {name} {coding} ==")
            for lbl, kw in (("ideal edges", {}), ("dpd 0.1 ns", {"dpd": 1e-10}),
                            ("dpd 0.25 ns", {"dpd": 2.5e-10}),
                            ("dpd 1 ns", {"dpd": 1e-9}),
                            ("jitter 20 ps", {"jitter": 2e-11}),
                            ("jitter 50 ps", {"jitter": 5e-11}),
                            ("jitter 100 ps", {"jitter": 1e-10}),
                            ("high level noise 0.1 uV/rtHz",
                             {"vdd_noise": 0.1e-6 * math.sqrt(0.5 / T)}),
                            ("high level noise 1 uV/rtHz",
                             {"vdd_noise": 1e-6 * math.sqrt(0.5 / T)}),
                            ("R0 1k on a 3.2 ohm rail",
                             {"load_r": 1e3, "rail_z": 3.2}),
                            ("R0 10k on a 1 ohm rail",
                             {"load_r": 10e3, "rail_z": 1.0})):
                s6 = dac_snr(T, -6.0, coding=coding, seed=seed, **kw)
                d = dac_snr(T, -60.0, coding=coding, k=83, n_pcm=4096,
                            seed=seed, **kw) + 60
                print(f"  {lbl:30s} SINAD-6={s6:6.1f} DR={d:6.1f}")


if __name__ == "__main__":
    report()
