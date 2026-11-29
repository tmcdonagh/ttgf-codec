# SPDX-License-Identifier: Apache-2.0
"""Top-level (digital stub) tests: the external ADC loop is closed in Python
with the adc_behav equations (ideal, noiseless), one step per mod_clk."""
import os
import sys

import cocotb
import numpy as np
from cocotb.clock import Clock
from cocotb.handle import Force, Release
from cocotb.triggers import ClockCycles, RisingEdge

from i2s_master import I2SMaster

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from model.adc_behav import V_CLIP  # noqa: E402
from model.dac_dsm import dac_modulate  # noqa: E402
from model.analysis import snr_db, snr_db_pcm  # noqa: E402

FS = 48000
FRAME = 512
OSR = 128
SWING = 1.4                    # adc_behav NoiseParams.swing (V peak full scale)
MS = FS // 1000                # frames per ms


class ExtLoop:
    """adc_behav.adc_modulate (ideal) as a cocotb loop on ui[3] / mod_clk.

    Every mod_clk rise: decide v = (V2 >= 0), drive ui[3] = v, integrate with
    that v (the behavioural model, zero loop delay). The bit the chip
    registers and returns on uo[1] must be the previous step's v (checked).
    mode: 'loop' (ui[3] = v), 'one' / 'zero' (ui[3] stuck), 'alt' (ui[3]
    toggles: the idle 50 % stream)."""

    def __init__(self, dut, f0=0.0, amp=0.0):
        self.dut, self.f0, self.amp = dut, f0, amp
        self.mode = "loop"
        self.v1 = self.v2 = 0.0
        self.vp = 1
        self.n = 0
        self.fb_errors = 0
        self.alt = 0

    def start(self):
        cocotb.start_soon(self._run())

    async def _run(self):
        d = self.dut
        w = 2 * np.pi * self.f0 / (FS * OSR)
        while True:
            await RisingEdge(d.mod_clk)
            fb = d.fb.value
            if self.n > 2 and (not fb.is_resolvable or int(fb) != (self.vp > 0)):
                self.fb_errors += 1
            x = self.amp * SWING * np.sin(w * self.n)
            self.n += 1
            v = 1 if self.v2 >= 0 else -1
            if self.mode == "loop":
                d.ext.value = v > 0
            elif self.mode == "alt":
                self.alt ^= 1
                d.ext.value = self.alt
            else:
                d.ext.value = self.mode == "one"
            # adc_behav update (V1 uses the old V1 in V2's update)
            self.v2 += 0.25 * self.v1 - 0.125 * v * SWING
            self.v1 += 0.25 * (x - v * SWING)
            self.v1 = min(max(self.v1, -V_CLIP), V_CLIP)
            self.v2 = min(max(self.v2, -V_CLIP), V_CLIP)
            self.vp = v


async def setup(dut, loop_f0=0.0, loop_amp=0.0, mode="loop"):
    cocotb.start_soon(Clock(dut.clk, 40.69, unit="ns").start())   # 24.576 MHz
    dut.rst_n.value = 0
    dut.cfg_ext.value = 1
    dut.ext.value = 0
    m = I2SMaster(dut)
    m.start()
    loop = ExtLoop(dut, loop_f0, loop_amp)
    loop.mode = mode
    loop.start()
    await ClockCycles(dut.clk, FRAME + 7)
    dut.rst_n.value = 1
    return m, loop


def to_pcm(words):
    return np.array(words, dtype=np.uint16).view(np.int16).astype(np.float64)


def left_words(m, start, n):
    return [m.rx_frames[i][0] for i in range(start, start + n)]


