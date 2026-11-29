"""Cocotb I2S master with B7 timing: BCLK = clk/8, LRCLK = clk/512.

Slot s = cnt[8:3] (0..63); left half = slots 0..31 (LRCLK low). BCLK is
cnt[2]: rises mid-slot (cnt%8 == 4), falls at slot boundaries. The data
MSB rides slot 1 (the one-slot I2S delay), 16 bits, slots 1..16 of each
half. SDIN to the slave changes at slot boundaries; the slave's SDOUT is
sampled on BCLK rising, exactly as B7 does.
"""
import cocotb
from cocotb.triggers import RisingEdge


class I2SMaster:
    def __init__(self, dut, clk=None, bclk_dly=0, lrclk_dly=0, sdin_dly=0,
                 sdout_dly=0):
        # board/pad delays in clk: master -> slave signals and the SDOUT
        # return path (all 0 = ideal wires)
        self.dly = {"bclk": bclk_dly, "lrclk": lrclk_dly, "sdin": sdin_dly}
        self.q = {k: [0] * v for k, v in self.dly.items()}
        self.sdout_dly = sdout_dly
        self.sd_hist = [0] * (sdout_dly + 1)
        self.dut = dut
        self.clk = clk if clk is not None else dut.clk
        self.cnt = 0
        self.running = True        # False: BCLK and LRCLK held (stopped)
        self.tx = [0, 0]           # words for the current frame (L, R)
        self.next_tx = [0, 0]
        self.rx_frames = []        # completed (left, right) words from SDOUT
        self.rx_halves = []        # (half, word) at each half boundary
        self._rx = [0, 0]
        self._task = None
        self.frame_done = 0        # completed frame count (for waiting)

    def start(self, cnt=0):
        self.cnt = cnt
        self._task = cocotb.start_soon(self._run())

    def stop_clocks(self):
        self.running = False

    def resume_clocks(self):
        self.running = True

    async def _run(self):
        d = self.dut
        while True:
            await RisingEdge(self.clk)
            v = d.sdout.value
            self.sd_hist.append(int(v) if v.is_resolvable else 0)
            self.sd_hist.pop(0)
            c = self.cnt
            # sample SDOUT on the edge where cnt (pre-increment) == 4 mod 8,
            # i.e. the BCLK rising edge B7 uses
            if self.running and (c & 7) == 4:
                half = (c >> 8) & 1
                hs = (c >> 3) & 31
                if 1 <= hs <= 16:
                    bit = self.sd_hist[0]
                    self._rx[half] = ((self._rx[half] << 1) | bit) & 0xFFFF
                    if hs == 1:
                        self._rx[half] = bit
            if not self.running:
                continue
            c = (c + 1) & 0x1FF
            if c in (0, 256):
                h = 0 if c == 256 else 1   # the half that just ended
                self.rx_halves.append((h, self._rx[h]))
            if c == 0:
                self.tx = list(self.next_tx)
                self.rx_frames.append(tuple(self._rx))
                self.frame_done += 1
            self.cnt = c
            half = (c >> 8) & 1
            hs = (c >> 3) & 31
            self._drive(d.bclk, "bclk", (c >> 2) & 1)
            self._drive(d.lrclk, "lrclk", half)
            if 1 <= hs <= 16:
                self._drive(d.sdin, "sdin", (self.tx[half] >> (16 - hs)) & 1)
            else:
                self._drive(d.sdin, "sdin", 0)

    def _drive(self, sig, name, v):
        q = self.q[name]
        q.append(v)
        sig.value = q.pop(0)

    async def send(self, sample, right=0):
        """Queue the (L, R) words for the next frame; return when it has
        been sent (frame boundary)."""
        self.next_tx = [sample & 0xFFFF, right & 0xFFFF]
        n = self.frame_done
        while self.frame_done == n:
            await RisingEdge(self.clk)
        n = self.frame_done
        while self.frame_done == n:
            await RisingEdge(self.clk)

    async def recv(self):
        """Left word the slave sent in the next completed frame."""
        l, _ = await self.recv_frame()
        return l

    async def recv_frame(self):
        """(left, right) words the slave sent in the next completed frame."""
        n = len(self.rx_frames)
        while len(self.rx_frames) == n:
            await RisingEdge(self.clk)
        return self.rx_frames[-1]
