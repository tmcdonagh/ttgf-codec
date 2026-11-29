# SPDX-License-Identifier: Apache-2.0
"""I2S slave tests. Timing is B7's: BCLK = clk/8, LRCLK = clk/512."""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge, Timer

from i2s_master import I2SMaster

FRAME = 512


async def setup(dut, release_at=0, tx=0, **dly):
    """Start clock + master (cnt = 0 at t0), hold reset, release it
    `release_at` clks after the first frame start."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    dut.rst_n.value = 0
    dut.tx_sample.value = tx
    m = I2SMaster(dut, **dly)
    m.start()
    # master cnt wraps to 0 after 512 clks; release offset clks after that
    await ClockCycles(dut.clk, FRAME + release_at)
    dut.rst_n.value = 1
    return m


def monitor(dut):
    """Collect rx words at rx_valid and record violations."""
    mon = {"words": [], "bad_sdout": 0, "valid_while_unlocked": 0,
           "lock_clk": None, "n": 0}

    async def run():
        while not mon.get("stop"):
            await RisingEdge(dut.clk)
            mon["n"] += 1
            lk = int(dut.locked.value)
            if lk and mon["lock_clk"] is None:
                mon["lock_clk"] = mon["n"]
            if not lk and int(dut.sdout.value):
                mon["bad_sdout"] += 1
            if int(dut.rx_valid.value):
                if not lk:
                    mon["valid_while_unlocked"] += 1
                mon["words"].append(int(dut.rx_sample.value))
    cocotb.start_soon(run())
    return mon


@cocotb.test()
async def test_rx_left_only(dut):
    """L = 0x1234, R = 0x7FFF: rx_sample is the left word, one valid/frame."""
    m = await setup(dut)
    mon = monitor(dut)
    await m.send(0x1234, 0x7FFF)
    n0 = len(mon["words"])
    await ClockCycles(dut.clk, 4 * FRAME)
    new = mon["words"][n0:]
    assert len(new) >= 3 and set(new) == {0x1234}, f"rx words {new}"
    assert int(dut.rx_sample.value) == 0x1234
    assert 3 <= len(new) <= 5, "rx_valid must pulse once per frame"


@cocotb.test()
async def test_tx_both_slots(dut):
    """tx_sample = 0x8001 is sent in both slots."""
    m = await setup(dut, tx=0x8001)
    await ClockCycles(dut.clk, 3 * FRAME)
    left, right = await m.recv_frame()
    assert left == 0x8001 and right == 0x8001, f"{left:#x} {right:#x}"
    left, right = await m.recv_frame()
    assert left == 0x8001 and right == 0x8001, f"{left:#x} {right:#x}"


@cocotb.test()
async def test_lock_mid_frame(dut):
    """Reset released at clk offsets 0/37/200/511 into a frame: locked within
    2 frames, sdout == 0 before lock, first word after lock is correct."""
    m = await setup(dut, tx=0xA55A)
    await m.send(0x0F0F, 0x0F0F)
    for off in (0, 37, 200, 511):
        dut.rst_n.value = 0
        await ClockCycles(dut.clk, 3)
        while m.cnt != 0:                  # master frame start
            await RisingEdge(dut.clk)
        await ClockCycles(dut.clk, off)
        mon = monitor(dut)
        dut.rst_n.value = 1
        lock_halves = None
        for i in range(3 * FRAME + 16):   # lock <= 2 frames, then one more word
            await RisingEdge(dut.clk)
            if lock_halves is None and int(dut.locked.value):
                lock_halves = len(m.rx_halves)
                lock_at = i
            assert lock_halves is not None or int(dut.sdout.value) == 0, \
                f"off {off}: sdout high before lock"
        mon["stop"] = True
        assert lock_halves is not None and lock_at <= 2 * FRAME, f"off {off}: no lock"
        assert mon["bad_sdout"] == 0 and mon["valid_while_unlocked"] == 0
        assert mon["words"] and mon["words"][0] == 0x0F0F, f"off {off}: {mon['words']}"
        # first half completed after lock carries the full, correct word
        assert m.rx_halves[lock_halves][1] == 0xA55A, \
            f"off {off}: first half after lock {m.rx_halves[lock_halves][1]:#x}"


@cocotb.test()
async def test_no_bclk_idle(dut):
    """BCLK/LRCLK stopped for 10 frames: silent, unlock <= 1 frame, relock <= 2."""
    m = await setup(dut, tx=0x3C3C)
    mon = monitor(dut)
    await ClockCycles(dut.clk, 4 * FRAME)
    assert int(dut.locked.value) == 1
    m.stop_clocks()
    n_words = len(mon["words"])
    n_bad = mon["bad_sdout"]
    unlocked_at = None
    for i in range(10 * FRAME):
        await RisingEdge(dut.clk)
        if unlocked_at is None and int(dut.locked.value) == 0:
            unlocked_at = i
        if unlocked_at is not None:
            assert int(dut.sdout.value) == 0, "sdout not 0 after unlock"
    assert unlocked_at is not None and unlocked_at <= FRAME, f"unlock {unlocked_at}"
    assert len(mon["words"]) == n_words, "rx_valid pulsed with no BCLK"
    assert mon["bad_sdout"] == n_bad
    m.resume_clocks()
    mon["lock_clk"] = None
    t0 = mon["n"]
    await ClockCycles(dut.clk, 2 * FRAME + 8)
    assert mon["lock_clk"] is not None and mon["lock_clk"] - t0 <= 2 * FRAME, \
        f"relock {mon['lock_clk']}"


@cocotb.test()
async def test_against_b7_rtl(dut):
    """Real B7 RTL (all effects off) as master, slave in loopback.
    The counter pattern fed to tx_sample comes back on rx_sample unchanged
    after a constant delay. (B7's all-off chain is an identity.)"""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    dut.b7_rst_n.value = 0
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 20)
    dut.b7_rst_n.value = 1
    got = []      # (frame_start count at rx time, rx value)
    fs = {"n": 0}

    async def run():
        while True:
            await RisingEdge(dut.clk)
            if int(dut.cs_frame_start.value):
                fs["n"] += 1
            if int(dut.cs_rx_valid.value):
                got.append((fs["n"], int(dut.cs_rx.value)))
    cocotb.start_soon(run())
    await ClockCycles(dut.clk, 40 * FRAME)
    assert len(got) >= 30, f"only {len(got)} words"
    body = got[6:]
    vals = [v for _, v in body]
    assert all(b - a == 1 for a, b in zip(vals, vals[1:])), f"not a counter: {vals}"
    delays = {n - v for n, v in body}
    assert len(delays) == 1, f"delay not constant: {delays}"
    dut._log.info("B7 loop delay = %d frames (frame_start count - word value)", delays.pop())