@cocotb.test()
async def test_closed_loop_external(dut):
    """1 kHz -6 dBFS through the external loop model -> I2S: SNR >= 90 dB."""
    n = 4096
    f0 = FS * 85 / n                                  # 995.1 Hz, exact bin
    m, loop = await setup(dut, f0, 0.5)
    while len(m.rx_frames) < 80 + n:
        await ClockCycles(dut.clk, FRAME)
    pcm = to_pcm(left_words(m, 80, n))
    snr = snr_db_pcm(pcm, f0, FS)
    dut._log.info(f"external loop -> I2S: SNR {snr:.2f} dB, peak {abs(pcm).max():.0f}")
    assert loop.fb_errors == 0, f"uo[1] != registered bit {loop.fb_errors} times"
    assert snr >= 90.0, f"SNR {snr:.2f} dB"
    # mono: both slots carry the ADC sample
    assert all(l == r for l, r in m.rx_frames[100:200])


@cocotb.test()
async def test_dac_path(dut):
    """1 kHz -6 dBFS from the master -> uo[2] bitstream: SNR >= 90 dB, = model."""
    n = 4096
    k = 85
    f0 = FS * k / n
    m, loop = await setup(dut, mode="alt")
    bits = []

    async def grab():
        while True:
            await RisingEdge(dut.mod_clk)
            v = dut.dac_bit.value
            bits.append(int(v) if v.is_resolvable else -1)

    async def push(sample):                           # one left word per frame
        m.next_tx = [sample & 0xFFFF, 0]
        c = m.frame_done
        while m.frame_done == c:
            await RisingEdge(dut.clk)

    for j in range(20):                               # lock + DAC running
        await push(0)
    cocotb.start_soon(grab())
    for j in range(n + 8):
        await push(int(round(16384 * np.sin(2 * np.pi * k * j / n))))
    arr = np.array(bits[-(n * OSR):], dtype=np.int8)
    assert (arr >= 0).all(), "X/Z on uo[2]"
    snr = snr_db(arr, f0, FS)
    # the shipped model (3/4 input scale, 1-bit 2nd order) gives 91.08 dB for
    # this stimulus, so the brief's 95 dB is not reachable; require >= 90 dB
    # and agreement with the model (the RTL is bit-exact with it)
    x = np.round(16384 * np.sin(2 * np.pi * k * np.arange(n + 16) / n))
    ref = snr_db(dac_modulate(x.astype(np.int16))[8 * OSR:(8 + n) * OSR], f0, FS)
    dut._log.info(f"DAC uo[2]: SNR {snr:.2f} dB (model {ref:.2f} dB)")
    assert snr >= 90.0, f"SNR {snr:.2f} dB"
    assert abs(snr - ref) < 0.3, f"RTL {snr:.2f} dB vs model {ref:.2f} dB"


@cocotb.test()
async def test_clip_led(dut):
    """An overload burst (stuck-at-1 loop) lights uo[4] for >= 40 ms, then low."""
    m, loop = await setup(dut, mode="alt")
    await ClockCycles(dut.clk, 40 * FRAME)
    assert int(dut.clip.value) == 0, "clip high at idle"
    loop.mode = "one"
    t = 0
    while not int(dut.clip.value):
        await RisingEdge(dut.clk)
        t += 1
        assert t < 20 * FRAME * 5, "clip never rose"
    loop.mode = "alt"
    t = 0                                             # clk high, from the rise
    while int(dut.clip.value):
        await RisingEdge(dut.clk)
        t += 1
        assert t < 400 * MS * FRAME, "clip stuck high"
    dut._log.info(f"clip high {t} clk = {t / 24.576e3:.1f} ms")
    assert t >= 40 * 24576, f"LED high only {t / 24.576e3:.1f} ms"
    await ClockCycles(dut.clk, 20 * FRAME)
    assert int(dut.clip.value) == 0


