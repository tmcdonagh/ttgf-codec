"""Tests for the continuous-time bench loop model (model/ct_loop.py).

The thresholds pin the conclusions written into docs/bench-fallback.md
(ruling R22a): the MCP6024 loop meets the 85 dB fallback mark with margin
at both rates, the MCP6004 does not keep up, and the NRZ feedback's
flip-flop edge mismatch is what really limits a discrete loop.
"""
from dataclasses import replace

import numpy as np
import pytest

from model import ct_loop as C

# Closed-loop tests run ~0.3 s each with the C kernel and ~100x longer in
# the pure-Python fallback, so they are skipped when no C compiler works.
needs_c = pytest.mark.skipif(not C.have_c(),
                             reason="C kernel unavailable (no cc)")


@needs_c
@pytest.mark.parametrize("coding", ["nrz", "qrz"])
def test_c_kernel_matches_python(coding):
    bn = replace(C.bench_mcp6024(C.T_FPGA, coding), dpd=0.4e-9,
                 jitter=50e-12, hyst=0.02)
    u = 0.5 * np.sin(np.arange(1500) * 0.01)
    b1, s1 = C.run(bn, u)
    b2, s2 = C.run(bn, u, use_c=False)
    assert np.array_equal(b1, b2)
    assert s1["v1_peak"] == pytest.approx(s2["v1_peak"], rel=1e-9)


def test_pulse_coeffs_nrz_closed_form():
    for d in (0.0, 0.1, 0.3):
        a, c = C.pulse_coeffs(d, 1 + d)
        assert a == pytest.approx(1.5 + d)
        assert c == pytest.approx(2 - (1.5 + d) * (1 - d) - (1 - d) ** 2 / 2)


def test_design_realises_targets():
    bn = C.bench_mcp6024(C.T_FPGA)
    d = (bn.tau + 1 / (2 * np.pi * C.MCP6024.gbw)) / bn.T
    a_t, c_t = C.pulse_coeffs(d, 1 + d)
    _, _, ab, cb = C.coeffs(bn)
    assert ab == pytest.approx(a_t, rel=0.08)        # E24 rounding
    assert cb == pytest.approx(c_t, rel=0.15)


@needs_c
def test_bit_convention_positive_input_more_ones():
    bn = C.bench_mcp6024(C.T_FPGA)
    hi, _ = C.run(bn, np.full(4000, +0.8))
    lo, _ = C.run(bn, np.full(4000, -0.8))
    assert hi[1000:].mean() > 0.7 and lo[1000:].mean() < 0.3


@needs_c
def test_ideal_ct_matches_dt_loop():
    # ideal op-amp, no delay: the CT loop is the adc_behav loop (~90 dB at
    # -6 dBFS, int16-limited; tests/test_adc_behav: >= 90).
    bn = C.design(C.T_CHIP, C.IDEAL, 0.0, tau=0.0, cnoise=0.0, en=0.0)
    assert C.snr(bn, -6.0)[0] >= 88.5


@pytest.fixture(scope="module")
def r22a():
    out = {}
    for T in (C.T_FPGA, C.T_CHIP):
        for oa in (C.MCP6004, C.MCP6024):
            bn = C.bench_candidate(oa, T)
            out[(T, oa.name)] = (C.snr(bn, -6.0)[0], C.dr(bn))
    return out


@needs_c
def test_mcp6024_meets_fallback_mark(r22a):
    for T in (C.T_FPGA, C.T_CHIP):
        s6, d = r22a[(T, "MCP6024")]
        assert s6 >= 85.5 and d >= 90.0, (T, s6, d)


@needs_c
def test_mcp6004_too_slow(r22a):
    s6f, _ = r22a[(C.T_FPGA, "MCP6004")]
    s6c, _ = r22a[(C.T_CHIP, "MCP6004")]
    assert s6f < r22a[(C.T_FPGA, "MCP6024")][0] - 6
    assert s6c < 70


@needs_c
def test_nrz_edge_mismatch_dominates_qrz_immune():
    nrz = C.bench_mcp6024(C.T_FPGA, "nrz")
    qrz = C.bench_mcp6024(C.T_FPGA, "qrz")
    base_n = C.snr(nrz, -6.0)[0]
    base_q = C.snr(qrz, -6.0)[0]
    assert C.snr(replace(nrz, dpd=0.25e-9), -6.0)[0] < base_n - 8
    assert C.snr(replace(qrz, dpd=1e-9), -6.0)[0] > base_q - 1.5


def test_dac_model_edges():
    assert C.dac_snr(C.T_FPGA, -6.0) >= 85.0
    assert C.dac_snr(C.T_FPGA, -6.0, dpd=0.25e-9) < 80.0
    assert C.dac_snr(C.T_FPGA, -6.0, coding="qrz", dpd=1e-9) >= 85.0


def test_dac_rail_load():
    """A 1 kOhm first filter resistor on a 3.2 ohm rail (10 ohm / 470 uF at
    100 Hz) modulates the high level (HD2); 10 kOhm on a 1 ohm rail does
    not (docs/bench-fallback.md, Power)."""
    base = C.dac_snr(C.T_FPGA, -1.0)
    bad = C.dac_snr(C.T_FPGA, -1.0, load_r=1e3, rail_z=3.2)
    good = C.dac_snr(C.T_FPGA, -1.0, load_r=10e3, rail_z=1.0)
    assert bad < base - 10
    assert good > base - 1
