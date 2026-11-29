# SPDX-License-Identifier: Apache-2.0
"""Decimator and DAC modulator RTL vs the bit-exact models (model/).

Stimulus/recording runs inside tb_dsp.v (file based) so a 0.5 s riff
(3.07 M modulator bits, 12.3 M clk) is affordable in Icarus.
"""
import os

import cocotb
import numpy as np
from cocotb.triggers import ClockCycles, RisingEdge

import vectors as V

RIFF_S = float(os.environ.get("DSP_RIFF_S", "0.5"))   # riff length, seconds
# The DAC modulator runs from reset as if a load of 0 had arrived, and the
# bench records from its bit 0, so the first real load must come exactly
# LEAD frames (LEAD * 128 mod_ce) in: mod_ce is on run clk 0, 4, 8, ... and
# sample_load on clk load_at + 1 (+ k*512). load_at = 509 puts the first
# load 2 clk before mod_ce 128; 511 puts it on mod_ce 128. The golden
# stream is then dac_modulate(zeros(LEAD) ++ pcm).
LEAD = 1
LOAD_OFF_CE, LOAD_ON_CE = 509, 511


def golden_dac_lead(pcm):
    return V.golden_dac(np.concatenate([np.zeros(LEAD, np.int16), pcm]))


async def run(dut, bits=None, pcm=None, ce_ph=1, load_at=LOAD_OFF_CE, extra_frames=0):
    """Reset, start the bench, wait for done. Returns (decim samples,
    clip flags, dac bits) as recorded by tb_dsp.v."""
    dut.rst_n.value = 0
    dut.go.value = 0
    dut.ce_ph.value = ce_ph
    dut.load_at.value = load_at
    dut.decim_on.value = int(bits is not None)
    dut.dac_nbits.value = 0 if pcm is None else (LEAD + len(pcm) + extra_frames) * V.OSR
    if bits is not None:
        V.write_bits("dsp_bits_in.txt", bits)
    if pcm is not None:
        V.write_pcm("dsp_pcm_in.txt", pcm)
    await ClockCycles(dut.clk, 5)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 3)
    dut.go.value = 1
    await RisingEdge(dut.done)
    samples = clips = dbits = None
    if bits is not None:
        with open("dsp_decim_out.txt") as f:
            rows = [ln.split() for ln in f]
        samples = np.array([int(a, 16) for a, _ in rows], dtype=np.uint16).view(np.int16)
        clips = np.array([int(b) for _, b in rows], dtype=np.uint8)
    if pcm is not None:
        dbits = V.read_bits("dsp_dac_out.txt")
    return samples, clips, dbits


def longest_run(bits):
    edges = np.flatnonzero(np.diff(bits)) + 1
    idx = np.concatenate(([0], edges, [len(bits)]))
    return int(np.max(np.diff(idx)))


def first_mismatch(a, b):
    d = np.flatnonzero(a != b)
    return None if len(d) == 0 else int(d[0])


@cocotb.test()
async def test_decim_bit_exact(dut):
    """Riff -> float modulator -> bits; RTL samples == decimate(bits)."""
    bits = V.riff_bits(V.riff(RIFF_S))
    want = V.golden_decim(bits)
    got, clips, _ = await run(dut, bits=bits)
    assert len(got) >= len(want), f"only {len(got)} of {len(want)} samples"
    got = got[:len(want)]
    i = first_mismatch(got, want)
    assert i is None, f"sample {i}: rtl {got[i]} model {want[i]}"
    assert not clips[:len(want)].any()
    dut._log.info(f"decim: {len(want)} samples bit-exact "
                  f"(peak {np.abs(want.astype(int)).max()})")


@cocotb.test()
async def test_dac_bit_exact(dut):
    """Riff PCM; RTL bitstream from reset == dac_modulate(zeros(LEAD) ++ pcm)
    (the idle lead-in is the model's zero-input stream)."""
    pcm = V.riff(RIFF_S)
    want = golden_dac_lead(pcm)
    _, _, got = await run(dut, pcm=pcm, load_at=LOAD_OFF_CE)   # 2 clk off mod_ce
    assert len(got) == len(want), f"{len(got)} bits recorded, want {len(want)}"
    i = first_mismatch(got, want)
    assert i is None, f"bit {i} (sample {i // V.OSR}): rtl {got[i]} model {want[i]}"
    dut._log.info(f"dac: {len(want)} bits bit-exact")