@cocotb.test()
async def test_cfg_switch_live(dut):
    """Toggle ui[4] and replace the loop with stuck-at inputs mid-stream:
    no X, no lock-up, SNR >= 90 dB from 10 ms after returning to the loop."""
    n = 2048
    f0 = FS * 43 / n
    m, loop = await setup(dut, f0, 0.5)
    await ClockCycles(dut.clk, 100 * FRAME)
    for mode in ("one", "zero", "alt"):
        dut.cfg_ext.value = 0
        loop.mode = mode
        await ClockCycles(dut.clk, 2 * MS * FRAME + 77)
        dut.cfg_ext.value = 1
        await ClockCycles(dut.clk, 1 * MS * FRAME)
        assert dut.uo.value.is_resolvable, f"X on uo after {mode}"
    dut.cfg_ext.value = 0
    loop.mode = "loop"
    await ClockCycles(dut.clk, 5 * FRAME + 3)
    dut.cfg_ext.value = 1
    start = len(m.rx_frames) + 10 * MS
    while len(m.rx_frames) < start + n:
        await ClockCycles(dut.clk, FRAME)
        assert dut.uo.value.is_resolvable
    pcm = to_pcm(left_words(m, start, n))
    snr = snr_db_pcm(pcm, f0, FS)
    dut._log.info(f"after switching: SNR {snr:.2f} dB")
    assert snr >= 90.0, f"SNR {snr:.2f} dB"


def longest_run(bits):
    edges = np.flatnonzero(np.diff(bits)) + 1
    idx = np.concatenate(([0], edges, [len(bits)]))
    return int(np.max(np.diff(idx)))


@cocotb.test()
async def test_dac_idle_from_reset(dut):
    """I2S master stopped (no BCLK/LRCLK ever): from reset uo[2] is the idle
    50 % stream (zero input), not a constant -FS: mean 0.5 +- 0.01 per frame,
    longest equal-bit run <= 8."""
    cocotb.start_soon(Clock(dut.clk, 40.69, unit="ns").start())
    dut.rst_n.value = 0
    dut.bclk.value = 0
    dut.lrclk.value = 0
    dut.sdin.value = 0
    dut.cfg_ext.value = 1
    dut.ext.value = 0
    await ClockCycles(dut.clk, 20)
    dut.rst_n.value = 1
    bits = []
    for _ in range(64 * OSR):                         # 64 frames
        await RisingEdge(dut.mod_clk)
        v = dut.dac_bit.value
        bits.append(int(v) if v.is_resolvable else -1)
    arr = np.array(bits, dtype=np.int8)
    assert (arr >= 0).all(), "X/Z on uo[2]"
    m = arr.reshape(-1, OSR).mean(axis=1)
    run = longest_run(arr)
    dut._log.info(f"idle DAC from reset: frame means {m.min():.3f}..{m.max():.3f}, "
                  f"longest run {run}")
    assert np.all(np.abs(m - 0.5) <= 0.01), m
    assert run <= 8, f"longest run {run}"


@cocotb.test()
async def test_cfg_mux(dut):
    """ui[4] really selects the comparator: with adc_bit_int forced to the
    opposite of ui[3], cfg = 0 -> uo[3] follows adc_bit_int, cfg = 1 ->
    uo[3] follows ui[3] (after the 2-FF sync + one mod_ce)."""
    cocotb.start_soon(Clock(dut.clk, 40.69, unit="ns").start())
    dut.rst_n.value = 0
    dut.cfg_ext.value = 0
    dut.ext.value = 0
    await ClockCycles(dut.clk, 20)
    dut.rst_n.value = 1
    core = dut.u_top.u_core
    try:
        for ext in (0, 1):
            dut.ext.value = ext
            core.adc_bit_int.value = Force(1 - ext)
            for cfg, want in ((0, 1 - ext), (1, ext), (0, 1 - ext)):
                dut.cfg_ext.value = cfg
                await ClockCycles(dut.clk, 2 + 4 + 2)   # sync + mod_ce + margin
                for _ in range(16):                   # stays there
                    await RisingEdge(dut.clk)
                    got = dut.raw.value
                    assert got.is_resolvable and int(got) == want, \
                        f"ui[3]={ext} int={1 - ext} cfg={cfg}: uo[3]={got}, want {want}"
                    assert int(dut.fb.value) == want
    finally:
        core.adc_bit_int.value = Release()
