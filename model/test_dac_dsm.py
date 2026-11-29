"""Tests for the DAC delta-sigma golden model and the analysis helpers."""
import numpy as np
import pytest

from model import dac_dsm
from model.analysis import max_tone_dbfs, snr_db, snr_db_pcm
from model.dac_dsm import dac_modulate, dac_modulate_stats

FS = 48000


def sine(f0, amp, n):
    t = np.arange(n) / FS
    return np.round(amp * 32768 * np.sin(2 * np.pi * f0 * t)).astype(np.int16)


def longest_run(bits):
    edges = np.flatnonzero(np.diff(bits)) + 1
    idx = np.concatenate(([0], edges, [len(bits)]))
    return int(np.max(np.diff(idx)))


@pytest.fixture(scope="module")
def zero_bits():
    return dac_modulate(np.zeros(FS, dtype=np.int16))  # 1 s


def test_output_shape_and_values():
    b = dac_modulate(sine(1000, 0.5, 10))
    assert b.dtype == np.uint8 and b.shape == (1280,)
    assert set(np.unique(b)) <= {0, 1}


def test_deterministic_and_first_sample_ramps_from_zero():
    x = sine(1000, 0.5, 20)
    assert np.array_equal(dac_modulate(x), dac_modulate(x))
    # prev sample = 0 at reset: u ramps 0 -> x[0]<<7, so a DC step input
    # starts at the 50% duty cycle and reaches its final density only later.
    step = np.full(8, 16384, dtype=np.int16)
    b = dac_modulate(step).astype(float)
    assert b[:16].mean() < b[-128:].mean()


def test_interpolation_exact():
    u = dac_dsm.interpolate_u(0, 1000)
    assert len(u) == 128 and u[-1] == 1000 << 7
    assert u[0] == 1000                       # first step = (cur-prev)*1
    assert np.all(np.diff(u) == 1000)
    u = dac_dsm.interpolate_u(-5, 7)
    assert u[-1] == 7 << 7 and u[0] == (-5 << 7) + 12


def test_lfsr_period_and_taps():
    s, seen = 0xACE1, set()
    for _ in range(65535):
        seen.add(s)
        s = dac_dsm.lfsr_step(s)
    assert s == 0xACE1 and len(seen) == 65535


def test_snr_pcm_quantized_sine():
    # 16-bit rounding of a -6 dBFS sine: 6.02*16 + 1.76 - 6.02 = 92.1 dB over
    # 0..24 kHz; restricting to 20..15k adds 10*log10(24/15) = 2.04 dB.
    t = np.arange(FS) / FS
    x = np.round(16384 * np.sin(2 * np.pi * 2345.0 * t))
    assert snr_db_pcm(x, 2345.0, FS) == pytest.approx(94.2, abs=1.5)
    # added white noise of known level
    rng = np.random.default_rng(1)
    y = 10000 * np.sin(2 * np.pi * 1000 * np.arange(FS) / FS)
    y = y + rng.normal(0, 10, FS)
    expect = 10 * np.log10((10000**2 / 2) / (10**2 * 15000 / 24000))
    assert snr_db_pcm(y, 1000, FS) == pytest.approx(expect, abs=0.5)


def test_snr_1k():
    x = sine(1000, 0.5, FS // 4)                # 0.25 s, 250 cycles
    # R9: digital ceiling >= 90 dB keeps >= 5 dB margin over the 85 dB bench pass mark (plan's 95 assumed 0 dBFS theory)
    assert snr_db(dac_modulate(x), 1000, FS) >= 90


def test_zero_input_idle(zero_bits):
    assert abs(zero_bits.mean() - 0.5) <= 0.001
    assert longest_run(zero_bits) <= 8


def test_no_idle_tones(zero_bits):
    assert max_tone_dbfs(zero_bits[: FS * 128 // 4], FS, (20, 15000)) <= -100
    dc = dac_modulate(np.ones(FS // 4, dtype=np.int16))
    assert max_tone_dbfs(dc, FS, (20, 15000)) <= -100


def test_fullscale_stable():
    sq = np.where((np.arange(2 * FS) // 240) % 2 == 0, 32767, -32767)  # 100 Hz
    sq = sq.astype(np.int16)
    x = np.concatenate([sq, sine(1000, 0.5, FS // 2)])
    bits, st = dac_modulate_stats(x)
    assert st["v1_max_sat_run"] <= 256 and st["v2_max_sat_run"] <= 256
    seg = bits[(2 * FS + FS // 10) * 128:]      # drop 0.1 s settling, 0.4 s left
    assert snr_db(seg, 1000, FS) >= 90


def test_snr_rejects_off_bin_f0():
    x = np.zeros(FS)
    with pytest.raises(ValueError, match="bin centre"):
        snr_db_pcm(x, 1000.5, FS)


def _square_100hz(n_samples):
    return np.where((np.arange(n_samples) // 240) % 2 == 0,
                    32767, -32767).astype(np.int16)


def test_headroom_in_shipped_config():
    _, st = dac_modulate_stats(_square_100hz(FS // 2))
    assert st["v1_peak"] < 2 ** (dac_dsm.V1_BITS - 1)
    assert st["v2_peak"] < 2 ** (dac_dsm.V2_BITS - 1)
    assert st["v1_max_sat_run"] == 0 and st["v2_max_sat_run"] == 0


def test_clamp_semantics_unscaled():
    # Without the 3/4 scale the square overloads v2 into its clamp.  The
    # clamp is exact: v2 never exceeds the signed V2_BITS range, sits at it
    # for many bits, and v1 stays unclamped.
    bits, st = dac_modulate_stats(_square_100hz(FS // 2), input_scale_3_4=False)
    lo, hi = -(2 ** (dac_dsm.V2_BITS - 1)), 2 ** (dac_dsm.V2_BITS - 1) - 1
    assert st["v2_max_sat_run"] > 256
    assert st["v2_peak"] in (-lo, hi)      # reached the clamp exactly
    assert st["v2_peak"] <= -lo            # and never beyond
    assert st["v1_max_sat_run"] == 0
    assert np.array_equal(bits, dac_modulate(_square_100hz(FS // 2),
                                             input_scale_3_4=False))