@cocotb.test()
async def test_decim_overload(dut):
    """All ones saturates at +32767 with clip; then 1010 returns to |x| <= 1;
    then all zeros gives -32768 with clip."""
    n1, n2, n3 = 64, 64, 64                          # output samples
    bits = np.concatenate([np.ones(n1 * V.OSR, dtype=np.uint8),
                           np.tile(np.array([1, 0], dtype=np.uint8), n2 * V.OSR // 2),
                           np.zeros(n3 * V.OSR, dtype=np.uint8)])
    want = V.golden_decim(bits)
    got, clips, _ = await run(dut, bits=bits, ce_ph=3)
    got, clips = got[:len(want)], clips[:len(want)]
    i = first_mismatch(got, want)
    assert i is None, f"sample {i}: rtl {got[i]} model {want[i]}"
    assert np.all(got[16:n1] == 32767), got[:n1]
    assert np.all(clips[16:n1] == 1), clips[:n1]
    mid = slice(n1 + 16, n1 + n2)
    assert np.all(np.abs(got[mid].astype(int)) <= 1), got[n1:n1 + n2]
    assert not clips[mid].any()
    # all zeros: exactly -32768 with no stage saturating; clip by R17
    low = slice(n1 + n2 + 16, n1 + n2 + n3)
    assert np.all(got[low] == -32768), got[n1 + n2:]
    assert np.all(clips[low] == 1), clips[n1 + n2:]


@cocotb.test()
async def test_dac_fullscale(dut):
    """Task 3 full-scale vector (100 Hz +-32767 square, then -6 dBFS 1 kHz),
    sample_load coinciding with mod_ce."""
    n_sq = int(os.environ.get("DSP_FS_SQUARE_SAMPLES", "4800"))   # 0.1 s
    n_sine = int(os.environ.get("DSP_FS_SINE_SAMPLES", "2400"))   # 0.05 s
    full = V.fullscale_pcm()
    pcm = np.concatenate([full[:n_sq], full[2 * V.FS:2 * V.FS + n_sine]])
    want = golden_dac_lead(pcm)
    # every load on a mod_ce cycle
    _, _, got = await run(dut, pcm=pcm, ce_ph=0, load_at=LOAD_ON_CE)
    assert len(got) == len(want)
    i = first_mismatch(got, want)
    assert i is None, f"bit {i} (sample {i // V.OSR}): rtl {got[i]} model {want[i]}"


@cocotb.test()
async def test_dac_loads_stop(dut):
    """sample_load stops after a large-amplitude segment (R18): u holds at
    last << 7, never beyond; after 2 frames without a load the DAC acts as a
    load of 0 (= the model fed the last sample once more, then zeros) and
    settles to the idle 50 % stream."""
    n, extra = 32, 12
    pcm = np.full(n, 30000, dtype=np.int16)
    pcm[: n // 2] = np.linspace(0, 30000, n // 2).astype(np.int16)
    _, _, got = await run(dut, pcm=pcm, extra_frames=extra)
    assert len(got) == (LEAD + n + extra) * V.OSR
    want = golden_dac_lead(np.concatenate([pcm, [pcm[-1]], np.zeros(extra - 1, np.int16)]))
    i = first_mismatch(got, want)
    assert i is None, f"bit {i} (frame {i // V.OSR}): rtl {got[i]} model {want[i]}"
    umin, umax = int(dut.u_min.value.to_signed()), int(dut.u_max.value.to_signed())
    assert umax <= int(pcm[-1]) << 7 and umin >= 0, (umin, umax)
    assert umax == int(pcm[-1]) << 7                  # held, then ramped to 0
    idle = got[(LEAD + n + 4) * V.OSR:].reshape(-1, V.OSR)   # 2 frames to stop + ramp + settle
    m = idle.mean(axis=1)
    assert np.all(np.abs(m - 0.5) <= 0.01), m
    assert longest_run(idle.ravel()) <= 4