async def check_link(dut, tag, **dly):
    """Lock within 2 frames and exact words in both directions."""
    m = await setup(dut, tx=0x8001, **dly)
    mon = monitor(dut)
    await m.send(0x1234, 0x7FFF)
    n0 = len(mon["words"])
    await ClockCycles(dut.clk, 4 * FRAME)
    assert mon["lock_clk"] is not None and mon["lock_clk"] <= 2 * FRAME, \
        f"{tag}: lock at {mon['lock_clk']}"
    new = mon["words"][n0:]
    assert len(new) >= 3 and set(new) == {0x1234}, f"{tag}: rx words {new}"
    assert mon["bad_sdout"] == 0
    for _ in range(2):
        left, right = await m.recv_frame()
        assert (left, right) == (0x8001, 0x8001), f"{tag}: {left:#x} {right:#x}"
    mon["stop"] = True


@cocotb.test()
async def test_round_trip_delay(dut):
    """Pad/wire delays on BCLK, LRCLK, SDIN and the SDOUT return path:
    1 clk each, then 2 clk each; words stay exact."""
    for d in (1, 2):
        await check_link(dut, f"dly {d}", bclk_dly=d, lrclk_dly=d,
                         sdin_dly=d, sdout_dly=d)


@cocotb.test()
async def test_lrclk_skew(dut):
    """LRCLK -2..+2 clk away from its BCLK edge (both directions), with a
    1 clk return path."""
    for skew in (-2, -1, 1, 2):
        await check_link(dut, f"skew {skew}", bclk_dly=2, lrclk_dly=2 + skew,
                         sdin_dly=2, sdout_dly=1)
