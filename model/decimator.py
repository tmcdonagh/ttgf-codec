"""Bit-exact golden model of the codec ADC decimator.

Input: 1-bit stream at fs*128 = 6.144 MHz (bit 1 = +1, bit 0 = -1), fs = 48 kHz.
Output: int16 PCM at fs (full scale +-32768, saturated, never wrapped).

Chain (integers only; the Verilog must match this bit for bit):

  1. CIC, order CIC_ORDER = 3, R = CIC_R = 32  (6.144 MHz -> 192 kHz)
     - input +-1, integrators and combs are CIC_WIDTH = 17-bit two's
       complement with wrap-around (gain 32**3 = 2**15, so +-2**15 fits)
     - decimation phase: the last (32nd) input of each block is kept
     - output saturated to int16 (only +2**15 on a full-scale 1-stream
       saturates, to 32767)
  2. HB1: half-band FIR, HB1_COEFFS (11 taps, Q15), 192 kHz -> 96 kHz
  3. HB2: half-band FIR, HB2_COEFFS (19 taps, Q15), 96 kHz -> 48 kHz
     - acc = sum(c[k] * x[m-k]) (wide accumulator, ACC_WIDTH bits),
       out = saturate_int16((acc + 2**14) >> 15)  (round half up, arithmetic
       shift).  The filter is evaluated for odd m (every 2nd input, the
       newer of each pair); history starts at zero.

Half-band tap counts (for the Task 5 area estimate):
  HB1: 11 taps, 3 distinct non-centre coefficients (centre 16384 = x0.5 is
       a shift; 3 real multiplies per output after symmetric pre-add),
       evaluated at 96 kHz -> 3 multiplies per HB1 output.
  HB2: 19 taps, 5 distinct non-centre coefficients (centre is a shift; 5
       real multiplies per output after symmetric pre-add), evaluated at
       48 kHz -> 5 multiplies per fs.
  Total 2*3 + 5 = 11 multiplies per output sample (HB1 runs twice per fs).
  Operands: 16-bit signed data x 16-bit signed Q15 coefficient; the largest
  non-centre coefficient is < 2**14.

Coefficients: scipy.signal.remez half-band (pass 0..15 kHz, stop mirrored
about fs_in/4), rounded to Q15, even-offset taps forced to zero, centre =
16384, and the first side tap adjusted so sum(coeffs) == 32768 exactly (unity
DC gain).  Reproduce with design_halfband().

Verification (test_decimator.py): passband checked with real bitstreams from
a float 2nd-order modulator; alias rejection is evaluated ANALYTICALLY from
the composite CIC x HB1 x HB2 response with the quantized coefficients,
over the bands k*48k +- 15k (k >= 1, 33 kHz..3.072 MHz) that fold into
0..15 kHz.  The un-folded gaps k*48k + (15..33) kHz only land in 15..33 kHz
and are not required to be rejected (literal worst case over the whole
33 kHz..3.072 MHz span is -48.2 dB).  Measured: ripple <= 0.27 dB (to 15 kHz),
alias worst -64.5 dB, group delay GROUP_DELAY_SAMPLES = 7 (146 us).
"""
import math

import numpy as np
from scipy import signal

CIC_ORDER = 3
CIC_R = 32
CIC_WIDTH = 17          # register width: 1 + 3*log2(32) + 1 sign bit
HB_ACC_WIDTH = 32       # accumulator width used in the model (more than enough)
Q = 15

# Designed with design_halfband(11, 15000, 192000) / (19, 15000, 96000).
HB1_COEFFS = (261, 0, -1781, 0, 9712, 16384, 9712, 0, -1781, 0, 261)
HB2_COEFFS = (87, 0, -368, 0, 1069, 0, -2757, 0, 10161, 16384, 10161, 0,
              -2757, 0, 1069, 0, -368, 0, 87)


def design_halfband(ntaps, fpass, fs_in):
    """Remez half-band, quantized to Q15 (tuple of ints)."""
    h = signal.remez(ntaps, [0, fpass / fs_in, 0.5 - fpass / fs_in, 0.5],
                     [1, 0], fs=1.0, maxiter=500)
    q = np.round(h * (1 << Q)).astype(np.int64)
    c = ntaps // 2
    for i in range(ntaps):
        if (i - c) % 2 == 0 and i != c:
            q[i] = 0
    q[c] = 1 << (Q - 1)
    # fix the sum to exactly 2**15 using the tap adjacent to the centre
    err = (1 << Q) - int(q.sum())
    assert err % 2 == 0
    q[c - 1] += err // 2
    q[c + 1] += err // 2
    return tuple(int(v) for v in q)


def _group_delay_fs():
    """Nominal group delay in fs samples (CIC + HB1 + HB2 linear phase)."""

    cic = CIC_ORDER * (CIC_R - 1) / 2 / 128
    hb1 = (len(HB1_COEFFS) - 1) / 2 / 4
    hb2 = (len(HB2_COEFFS) - 1) / 2 / 2
    return cic + hb1 + hb2


GROUP_DELAY_SAMPLES = math.ceil(_group_delay_fs())  # at fs


def _wrap(x, bits):
    m = 1 << bits
    x = x & (m - 1)
    return np.where(x >= m >> 1, x - m, x)


def _sat16(x):
    return np.clip(x, -32768, 32767)


def _halfband_decimate(x, coeffs):
    """FIR (Q15) + decimate by 2; outputs at odd input indices."""
    x = x.astype(np.int64)
    acc = np.zeros(len(x), dtype=np.int64)
    for k, c in enumerate(coeffs):
        if c:
            acc[k:] += c * x[:len(x) - k]
    y = (acc + (1 << (Q - 1))) >> Q
    return _sat16(y[1::2])


def decimate(bits):
    bits = np.asarray(bits)
    n = len(bits)
    assert n % (CIC_R * 4) == 0
    x = bits.astype(np.int64) * 2 - 1
    for _ in range(CIC_ORDER):                      # integrators, wrapping
        x = _wrap(np.cumsum(x), CIC_WIDTH)
    x = x[CIC_R - 1::CIC_R]
    for _ in range(CIC_ORDER):                      # combs, wrapping
        x = _wrap(np.diff(x, prepend=0), CIC_WIDTH)
    x = _sat16(x)
    x = _halfband_decimate(x, HB1_COEFFS)
    x = _halfband_decimate(x, HB2_COEFFS)
    return x.astype(np.int16)
