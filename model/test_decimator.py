"""Tests for the decimator golden model (model/decimator.py)."""
import numpy as np
import pytest

from model import decimator as dec
from model.decimator import (CIC_ORDER, CIC_R, GROUP_DELAY_SAMPLES,
                             HB1_COEFFS, HB2_COEFFS, decimate)

FS = 48000
OSR = 128


def modulate(x):
    """Ideal float 2nd-order CIFB modulator (two integrators, sign
    quantizer, +-1 feedback).  x in [-1, 1]; returns uint8 bits."""
    out = np.empty(len(x), dtype=np.uint8)
    i1 = i2 = 0.0
    for n, u in enumerate(x):
        v = 1.0 if i2 >= 0.0 else -1.0
        out[n] = 1 if v > 0 else 0
        i1 += 0.5 * (u - v)
        i2 += 0.5 * (i1 - v)
    return out


def tone_amplitude(y, f):
    """Least-squares amplitude of a sine at f (Hz) in y (sampled at FS)."""
    t = np.arange(len(y)) / FS
    a = np.column_stack([np.sin(2 * np.pi * f * t), np.cos(2 * np.pi * f * t),
                         np.ones(len(t))])
    c = np.linalg.lstsq(a, y.astype(float), rcond=None)[0]
    return float(np.hypot(c[0], c[1]))


def chain_response(f):
    """Composite complex response of the integer chain (CIC x HB1 x HB2,
    quantized coefficients), normalised so DC gain is 1."""
    f = np.asarray(f, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        s = np.sin(np.pi * f / (FS * 4)) / (CIC_R * np.sin(np.pi * f / (FS * OSR)))
    cic = np.where(np.isclose(np.sin(np.pi * f / (FS * OSR)), 0), 1.0, s) ** CIC_ORDER
    cic = cic * np.exp(-1j * np.pi * f / (FS * OSR) * CIC_ORDER * (CIC_R - 1))

    def fir(c, fs_in):
        n = np.arange(len(c))
        return np.exp(-2j * np.pi * np.outer(f / fs_in, n)) @ np.array(c) / 32768.0

    return cic * fir(HB1_COEFFS, FS * 4) * fir(HB2_COEFFS, FS * 2)


def test_passband_ripple():
    nout, settle = 6144, 64
    amps = {}
    for f in (20, 1000, 5000, 10000, 15000):
        n = (nout + settle) * OSR
        x = 0.5 * np.sin(2 * np.pi * f * np.arange(n) / (FS * OSR))
        y = decimate(modulate(x))
        amps[f] = tone_amplitude(y[settle:], f)
    ref = amps[1000]
    assert ref == pytest.approx(0.5 * 32768, rel=0.05)
    for f, a in amps.items():
        assert abs(20 * np.log10(a / ref)) <= 0.5, (f, a, ref)


def test_alias_rejection():
    # Analytic composite response with the quantized coefficients.  Checked
    # over every band that folds into 0..15 kHz at fs (k*48k +- 15k, up to
    # 3.072 MHz).  The gaps between them (k*48k+15k .. (k+1)*48k-15k) fold
    # into 15..33 kHz, not the audio band, so they are not required.
    ref = abs(chain_response([1000.0])[0])
    f = np.concatenate([np.linspace(k * FS - 15000, k * FS + 15000, 600)
                        for k in range(1, 65)])
    f = f[(f >= 33000) & (f <= 3.072e6)]
    worst = 20 * np.log10(np.max(np.abs(chain_response(f))) / ref)
    assert worst <= -60.0, worst


def test_group_delay():
    assert GROUP_DELAY_SAMPLES / FS <= 0.5e-3
    # the constant must agree with the real chain's low-frequency delay
    f = np.array([100.0, 200.0])
    ph = np.unwrap(np.angle(chain_response(f)))
    tau = -(ph[1] - ph[0]) / (2 * np.pi * (f[1] - f[0])) * FS
    assert abs(tau - GROUP_DELAY_SAMPLES) <= 1.0


def test_overload_clips_not_wraps():
    y = decimate(np.ones(4096 * OSR, dtype=np.uint8))
    assert y.dtype == np.int16
    assert len(y) == 4096
    assert np.all(y[64:] >= 32000)
    assert np.all(y[64:] > 0)
    y = decimate(np.zeros(4096 * OSR, dtype=np.uint8))
    assert np.all(y[64:] <= -32000)


def test_dc_zero():
    bits = np.tile(np.array([1, 0], dtype=np.uint8), 2048 * OSR // 2)
    y = decimate(bits)
    assert len(y) == 2048
    assert np.all(np.abs(y[64:].astype(int)) <= 1)


def test_coefficients_match_remez_design_and_halfband():
    assert HB1_COEFFS == dec.design_halfband(len(HB1_COEFFS), 15000, FS * 4)
    assert HB2_COEFFS == dec.design_halfband(len(HB2_COEFFS), 15000, FS * 2)
    for c in (HB1_COEFFS, HB2_COEFFS):
        mid = len(c) // 2
        assert c == c[::-1]
        assert c[mid] == 16384
        assert sum(c) == 32768
        assert all(c[i] == 0 for i in range(len(c)) if (i - mid) % 2 == 0 and i != mid)
        assert all(-32768 <= v <= 32767 for v in c)
