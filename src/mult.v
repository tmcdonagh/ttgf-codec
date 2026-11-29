// SPDX-FileCopyrightText: © 2026 Thomas McDonagh
// SPDX-License-Identifier: Apache-2.0
//
// codec_mult: shared serial shift-add multiplier of the codec decimator.
//
// SOURCE: B7 (tt26d-guitar-pedal) src/mult.v, module `mult`, at commit
// 1d9c5b8 (file unchanged since e7a93ec): a 17 x 12 signed-by-unsigned
// shift-add multiplier, 12 iterations. CHANGES for the codec (ruling R2/R16):
//   - module renamed `codec_mult` (B7's `mult` is compiled alongside in
//     co-sim tests);
//   - widths parameterised: AW-bit signed multiplicand a, BW-bit UNSIGNED
//     multiplier b, BW iterations. The codec uses AW = 16 (decimator data,
//     int16) and BW = 15: the half-band coefficient MAGNITUDES are all
//     <= 16384 (HB1 261/1781/9712, HB2 87/368/1069/2757/10161, centre
//     16384 = 2^14), and decim.v applies the coefficient sign itself
//     (one's-complement of a plus an accumulator-init correction), so a
//     signed b is not needed;
//   - ra, p have no reset (both are loaded on start before any use; area).
// The algorithm is B7's, unchanged: start (one clk) captures a into ra and
// b into the low BW bits of p, then BW iterations, one per clk, consume b
// LSB first:
//   sum = p[PW-1:BW] + (p[0] ? ra : 0)          ((AW+1)-bit signed)
//   p  <= {sum, p[BW-1:1]}                       (arithmetic shift right)
// so the high part H = p[PW-1:BW] holds floor(a * (b mod 2^i) / 2^i) after
// i iterations. After the BW-th, p = a * b exactly and done pulses for one
// clk (p then holds until the next start).
// Latency: start sampled at edge E0 -> done = 1 (and p final) after edge
// E(BW); the consumer registers p at E(BW+1), and may issue the next start
// in the same cycle (start has priority over iterating).
// Bounds (AW = 16, BW = 15): |a| <= 32768, b <= 16384 -> |p| <= 2^29, so p
// (PW = 31 bits signed) never wraps; H stays in [-32768, 32767] and H + a in
// 17 bits.

`default_nettype none

module codec_mult #(
    parameter AW = 16,
    parameter BW = 15
) (
    input  wire                     clk,
    input  wire                     rst_n,
    input  wire                     start,
    input  wire signed [AW-1:0]     a,
    input  wire        [BW-1:0]     b,
    output reg  signed [AW+BW-1:0]  p,
    output reg                      done
);
  localparam PW = AW + BW;
  localparam CW = $clog2(BW + 1);          // iteration counter width
  localparam [CW-1:0] NIT = BW;

  reg signed [AW-1:0] ra;    // captured multiplicand
  reg        [CW-1:0] cnt;   // iterations left (0 = idle)

  wire signed [AW:0] sum = {p[PW-1], p[PW-1:BW]} + (p[0] ? {ra[AW-1], ra} : {(AW+1){1'b0}});

  always @(posedge clk) begin
    if (start) begin
      ra <= a;
      p  <= {{AW{1'b0}}, b};
    end else if (cnt != {CW{1'b0}})
      p  <= {sum, p[BW-1:1]};
  end

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      cnt  <= {CW{1'b0}};
      done <= 1'b0;
    end else begin
      done <= 1'b0;
      if (start)
        cnt <= NIT;
      else if (cnt != {CW{1'b0}}) begin
        cnt  <= cnt - 1'b1;
        done <= (cnt == {{(CW-1){1'b0}}, 1'b1});
      end
    end
  end

endmodule

`default_nettype wire
