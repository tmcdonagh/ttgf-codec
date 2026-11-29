# SPDX-License-Identifier: Apache-2.0
"""Golden vectors for the DSP RTL tests (test_dsp.py), from the bit-exact
models in model/ (decimator.decimate, dac_dsm.dac_modulate).

File formats read by test/tb_dsp.v ($fgetc / $fscanf, no big arrays):
  bits file : one ASCII '0'/'1' per modulator bit, no separators
  pcm file  : one 4-digit hex int16 (two's complement) per line
"""
import os
import sys

import numpy as np
from scipy.io import wavfile
from scipy.signal import resample_poly

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from model.dac_dsm import OSR, dac_modulate  # noqa: E402
from model.decimator import decimate  # noqa: E402
from model.test_decimator import modulate  # noqa: E402  (ideal float CIFB)

FS = 48000
RIFF_WAV = os.path.join(ROOT, "..", "tt26d-guitar-pedal", "test", "audio_in.wav")


def riff(seconds, start_s=None):
    """int16 excerpt of B7's riff at FS (resampled if the wav is not at FS).

    start_s=None picks the loudest `seconds`-long window (RMS) so the
    vectors exercise large signals."""
    rate, d = wavfile.read(RIFF_WAV)
    if d.ndim > 1:
        d = d[:, 0]
    d = d.astype(np.float64)
    if rate != FS:
        g = np.gcd(rate, FS)
        d = resample_poly(d, FS // g, rate // g)
    n = int(round(seconds * FS))
    if start_s is None:
        e = np.convolve(d * d, np.ones(n), mode="valid")[::FS // 10]
        i0 = int(np.argmax(e)) * (FS // 10)
    else:
        i0 = int(start_s * FS)
    return np.clip(np.round(d[i0:i0 + n]), -32768, 32767).astype(np.int16)


def riff_bits(pcm, amp=0.7):
    """Modulate PCM into a 1-bit stream at FS*128 with the float model:
    polyphase-interpolate x128, scale so the peak is `amp` of full scale."""
    x = resample_poly(pcm.astype(np.float64), OSR, 1)
    x *= amp / max(1.0, np.max(np.abs(x)))
    return modulate(x)


def write_bits(path, bits):
    with open(path, "wb") as f:
        f.write((np.asarray(bits, dtype=np.uint8) + ord("0")).tobytes())


def read_bits(path):
    with open(path, "rb") as f:
        return np.frombuffer(f.read(), dtype=np.uint8) - ord("0")


def write_pcm(path, pcm):
    with open(path, "w") as f:
        for v in np.asarray(pcm, dtype=np.int64):
            f.write(f"{int(v) & 0xFFFF:04x}\n")


def golden_decim(bits):
    return decimate(bits)


def golden_dac(pcm):
    return dac_modulate(np.asarray(pcm, dtype=np.int16))


def fullscale_pcm():
    """Task 3 full-scale vector (model/test_dac_dsm.py test_fullscale_stable):
    2 s of a +-32767 100 Hz square followed by 0.5 s of a -6 dBFS 1 kHz sine
    (test_dsp.py replays an excerpt by default, all of it on request)."""
    sq = np.where((np.arange(2 * FS) // 240) % 2 == 0, 32767, -32767)
    t = np.arange(FS // 2) / FS
    sine = np.round(0.5 * 32768 * np.sin(2 * np.pi * 1000 * t))
    return np.concatenate([sq, sine]).astype(np.int16)


if __name__ == "__main__":
    p = riff(0.05)
    b = riff_bits(p)
    print(len(p), len(b), golden_decim(b)[:8], golden_dac(p)[:16])
