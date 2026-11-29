// SPDX-License-Identifier: Apache-2.0
// I2S slave (Philips I2S, 16-bit signed, MSB first, 32 BCLK per channel).
// Timing is the B7 guitar-pedal master's: BCLK = clk/8, LRCLK = clk/512,
// left slot = LRCLK low, data MSB in slot 1 (the 2nd BCLK after the LRCLK
// edge), slots 1..16 of each 32-slot half.
//
//  - bclk / lrclk / sdin pass 2-FF synchronizers (+1 FF for edge detect),
//    so BCLK must be <= clk/4. All bit timing is keyed to the detected
//    BCLK RISING edge (the edge B7 samples on): sdin is sampled there
//    (through the same delay as bclk), and sdout is launched there with
//    the bit the master will sample at its NEXT rising edge, 8 clk later.
//    That leaves ~4-5 clk of round-trip margin (pad, wire, synchronizer).
//  - An LRCLK edge may land up to +-2 clk away from the BCLK falling edge
//    it belongs to: the slot counter advances on BCLK rises only, and an
//    LRCLK edge seen since the previous rise restarts it at slot 0.
//  - rx_sample is the left-slot word. It is the shift register itself:
//    it is complete and stable when rx_valid pulses (1 clk, after slot 16
//    of the left half) and until the next left slot begins.
//  - tx_sample is latched at the detected LRCLK falling edge (frame_start
//    pulses 1 clk later) and sent in both slots (mono). frame_start is
//    independent of lock.
//  - locked rises after 2 consecutive well-formed halves (exactly 32 BCLK
//    between LRCLK edges); it falls on a malformed half, a half longer
//    than 32 BCLK, or when BCLK stops for 16 clk. While not locked sdout
//    is 0 and rx_valid does not pulse.
`default_nettype none

module i2s_slave (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        bclk,
    input  wire        lrclk,
    input  wire        sdin,
    output reg         sdout,
    input  wire [15:0] tx_sample,
    output reg  [15:0] rx_sample,
    output reg         rx_valid,
    output reg         frame_start,
    output reg         locked
);

  // synchronizers + edge-detect history (data path: no reset needed, they
  // flush in 3 clk while rst_n is held)
  reg [2:0] b_s;            // [0],[1] = 2-FF sync, [2] = previous
  reg [2:0] l_s;
  reg [1:0] d_s;
  always @(posedge clk) begin
    b_s <= {b_s[1:0], bclk};
    l_s <= {l_s[1:0], lrclk};
    d_s <= {d_s[0], sdin};
  end

  wire b_rise = b_s[1] & ~b_s[2];
  wire b_edge = b_s[1] ^ b_s[2];
  wire l_edge = l_s[1] ^ l_s[2];
  wire l_fall = ~l_s[1] & l_s[2];
  wire half   = l_s[1];     // 0 = left slot

  reg [4:0]  slot;          // slot of the previous BCLK rise
  reg        l_pend;        // LRCLK edge seen since the previous rise
  reg        bad;           // current half is known malformed
  reg        good1;         // one well-formed half seen
  reg [3:0]  idle;          // clk since the last BCLK edge
  reg [15:0] tx_lat;

  wire [4:0] cur   = l_pend ? 5'd0 : slot + 5'd1;     // slot of this rise
  wire       in_win = (cur != 5'd0) && (cur <= 5'd16);
  wire       ok = !bad && (slot == 5'd31);            // valid at a restart
  // lock state after this rise (so the very first MSB can go out at the
  // rise that completes the lock)
  wire       lock_nx = l_pend ? (ok & good1) : (locked & (slot != 5'd31));

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      slot <= 5'd0;
      l_pend <= 1'b0;
      bad <= 1'b1;
      good1 <= 1'b0;
      locked <= 1'b0;
      idle <= 4'd0;
      sdout <= 1'b0;
      rx_valid <= 1'b0;
      frame_start <= 1'b0;
    end else begin
      rx_valid <= 1'b0;
      frame_start <= l_fall;
      if (l_edge) l_pend <= 1'b1;

      // BCLK watchdog
      if (b_edge) idle <= 4'd0;
      else if (idle != 4'd15) idle <= idle + 4'd1;
      else begin
        bad <= 1'b1;
        good1 <= 1'b0;
        locked <= 1'b0;
      end

      if (b_rise) begin
        slot <= cur;
        l_pend <= l_edge;
        if (l_pend) begin
          bad <= 1'b0;
          good1 <= ok;
          locked <= lock_nx;
        end else if (slot == 5'd31) begin   // half longer than 32 BCLK
          bad <= 1'b1;
          good1 <= 1'b0;
          locked <= 1'b0;
        end
        // receive complete: left half, slot 16
        if (!half && cur == 5'd16 && locked) rx_valid <= 1'b1;
      end

      // transmit: launched at the rise with the bit of the next slot
      if (b_rise) sdout <= lock_nx & !cur[4] & tx_lat[~cur[3:0]];
      else if (!locked) sdout <= 1'b0;
    end
  end

  // pure data registers (no reset)
  always @(posedge clk) begin
    if (l_fall) tx_lat <= tx_sample;
    if (b_rise && !half && in_win) rx_sample <= {rx_sample[14:0], d_s[1]};
  end

endmodule
