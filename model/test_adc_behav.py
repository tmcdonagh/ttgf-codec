"""Tests for the behavioural ADC modulator (model/adc_behav.py).

Every SNR is measured on decimated PCM (model.decimator.decimate) with
model.analysis.snr_db_pcm (ruling R1), band 20 Hz..15 kHz, 1 kHz tone.
Records are an integer number of tone cycles: 4800 PCM samples = 100 ms =
100 cycles, analysed after a 10 ms settling lead-in.
"""
import numpy as np
import pytest

from model.adc_behav import FS, OSR, NoiseParams, adc_modulate
from model.analysis import snr_db_pcm
from model.decimator import decimate

F0 = 1000
N_PCM = 4800            # analysed record (100 cycles of 1 kHz)
LEAD = 480              # settling lead-in, PCM samples (10 ms)
SWING = 1.4


def sine_volts(amp_dbfs, n_pcm, swing=SWING, phase=0.3):
    """Sine at F0 in volts around mid-rail, sampled at fs*128."""
    t = np.arange(n_pcm * OSR) / (FS * OSR)
    return swing * 10 ** (amp_dbfs / 20) * np.sin(2 * np.pi * F0 * t + phase)


def pcm_snr(p, x=None, seed=0):
    if x is None:
        x = sine_volts(-6.0, LEAD + N_PCM, p.swing)
    y = decimate(adc_modulate(x, p, seed=seed))
    return snr_db_pcm(y[LEAD:LEAD + N_PCM], F0, FS)


@pytest.fixture(scope="module")
def ideal_snr():
    return pcm_snr(NoiseParams())


def test_output_is_bits():
    b = adc_modulate(sine_volts(-6.0, 8), NoiseParams())
    assert b.dtype == np.uint8 and b.shape == (8 * OSR,)
    assert set(np.unique(b)) <= {0, 1}


def test_ideal_matches_theory(ideal_snr):
    # R12: 1-bit 2nd-order in-band floor (-101.6 dBFS) + int16 output rounding (~-101 dBFS) cap PCM SNR at -6 dBFS near 90.8 dB; same cause as R9.
    assert ideal_snr >= 90.0, f"ideal SNR {ideal_snr:.2f} dB"


def test_ktc_scaling():
    # R13: swing reduced to 0.14 V so both caps stay kT/C-noise-limited.
    # Only kT/C noise.  At the nominal 1.4 V swing a 500 fF cap
    # (-100.8 dBFS in band) sits below the ideal quantization + int16
    # floor (~-97 dBFS), so it would not be noise-limited.  Use a 0.14 V
    # full scale (20 dB less signal, same kT/C volts) so both points are
    # kT/C-limited by >= 15 dB.
    lo = pcm_snr(NoiseParams(c_samp=50e-15, swing=0.14))
    hi = pcm_snr(NoiseParams(c_samp=500e-15, swing=0.14))
    assert hi - lo == pytest.approx(10.0, abs=1.5), (lo, hi)


def test_ktc_absolute_matches_2kT_over_C():
    # In-band noise = 2kT/C per sample, white over fs*128/2, band 20..15k.
    p = NoiseParams(c_samp=50e-15, swing=0.14)
    kT = 1.380649e-23 * p.T
    noise = 2 * kT / p.c_samp * (15000 - 20) / (FS * OSR / 2)
    sig = (p.swing * 0.5) ** 2 / 2
    expect = 10 * np.log10(sig / noise)
    assert pcm_snr(p) == pytest.approx(expect, abs=1.0)


def test_comp_offset_tolerated(ideal_snr):
    s = pcm_snr(NoiseParams(comp_offset=20e-3))
    assert ideal_snr - s <= 3.0, (ideal_snr, s)


def test_overload_recovers():
    n_over = FS // 100                 # 10 ms at 2x full scale
    n_wait = FS * 5 // 1000            # 5 ms
    over = sine_volts(20 * np.log10(2.0), n_over)
    after = sine_volts(-6.0, n_wait + N_PCM)
    x = np.concatenate([over, after])
    y = decimate(adc_modulate(x, NoiseParams()))
    start = n_over + n_wait
    s = snr_db_pcm(y[start:start + N_PCM], F0, FS)
    assert s >= 90.0, f"SNR after overload {s:.2f} dB"


def test_noise_is_seeded():
    p = NoiseParams(c_samp=200e-15, opamp_vn=50e-9, opamp_fc=10e3,
                    jitter_rms=100e-12, vref_noise=20e-6, comp_hyst=10e-3)
    x = sine_volts(-6.0, 32)
    assert np.array_equal(adc_modulate(x, p, seed=3), adc_modulate(x, p, seed=3))
    assert not np.array_equal(adc_modulate(x, p, seed=3),
                              adc_modulate(x, p, seed=4))
