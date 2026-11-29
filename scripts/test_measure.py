"""Tests for scripts/measure.py on synthetic WAVs with a known SNR.

The tones are deliberately OFF the FFT bin grid (a real recording's never
is), which model.analysis.snr_db_pcm would reject.
"""
import math

import numpy as np
import pytest
from scipy.io import wavfile

import measure


def synth(fs, f0, snr_db, band, dur=2.0, amp=0.5, h2_dbc=None, seed=1):
    """Sine + white noise whose power INSIDE `band` is snr_db below the
    tone (+ optional 2nd harmonic at h2_dbc)."""
    rng = np.random.default_rng(seed)
    n = int(dur * fs)
    t = np.arange(n) / fs
    x = amp * np.sin(2 * np.pi * f0 * t + 0.7)
    if h2_dbc is not None:
        x += amp * 10 ** (h2_dbc / 20) * np.sin(4 * np.pi * f0 * t + 0.2)
    s = amp ** 2 / 2
    frac = (band[1] - band[0]) / (fs / 2)          # white: in-band share
    x += rng.standard_normal(n) * math.sqrt(s * 10 ** (-snr_db / 10) / frac)
    return x


def write(path, x, fs, kind):
    if kind == "int16":
        wavfile.write(path, int(fs), np.round(x * 32767).astype(np.int16))
    elif kind == "int32":
        wavfile.write(path, int(fs), np.round(x * 2 ** 31 * 0.999).astype(
            np.int32))
    else:
        wavfile.write(path, int(fs), x.astype(np.float32))


@pytest.mark.parametrize("kind", ["int16", "int32", "float"])
@pytest.mark.parametrize("f0", [997.3, 1234.567])
def test_snr_80db_48k(tmp_path, kind, f0):
    band = (20.0, 15000.0)
    p = tmp_path / "a.wav"
    write(p, synth(48000, f0, 80.0, band), 48000, kind)
    r = measure.main([str(p), "--band", "20", "15000"])
    assert r["f0"] == pytest.approx(f0, abs=1e-3)
    assert r["snr_db"] == pytest.approx(80.0, abs=1.0)
    assert r["thdn_db"] == pytest.approx(80.0, abs=1.0)
    assert r["level_dbfs"] == pytest.approx(20 * math.log10(0.5), abs=0.05)


def test_fpga_band_and_harmonic(tmp_path):
    """fs ~ 24.4 kHz record, 10 kHz band, a -90 dBc 2nd harmonic: SNR
    removes it, THD+N (SINAD) includes it."""
    fs, band = 24414, (20.0, 10000.0)
    p = tmp_path / "b.wav"
    x = synth(fs, 1001.7, 80.0, band, h2_dbc=-85.0)
    write(p, x, fs, "int32")
    r = measure.main([str(p), "--band", "20", "10000"])
    assert r["snr_db"] == pytest.approx(80.0, abs=1.0)
    expect = -10 * math.log10(10 ** -8 + 10 ** -8.5)        # 78.8 dB
    assert r["thdn_db"] == pytest.approx(expect, abs=1.0)
    assert r["thd_db"] == pytest.approx(85.0, abs=1.0)


def test_out_of_band_noise_ignored(tmp_path):
    """Large noise above the band (a DAC's shaped noise) must not leak in."""
    fs, band = 48000, (20.0, 15000.0)
    rng = np.random.default_rng(3)
    x = synth(fs, 997.3, 80.0, band)
    n = len(x)
    hf = np.fft.irfft(np.fft.rfft(rng.standard_normal(n))
                      * (np.fft.rfftfreq(n, 1 / fs) > 19000), n)
    x += hf * (0.01 / hf.std())                   # -34 dB re the tone
    p = tmp_path / "c.wav"
    write(p, x, fs, "float")
    r = measure.main([str(p)])
    assert r["snr_db"] == pytest.approx(80.0, abs=1.0)


def test_dynamic_range_flag(tmp_path, capsys):
    fs, band = 48000, (20.0, 15000.0)
    p = tmp_path / "d.wav"
    # -60 dB tone re a 0.5 full scale, noise 30 dB below the tone -> DR 90
    write(p, synth(fs, 997.3, 30.0, band, amp=0.0005), fs, "float")
    measure.main([str(p), "--fullscale-dbfs", f"{20 * math.log10(0.5):.4f}"])
    out = capsys.readouterr().out
    dr = float(out.split("DR AES17")[1].split()[0])
    assert dr == pytest.approx(90.0, abs=1.0)
